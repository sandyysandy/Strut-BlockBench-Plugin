"""
Strut Bridge: edit Strut and Blockbench models (.bbmodel) in Blender and send them back, cubes kept as cubes.

Blender is for the meshes, the armature, the UVs and the textures; everything else in the model (animations, physics, scenes, Strut's settings)
stays in the file untouched. See README.md beside this add-on.
"""

import json
import os
import subprocess
import sys

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from . import exporter, importer, link


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------------------------------------------------------------------------

class STRUT_OT_import(bpy.types.Operator, ImportHelper):
    """Open a Blockbench or Strut model (.bbmodel) to edit here and send back"""
    bl_idname = 'strut.import'
    bl_label = 'Blockbench Model (.bbmodel)'
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = '.bbmodel'
    filter_glob: StringProperty(default='*.bbmodel', options={'HIDDEN'})

    def execute(self, context):
        try:
            root, new = link.open_model(context, self.filepath)
        except (OSError, ValueError, KeyError) as e:
            self.report({'ERROR'}, f"Could not read the model: {e}")
            return {'CANCELLED'}

        link.frame_view(root)
        self.report({'INFO'}, f"Opened {os.path.basename(self.filepath)}" if new else f"{os.path.basename(self.filepath)} is already open here")

        return {'FINISHED'}


class STRUT_OT_open_linked(bpy.types.Operator):
    """Open a model Blockbench sent here (what Blockbench's "Edit in Blender" runs)"""
    bl_idname = 'strut.open_linked'
    bl_label = 'Open Linked Model'
    bl_options = {'INTERNAL'}

    filepath: StringProperty(subtype='FILE_PATH')

    def execute(self, context):
        path = self.filepath
        view = context.preferences.view
        splash = view.show_splash

        # a Blender started just for this opens on the model, not on its splash screen (the preference is put back at once)
        if splash and not bpy.data.filepath:
            view.show_splash = False

        def later():
            view.show_splash = splash
            clear_startup_scene()

            with bpy.context.temp_override(**link.view3d_override()):
                try:
                    root, _ = link.open_model(bpy.context, path)
                    link.frame_view(root)
                except (OSError, ValueError, KeyError) as e:
                    print('Strut Bridge: could not open', path, e)

            return None

        # Blender started for this may not have its window yet
        bpy.app.timers.register(later, first_interval=0.2)

        return {'FINISHED'}


def clear_startup_scene():
    """A Blender started just to edit a model starts on the default cube, camera and light: they go"""
    if bpy.data.filepath or link.roots():
        return

    names = {o.name for o in bpy.data.objects}

    if not names or not names <= {'Cube', 'Camera', 'Light'}:
        return

    cube = bpy.data.objects.get('Cube')

    if cube is not None and (cube.type != 'MESH' or len(cube.data.vertices) != 8):
        return

    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)


def model_for(context, op):
    root = link.active_root(context)

    if root is None:
        op.report({'ERROR'}, "Select a part of a Strut model (or open one) first")

    return root


class STRUT_OT_send(bpy.types.Operator):
    """Write what was changed here into the model's .bbmodel; Blockbench picks it up. What Blockbench changed since is kept"""
    bl_idname = 'strut.send'
    bl_label = 'Send to Blockbench'
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return bool(link.roots())

    def execute(self, context):
        root = model_for(context, self)

        if root is None:
            return {'CANCELLED'}

        try:
            root, report = link.send(context, root)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}

        for w in report.warnings:
            self.report({'WARNING'}, w)

        self.report({'INFO'}, f"Sent: {report.summary()}")

        return {'FINISHED'}


class STRUT_OT_reload(bpy.types.Operator):
    """Read the model's .bbmodel again; changes made here and not sent are dropped"""
    bl_idname = 'strut.reload'
    bl_label = 'Reload from File'
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return bool(link.roots())

    def invoke(self, context, event):
        root = link.active_root(context)

        if root is not None and link.is_dirty(root):
            return context.window_manager.invoke_confirm(self, event, title='Drop the changes made here?',
                                                         message="They have not been sent to Blockbench", confirm_text='Reload')

        return self.execute(context)

    def execute(self, context):
        root = model_for(context, self)

        if root is None:
            return {'CANCELLED'}

        root = link.reload_model(context, root)
        root[link.STATUS] = 'Read from the file'
        self.report({'INFO'}, 'Reloaded from the file')

        return {'FINISHED'}


