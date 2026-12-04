"""
The Strut workspace: the 3D view with the Strut sidebar open on the model's outliner, beside a UV editor (for UVs and the texture), and the
Properties editor. It is made from Blender's Layout the first time a model is opened, and chosen each time after
"""

import bpy

from . import importer, link

NAME = 'Strut'


def later(fn, delay=0.15):
    bpy.app.timers.register(fn, first_interval=delay)


def setup(root=None):
    """Switches to the Strut workspace (made the first time), its sidebar on the Strut tab, the model in view"""
    wm = bpy.context.window_manager

    if bpy.app.background or wm is None or not wm.windows:
        return

    window = wm.windows[0]
    root_name = root.name if root is not None else None
    ws = bpy.data.workspaces.get(NAME)

    if ws is not None:
        window.workspace = ws
        later(lambda: finish(window, root_name))
        return

    # made from Layout: a workspace is made by copying one, and the copy is the active one only once Blender has drawn again
    layout = bpy.data.workspaces.get('Layout')

    if layout is not None and window.workspace != layout:
        window.workspace = layout

    def duplicate():
        before = set(bpy.data.workspaces.keys())

        with bpy.context.temp_override(window=window, screen=window.screen, workspace=window.workspace):
            bpy.ops.workspace.duplicate()

        made = [w for w in bpy.data.workspaces if w.name not in before]

        if made:
            made[0].name = NAME
            window.workspace = made[0]
            later(lambda: arrange(window, root_name))

        return None

    later(duplicate)


def arrange(window, root_name):
    """The 3D view on the left two thirds, the UV editor on the right third: Blender's Outliner, Properties and Timeline give way (the
    model's outliner is in the sidebar)"""
    screen = window.screen
    views = [a for a in screen.areas if a.type == 'VIEW_3D']

    if views:
        view = max(views, key=lambda a: a.width * a.height)

        for area in list(screen.areas):
            if area != view and area.type in ('OUTLINER', 'PROPERTIES', 'DOPESHEET_EDITOR', 'TIMELINE'):
                try:
                    with bpy.context.temp_override(window=window, screen=screen, area=area):
                        bpy.ops.screen.area_close()
                except RuntimeError as e:
                    print('Strut workspace:', e)

        later(lambda: split(window, root_name))
    else:
        later(lambda: finish(window, root_name))

    return None


def split(window, root_name):
    screen = window.screen
    views = [a for a in screen.areas if a.type == 'VIEW_3D']

    if views and not any(a.type == 'IMAGE_EDITOR' for a in screen.areas):
        view = max(views, key=lambda a: a.width * a.height)
        before = set(screen.areas[:])

        try:
            with bpy.context.temp_override(window=window, screen=screen, area=view):
                bpy.ops.screen.area_split(direction='VERTICAL', factor=0.68)
        except RuntimeError as e:
            print('Strut workspace:', e)

        if any(a not in before for a in screen.areas):
            # the areas have their places once Blender has drawn again: the right one becomes the UV editor
            later(lambda: uv_editor(window, root_name))
            return None

    later(lambda: finish(window, root_name))

    return None


def uv_editor(window, root_name):
    views = [a for a in window.screen.areas if a.type == 'VIEW_3D']

    if len(views) > 1:
        right = max(views, key=lambda a: a.x)
        right.type = 'IMAGE_EDITOR'
        right.ui_type = 'UV'

    later(lambda: finish(window, root_name))

    return None


def finish(window, root_name):
    screen = window.screen

    for area in screen.areas:
        if area.type != 'VIEW_3D':
            continue

        space = area.spaces.active
        space.show_region_ui = True
        space.overlay.show_relationship_lines = False
        # the move gizmo on what is selected, as in Blockbench (on a group, it moves the group)
        space.show_gizmo_object_translate = True

    # the sidebar's tab can be chosen only once the sidebar has been drawn
    later(lambda: strut_tab(window, root_name), 0.2)

    return None


def strut_tab(window, root_name):
    for area in window.screen.areas:
        if area.type != 'VIEW_3D':
            continue

        for region in area.regions:
            if region.type == 'UI':
                try:
                    region.active_panel_category = 'Strut'
                except (TypeError, ValueError, AttributeError):
                    pass

        area.tag_redraw()

    root = bpy.data.objects.get(root_name) if root_name else None

    if root is not None:
        link.frame_view(root)
        image = model_image(root)

        # the UV editor shows the model's texture
        for area in window.screen.areas:
            if area.type == 'IMAGE_EDITOR' and image is not None and area.spaces.active.image is None:
                area.spaces.active.image = image
                region = next((r for r in area.regions if r.type == 'WINDOW'), None)

                try:
                    with bpy.context.temp_override(window=window, screen=window.screen, area=area, region=region):
                        bpy.ops.image.view_all(fit_view=True)
                except RuntimeError:
                    pass

    return None


def model_image(root):
    for o in link.model_objects(root):
        if o.type != 'MESH':
            continue

        for m in o.data.materials:
            if m is not None and m.use_nodes and m.node_tree is not None:
                for node in m.node_tree.nodes:
                    if node.type == 'TEX_IMAGE' and node.image is not None:
                        return node.image

    return None


def model_images(root):
    out = []

    for o in link.model_objects(root):
        if o.type != 'MESH':
            continue

        for m in o.data.materials:
            if m is not None and m.use_nodes and m.node_tree is not None:
                for node in m.node_tree.nodes:
                    if node.type == 'TEX_IMAGE' and node.image is not None and node.image not in out:
                        out.append(node.image)

    return out


def carry_paint(image, target):
    """Copies the paint on image (an old copy of target's texture) into target; False when there is none, or the sizes differ"""
    if not image.is_dirty or tuple(image.size) != tuple(target.size) or not image.has_data:
        return False

    pixels = [0.0] * (image.size[0] * image.size[1] * image.channels)
    image.pixels.foreach_get(pixels)
    target.pixels.foreach_set(pixels)
    target.update()

    return True


def follow_texture(context, root):
    """An image editor showing an old copy of one of the model's textures (left from before the model was read again) shows the model's own
    image instead, and paint put on the copy is carried over to it, so it shows on the model and is sent"""
    wm = context.window_manager
    live = model_images(root)

    if wm is None or not live:
        return None

    by_texture = {i.get(importer.TEXTURE): i for i in live if i.get(importer.TEXTURE)}
    carried = None

    for window in wm.windows:
        for area in window.screen.areas:
            if area.type != 'IMAGE_EDITOR':
                continue

            space = area.spaces.active
            image = space.image

            if image is None or image in live or not image.get(importer.TEXTURE) or image[importer.TEXTURE] not in by_texture:
                continue

            target = by_texture[image[importer.TEXTURE]]

            if carry_paint(image, target):
                carried = target

            space.image = target
            area.tag_redraw()

    return carried


class STRUT_OT_workspace(bpy.types.Operator):
    """The Strut workspace: the model's outliner in the sidebar, a UV editor beside the 3D view"""
    bl_idname = 'strut.workspace'
    bl_label = 'Strut Workspace'

    def execute(self, context):
        setup(link.active_root(context))

        return {'FINISHED'}
