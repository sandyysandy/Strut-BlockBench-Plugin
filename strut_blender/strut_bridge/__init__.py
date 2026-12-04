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
           STRUT_PT_panel, StrutPreferences)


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