class STRUT_OT_check(bpy.types.Operator):
    """See what sending would do (which cubes would become meshes, and other warnings) without writing anything"""
    bl_idname = 'strut.check'
    bl_label = 'Check'
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return bool(link.roots())

    def execute(self, context):
        root = model_for(context, self)

        if root is None:
            return {'CANCELLED'}

        try:
            report, _ = exporter.send(context, root, dry_run=True)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}

        root[link.STATUS] = f"Check: sending would write {report.summary()}"
        root[link.WARNINGS] = json.dumps(report.warnings)
        self.report({'INFO'}, root[link.STATUS])

        return {'FINISHED'}


class STRUT_OT_show_file(bpy.types.Operator):
    """Open the model's .bbmodel with the program set for it (Blockbench)"""
    bl_idname = 'strut.show_file'
    bl_label = 'Open in Blockbench'

    @classmethod
    def poll(cls, context):
        return bool(link.roots())

    def execute(self, context):
        root = model_for(context, self)

        if root is None:
            return {'CANCELLED'}

        path = root[importer.PATH]

        try:
            if sys.platform.startswith('win'):
                os.startfile(path)
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', path])
            else:
                subprocess.Popen(['xdg-open', path])
        except OSError as e:
            self.report({'ERROR'}, f"Could not open it: {e}")
            return {'CANCELLED'}

        return {'FINISHED'}


class STRUT_OT_select_cubes(bpy.types.Operator):
    """Select every corner of the cubes the selection touches, so a cube is moved, turned or scaled whole and stays a cube"""
    bl_idname = 'strut.select_cubes'
    bl_label = 'Select Whole Cubes'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.edit_object

        return obj is not None and obj.type == 'MESH' and importer.ATTR_CUBE in obj.data.attributes

    def execute(self, context):
        import bmesh

        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data)
        layer = bm.verts.layers.int.get(importer.ATTR_CUBE)

        if layer is None:
            return {'CANCELLED'}

        cubes = {v[layer] for v in bm.verts if v.select and v[layer] > 0}

        for v in bm.verts:
            if v[layer] in cubes:
                v.select = True

        bm.select_flush(True)
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        self.report({'INFO'}, f"{len(cubes)} cube(s) selected")

        return {'FINISHED'}


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Groups: the bones of the model's rig
# ---------------------------------------------------------------------------------------------------------------------------------------------

folded = set()   # (rig, bone) of the groups folded in the panel's list


def model_rig(context):
    root = link.active_root(context)

    return (root, link.rig_of(root)) if root is not None else (None, None)


def to_object_mode(context):
    if context.mode != 'OBJECT' and context.active_object is not None:
        bpy.ops.object.mode_set(mode='OBJECT')


def to_pose_mode(context, rig):
    """The rig shown, selected, active and in Pose Mode"""
    if context.mode == 'POSE' and context.active_object == rig:
        return

    to_object_mode(context)
    layer = link.part_layer(context, link.root_of(rig), 'rig')

    if layer is not None:
        layer.hide_viewport = False

    rig.hide_set(False)

    for o in context.view_layer.objects:
        o.select_set(False)

    rig.select_set(True)
    context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='POSE')


def group_hidden(rig, name):
    return rig.pose.bones[name].hide or rig.data.bones[name].hide


def picked_groups(context, rig):
    """The groups picked: the selected bones in Pose Mode, else the active one"""
    if context.mode == 'POSE' and context.active_object == rig:
        names = [b.name for b in rig.pose.bones if b.select]

        if names:
            return names

    active = rig.data.bones.active

    return [active.name] if active is not None else []


class STRUT_OT_edit_groups(bpy.types.Operator):
    """Pose Mode on the model's groups: select a group's bone and move, turn or scale it (G, R, S) to carry everything in it, as in Blockbench"""
    bl_idname = 'strut.edit_groups'
    bl_label = 'Move Groups'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return model_rig(context)[1] is not None

    def execute(self, context):
        to_pose_mode(context, model_rig(context)[1])

        return {'FINISHED'}


class STRUT_OT_pick_group(bpy.types.Operator):
    """Select this group (Shift to add it to the selection, Ctrl to take it with everything in it)"""
    bl_idname = 'strut.pick_group'
    bl_label = 'Select Group'
    bl_options = {'REGISTER', 'UNDO'}

    bone: StringProperty()
    extend: BoolProperty(default=False, options={'SKIP_SAVE'})
    contents: BoolProperty(default=False, options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.extend = event.shift
        self.contents = event.ctrl

        return self.execute(context)

    def execute(self, context):
        root, rig = model_rig(context)

        if rig is None or self.bone not in rig.data.bones:
            return {'CANCELLED'}

        if not self.contents:
            to_pose_mode(context, rig)

        if not self.extend:
            for b in rig.pose.bones:
                b.select = False

        rig.pose.bones[self.bone].select = True
        rig.data.bones.active = rig.data.bones[self.bone]

        return bpy.ops.strut.select_contents() if self.contents else {'FINISHED'}


class STRUT_OT_select_contents(bpy.types.Operator):
    """Select everything in the picked groups, their subgroups' parts too: their cubes, meshes and armatures"""
    bl_idname = 'strut.select_contents'
    bl_label = 'Select Contents'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        rig = model_rig(context)[1]

        return rig is not None and bool(picked_groups(context, rig))

    def execute(self, context):
        rig = model_rig(context)[1]
        objects, _ = link.group_contents(rig, picked_groups(context, rig))
        objects = [o for o in objects if o.visible_get()]

        if not objects:
            self.report({'INFO'}, 'Nothing shown in these groups')
            return {'CANCELLED'}

        to_object_mode(context)

        for o in context.view_layer.objects:
            o.select_set(False)

        for o in objects:
            o.select_set(True)

        context.view_layer.objects.active = next((o for o in objects if o.type == 'MESH'), objects[0])
        self.report({'INFO'}, f"{len(objects)} part(s) selected")

        return {'FINISHED'}


class STRUT_OT_isolate(bpy.types.Operator):
    """Show only the picked groups (Blender's Local View, which changes nothing in the model); again to show everything"""
    bl_idname = 'strut.isolate'
    bl_label = 'Isolate'
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        space = context.space_data

        if space is not None and space.type == 'VIEW_3D' and space.local_view is not None:
            return True

        rig = model_rig(context)[1]

        return rig is not None and bool(picked_groups(context, rig))

    def execute(self, context):
        space = context.space_data

        if space.local_view is not None:
            to_object_mode(context)
            bpy.ops.view3d.localview(frame_selected=False)
            return {'FINISHED'}

        if bpy.ops.strut.select_contents() != {'FINISHED'}:
            return {'CANCELLED'}

        bpy.ops.view3d.localview(frame_selected=True)

        return {'FINISHED'}


class STRUT_OT_show_group(bpy.types.Operator):
    """Show or hide this group and everything in it (in Blender only: Blockbench's own eye is left as it is)"""
    bl_idname = 'strut.show_group'
    bl_label = 'Show or Hide Group'
    bl_options = {'REGISTER', 'UNDO'}

    bone: StringProperty()

    def execute(self, context):
        rig = model_rig(context)[1]

        if rig is None or self.bone not in rig.data.bones:
            return {'CANCELLED'}

        hide = not group_hidden(rig, self.bone)
        objects, names = link.group_contents(rig, [self.bone])

        for name in names:
            rig.pose.bones[name].hide = rig.data.bones[name].hide = hide

        for o in objects:
            if o.name in context.view_layer.objects:
                o.hide_set(hide)

        return {'FINISHED'}


class STRUT_OT_fold_group(bpy.types.Operator):
    """Fold or unfold this group's subgroups in the list"""
    bl_idname = 'strut.fold_group'
    bl_label = 'Fold Group'

    bone: StringProperty()
    every: BoolProperty(default=False, options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.every = event.shift
        return self.execute(context)

    def execute(self, context):
        rig = model_rig(context)[1]

        if rig is None or self.bone not in rig.data.bones:
            return {'CANCELLED'}

        bone = rig.data.bones[self.bone]
        fold = (rig.name, bone.name) not in folded
        family = [bone] + (list(bone.children_recursive) if self.every else [])

        for b in family:
            if fold:
                folded.add((rig.name, b.name))
            else:
                folded.discard((rig.name, b.name))

        link.tag_redraw()

        return {'FINISHED'}


# ---------------------------------------------------------------------------------------------------------------------------------------------
# The panel
# ---------------------------------------------------------------------------------------------------------------------------------------------

class STRUT_PT_panel(bpy.types.Panel):
    bl_label = 'Strut'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Strut'

    def draw(self, context):
        layout = self.layout
        root = link.active_root(context)
        all_roots = link.roots()

        if root is None:
            if all_roots:
                layout.label(text='Select a part of a model', icon='INFO')

                for r in all_roots:
                    layout.label(text=r.name, icon='OUTLINER_OB_EMPTY')
            else:
                layout.label(text='No Strut model open here')

            layout.operator('strut.import', text='Open .bbmodel…', icon='FILEBROWSER')
            return

        box = layout.box()
        box.label(text=root.name, icon='OUTLINER_OB_ARMATURE')
        box.label(text=os.path.basename(root.get(importer.PATH, '')), icon='FILE')

        if root.name in link.stale:
            status, icon = 'Blockbench saved too: Send merges both', 'ERROR'
        elif link.is_dirty(root):
            status, icon = 'Changes not sent yet', 'RADIOBUT_ON'
        else:
            status, icon = 'In step with the file', 'CHECKMARK'

        box.label(text=status, icon=icon)

        col = layout.column(align=True)
        col.scale_y = 1.4
        col.operator('strut.send', icon='EXPORT')
        row = layout.row(align=True)
        row.operator('strut.reload', icon='FILE_REFRESH', text='Reload')
        row.operator('strut.check', icon='VIEWZOOM', text='Check')
        layout.operator('strut.show_file', icon='WINDOW')

        if root.get(link.STATUS):
            layout.label(text=root[link.STATUS])

        warnings = json.loads(root.get(link.WARNINGS) or '[]')

        if warnings:
            wbox = layout.box()

            for w in warnings[:8]:
                wbox.label(text=w, icon='ERROR')

            if len(warnings) > 8:
                wbox.label(text=f"and {len(warnings) - 8} more (see the Info editor)")

        # each kind of part shown or hidden at once
        row = layout.row(align=True)

        for part, label, icon in (('cubes', 'Cubes', 'MESH_CUBE'), ('meshes', 'Meshes', 'MESH_DATA'), ('rig', 'Groups', 'BONE_DATA')):
            layer = link.part_layer(context, root, part)

            if layer is not None:
                row.prop(layer, 'hide_viewport', text=label, icon=icon, toggle=True, invert_checkbox=True)

        obj = context.active_object
        rig = link.rig_of(root)

        if obj is not None and rig is not None and obj.parent == rig and obj.parent_type == 'BONE' and obj.parent_bone in rig.data.bones:
            row = layout.row()
            row.label(text=f"In group {obj.parent_bone}", icon='GROUP_BONE')
            row.operator('strut.pick_group', text='', icon='RESTRICT_SELECT_OFF').bone = obj.parent_bone

        if context.edit_object is not None and context.edit_object.get(importer.KIND) == 'cubes':
            layout.separator()
            layout.label(text='Cubes')
            layout.operator('strut.select_cubes', icon='MESH_CUBE')
            layout.label(text='Moved, turned or scaled whole, a cube stays one.')

        p = link.prefs()

        if p is not None:
            layout.separator()
            col = layout.column(heading='Automatically')
            col.prop(p, 'auto_reload')
            col.prop(p, 'send_on_save')
            col.prop(p, 'send_on_edit_exit')


class STRUT_PT_groups(bpy.types.Panel):
    bl_label = 'Groups'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Strut'
    bl_parent_id = 'STRUT_PT_panel'

    @classmethod
    def poll(cls, context):
        return model_rig(context)[1] is not None

    def draw(self, context):
        layout = self.layout
        rig = model_rig(context)[1]
        posing = context.mode == 'POSE' and context.active_object == rig

        row = layout.row(align=True)
        row.operator('strut.edit_groups', icon='POSE_HLT', text='Move', depress=posing)
        row.operator('strut.select_contents', icon='RESTRICT_SELECT_OFF', text='Contents')
        space = context.space_data
        local = space is not None and space.type == 'VIEW_3D' and space.local_view is not None
        row.operator('strut.isolate', icon='HIDE_OFF' if local else 'VIS_SEL_11', text='Show All' if local else 'Isolate', depress=local)

        if posing:
            col = layout.column(align=True)
            col.scale_y = 0.8
            col.label(text='G, R, S move a group and all in it.', icon='INFO')
            col.label(text='Alt+G, Alt+R clear a move.', icon='BLANK1')

        tree = layout.column(align=True)
        shown = [0]

        def draw_bone(bone, depth):
            if shown[0] >= 400:
                return

            shown[0] += 1
            pose = rig.pose.bones[bone.name]
            split = tree.split(factor=0.9, align=True)
            row = split.row(align=True)
            row.alignment = 'LEFT'

            if depth:
                pad = row.row()
                pad.ui_units_x = depth * 0.6
                pad.label(text='')

            if bone.children:
                fold = row.operator('strut.fold_group', text='', emboss=False,
                                    icon='DISCLOSURE_TRI_RIGHT' if (rig.name, bone.name) in folded else 'DISCLOSURE_TRI_DOWN')
                fold.bone = bone.name
            else:
                row.label(text='', icon='BLANK1')

            pick = row.operator('strut.pick_group', text=bone.name, emboss=pose.select, depress=pose.select,
                                icon='GROUP_BONE' if bone.children else 'BONE_DATA')
            pick.bone = bone.name
            hidden = group_hidden(rig, bone.name)
            eye = split.row()
            eye.alignment = 'RIGHT'
            eye.operator('strut.show_group', text='', emboss=False, icon='HIDE_ON' if hidden else 'HIDE_OFF').bone = bone.name

            if (rig.name, bone.name) not in folded:
                for child in bone.children:
                    draw_bone(child, depth + 1)

        for bone in rig.data.bones:
            if bone.parent is None:
                draw_bone(bone, 0)

        if shown[0] >= 400:
            layout.label(text='More groups: see the Outliner', icon='INFO')

        layout.label(text='Click: select. Shift: add. Ctrl: select its parts.')


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Preferences, menus
# ---------------------------------------------------------------------------------------------------------------------------------------------

class StrutPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    auto_reload: BoolProperty(name="Read Blockbench's saves", default=True,
                              description="When Blockbench saves an open model and nothing here is unsent, read it again at once")
    send_on_save: BoolProperty(name='Send when saving the .blend', default=True,
                               description='Saving the Blender file (Ctrl+S) also sends each model with unsent changes')
    send_on_edit_exit: BoolProperty(name='Send when leaving Edit Mode', default=False,
                                    description='Live link: each time Edit, Weight Paint or Texture Paint Mode is left, send what changed')

    def draw(self, context):
        layout = self.layout
        layout.prop(self, 'auto_reload')
        layout.prop(self, 'send_on_save')
        layout.prop(self, 'send_on_edit_exit')


def menu_import(self, context):
    self.layout.operator('strut.import', text='Blockbench Model (.bbmodel)')


def menu_file(self, context):
    if link.roots():
        self.layout.separator()
        self.layout.operator('strut.send', icon='EXPORT')


CLASSES = (STRUT_OT_import, STRUT_OT_open_linked, STRUT_OT_send, STRUT_OT_reload, STRUT_OT_check, STRUT_OT_show_file, STRUT_OT_select_cubes,
           STRUT_OT_edit_groups, STRUT_OT_pick_group, STRUT_OT_select_contents, STRUT_OT_isolate, STRUT_OT_show_group, STRUT_OT_fold_group,
           STRUT_PT_panel, STRUT_PT_groups, StrutPreferences)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)

    bpy.types.TOPBAR_MT_file_import.append(menu_import)
    bpy.types.TOPBAR_MT_file.append(menu_file)
    link.register()


def unregister():
    link.unregister()
    bpy.types.TOPBAR_MT_file.remove(menu_file)
    bpy.types.TOPBAR_MT_file_import.remove(menu_import)

    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
