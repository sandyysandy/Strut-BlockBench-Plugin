"""
The model's outliner, as Blockbench shows it: its groups (in their Blockbench colours), cubes, meshes, armatures and bones, in the model's own
order, folded as Blockbench had them. It stands in for Blender's Outliner, where a model's parts are scattered over objects, collections and
the bones of the rig that carries its groups.

Clicking works as in Blockbench: a group selects everything in it, a cube is selected on its own (in Edit Mode, so moving it moves the cube),
a mesh is selected (or edited, in Edit Mode). The tools beside it add groups and meshes, turn cubes into one mesh and move parts between groups
"""

import json
import time

import bmesh
import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, IntProperty, StringProperty
from mathutils import Matrix, Vector

from . import bb, exporter, importer, link, workspace

# Blockbench's marker colours, as the nearest of Blender's coloured collection icons
GROUP_ICONS = ['COLLECTION_COLOR_05', 'COLLECTION_COLOR_03', 'COLLECTION_COLOR_02', 'COLLECTION_COLOR_01', 'COLLECTION_COLOR_06',
               'COLLECTION_COLOR_05', 'COLLECTION_COLOR_04', 'COLLECTION_COLOR_04', 'COLLECTION_COLOR_07', 'OUTLINER_COLLECTION']
ICONS = {'cube': 'MESH_CUBE', 'mesh': 'MESH_ICOSPHERE', 'armature': 'OUTLINER_OB_ARMATURE', 'bone': 'BONE_DATA', 'other': 'EMPTY_AXIS'}

opened = {}         # key -> whether it is unfolded (until then, as Blockbench had it)
picked = set()      # the keys of the groups, cubes and bones picked in the outliner (objects are picked by being selected)
state = {'nodes': {}, 'children': {}, 'rows': None, 'snapshot': (None, None), 'cubes': {}, 'selection': None}


class StrutRow(bpy.types.PropertyGroup):
    key: StringProperty()
    kind: StringProperty()       # 'group', 'cube', 'mesh', 'armature', 'bone', 'other'
    label: StringProperty()
    obj: StringProperty()        # the object: the rig for a group, the cubes object for a cube, the armature for a bone
    bone: StringProperty()
    cube: IntProperty()          # a cube's number in its cubes object (strut_cube)
    depth: IntProperty()
    has_children: BoolProperty()
    is_open: BoolProperty()
    color: IntProperty(default=-1)
    # the row's button: Blender drags a toggle over the rows it passes, which is how a row is dragged onto another
    on: BoolProperty(update=lambda self, context: on_row_toggle(self, context))


# ---------------------------------------------------------------------------------------------------------------------------------------------
# The tree, read from what is in Blender
# ---------------------------------------------------------------------------------------------------------------------------------------------

def snapshot(root):
    """The model as last read or sent (cached while its text block is the same): its tree and its cube list"""
    text = bpy.data.texts.get(root.get(importer.SNAPSHOT) or '')

    if text is None:
        return None, []

    stamp = (text.name, len(text.lines), text.lines[0].body[:64], text.lines[-1].body)

    if state['snapshot'][0] != stamp:
        data = importer.load_snapshot(text.name)
        state['snapshot'] = (stamp, (importer.Tree(data['doc']), data['cubes']) if data else (None, []))

    return state['snapshot'][1]


def cube_ids(obj):
    """The cubes in a cubes object (in Edit Mode, the mesh is in the editor's hands: as they were when it was last read)"""
    attr = obj.data.attributes.get(importer.ATTR_CUBE)

    if obj.mode == 'EDIT' or (attr is not None and len(attr.data) != len(obj.data.vertices)):
        return state['cubes'].get(obj.name, [])

    if attr is None or attr.domain != 'POINT':
        return []

    values = [0] * len(obj.data.vertices)
    attr.data.foreach_get('value', values)
    ids = sorted({v for v in values if v > 0})
    state['cubes'][obj.name] = ids

    return ids


def bone_key(arm, bone):
    return bone.get(importer.UUID) or f"bone:{arm.name}:{bone.name}"


def object_key(obj):
    return f"obj:{obj.name}"


def nodes_of(root):
    """Every node of the model as it is in Blender: key -> its kind, label, parent key and place"""
    tree, cube_list = snapshot(root)
    order = {u: i for i, u in enumerate(tree.order)} if tree is not None else {}
    data_of = (lambda u: tree.data(u) or {}) if tree is not None else (lambda u: {})
    rig = link.rig_of(root)
    nodes = {}
    objects = [o for o in link.model_objects(root) if o != root and o != rig]
    armatures = {o.name for o in objects if o.type == 'ARMATURE'}

    def add(key, kind, label, parent, sort, **extra):
        nodes[key] = dict(kind=kind, label=label, parent=parent, sort=sort, obj=extra.get('obj', ''), bone=extra.get('bone', ''),
                          cube=extra.get('cube', 0), color=extra.get('color', -1), open=extra.get('open', False), uuid=extra.get('uuid') or '')

    if rig is not None:
        for bone in rig.data.bones:
            u = bone.get(importer.UUID)
            data = data_of(u) if u else {}
            color = data.get('color', -1)
            add(bone_key(rig, bone), 'group', bone.name, bone_key(rig, bone.parent) if bone.parent else None, order.get(u, 1e9),
                obj=rig.name, bone=bone.name, color=color if isinstance(color, int) else -1, open=bool(data.get('isOpen', False)), uuid=u)

    def parent_key(obj):
        p = obj.parent

        if p is None or p == root:
            return None

        if obj.parent_type == 'BONE' and p.type == 'ARMATURE' and obj.parent_bone in p.data.bones:
            if p == rig or p.name in armatures:
                return bone_key(p, p.data.bones[obj.parent_bone])

        if p == rig:
            return None

        return object_key(p)

    for obj in objects:
        kind = obj.get(importer.KIND)
        sort = order.get(obj.get(importer.UUID), obj.get(importer.ORDER, 1e9) if kind == 'cubes' else 1e9)

        if kind == 'cubes' and obj.type == 'MESH':
            parent = parent_key(obj)

            for c in cube_ids(obj):
                u = cube_list[c - 1] if 0 < c <= len(cube_list) else None

                if u is None:
                    continue

                key = u if u not in nodes else f"{u}:{obj.name}"
                add(key, 'cube', data_of(u).get('name') or 'cube', parent, order.get(u, 1e9), obj=obj.name, cube=c, uuid=u)

            continue

        if obj.type == 'MESH':
            k = 'mesh'
        elif obj.type == 'ARMATURE':
            k = 'armature'
        else:
            k = 'other'

        data = data_of(obj.get(importer.UUID)) if obj.get(importer.UUID) else {}
        add(object_key(obj), k, obj.name, parent_key(obj), sort, obj=obj.name, open=bool(data.get('isOpen', False)), uuid=obj.get(importer.UUID))

        if obj.type == 'ARMATURE':
            for bone in obj.data.bones:
                parent = bone_key(obj, bone.parent) if bone.parent else object_key(obj)
                add(bone_key(obj, bone), 'bone', bone.name, parent, order.get(bone.get(importer.UUID), 1e9), obj=obj.name, bone=bone.name,
                    uuid=bone.get(importer.UUID))

    return nodes


def outliner_order(root):
    try:
        return json.loads(root.get(importer.OUTLINER_ORDER) or '{}')
    except ValueError:
        return {}


def rows_of(root, text):
    nodes = nodes_of(root)
    children = {}

    for key, n in nodes.items():
        parent = n['parent'] if n['parent'] in nodes else None
        children.setdefault(parent, []).append(key)

    # the model's order, but where the artist put things in another order here (by dragging), theirs
    overrides = outliner_order(root)

    for pkey, keys in children.items():
        place = {u: i for i, u in enumerate(overrides.get('' if pkey is None else nodes[pkey]['uuid'], []))}
        keys.sort(key=lambda k: (0, place[nodes[k]['uuid']], 0, '') if nodes[k]['uuid'] in place else (1, 0, nodes[k]['sort'], nodes[k]['label']))

    text = text.strip().lower()
    shown = None

    if text:
        # what matches, and what it is in
        shown = set()

        for key, n in nodes.items():
            if text in n['label'].lower():
                k = key

                while k is not None and k not in shown:
                    shown.add(k)
                    k = nodes[k]['parent'] if nodes[k]['parent'] in nodes else None

    rows = []

    def walk(key, depth):
        if shown is not None and key not in shown:
            return

        n = nodes[key]
        kids = children.get(key, [])
        # as Blockbench had it, the top level always open
        is_open = shown is not None or opened.get(key, n['open'] or depth == 0)
        rows.append((key, n['kind'], n['label'], n['obj'], n['bone'], n['cube'], depth, bool(kids), bool(is_open and kids), n['color']))

        if is_open:
            for k in kids:
                walk(k, depth + 1)

    for key in children.get(None, []):
        walk(key, 0)

    state['nodes'] = nodes
    state['children'] = children

    return rows


def refresh(context=None, force=False):
    """Brings the outliner's rows up to date with the model, when something changed"""
    context = context or bpy.context
    scene = context.scene

    if scene is None or not hasattr(scene, 'strut_rows'):
        return

    root = link.active_root(context)

    if root is None:
        if len(scene.strut_rows):
            scene.strut_rows.clear()
            state['rows'] = None

        return

    rows = rows_of(root, scene.strut_filter)
    signature = (root.name, tuple(rows))

    if not force and signature == state['rows'] and len(scene.strut_rows) == len(rows):
        return

    state['rows'] = signature
    scene.strut_rows.clear()

    for key, kind, label, obj, bone, cube, depth, has_children, is_open, color in rows:
        r = scene.strut_rows.add()
        r.key, r.kind, r.label, r.obj, r.bone, r.cube = key, kind, label, obj, bone, cube
        r.depth, r.has_children, r.is_open, r.color = depth, has_children, is_open, color

    link.tag_redraw()


def tick():
    try:
        if not bpy.app.background and not drag['active']:
            sync(bpy.context)
            refresh()
            root = link.active_root(bpy.context)

            if root is not None:
                carried = workspace.follow_texture(bpy.context, root)

                if carried is not None:
                    link.dirty.add(root.name)
                    root[link.STATUS] = f"Paint on an old copy of {carried.name} was carried over to the model's own"
                    link.tag_redraw()
    except Exception as e:  # a timer that raises is removed: keep it running
        print('Strut outliner:', e)

    return 0.5


def reveal_key(context, key):
    """Unfolds what it is in and makes its row the active one"""
    node = state['nodes'].get(key)

    if node is None:
        return

    k = node['parent']

    while k is not None and k in state['nodes']:
        opened[k] = True
        k = state['nodes'][k]['parent']

    refresh(context, force=True)
    rows = context.scene.strut_rows

    for i, r in enumerate(rows):
        if r.key == key:
            if context.scene.strut_rows_index != i:
                context.scene.strut_rows_index = i
            break


def selected_keys(context, root, rig):
    """What is selected in the 3D view, as outliner keys: the active one last"""
    nodes = state['nodes']
    by_cube = {(n['obj'], n['cube']): k for k, n in nodes.items() if n['kind'] == 'cube'}
    keys = []
    active = None
    mode = context.mode

    if mode == 'EDIT_MESH':
        for o in context.objects_in_mode:
            if o.get(importer.KIND) == 'cubes':
                bm = bmesh.from_edit_mesh(o.data)
                layer = bm.verts.layers.int.get(importer.ATTR_CUBE)

                if layer is None:
                    continue

                ids = sorted({v[layer] for v in bm.verts if v.select and v[layer] > 0})
                keys += [by_cube[(o.name, c)] for c in ids if (o.name, c) in by_cube]
                last = bm.select_history.active

                if isinstance(last, bmesh.types.BMVert) and (o.name, last[layer]) in by_cube:
                    active = by_cube[(o.name, last[layer])]
                elif isinstance(last, (bmesh.types.BMEdge, bmesh.types.BMFace)) and (o.name, last.verts[0][layer]) in by_cube:
                    active = by_cube[(o.name, last.verts[0][layer])]
            elif object_key(o) in nodes:
                keys.append(object_key(o))

        if context.edit_object is not None and object_key(context.edit_object) in nodes:
            active = active or object_key(context.edit_object)

    elif mode == 'POSE' and rig is not None and context.active_object == rig:
        keys = [bone_key(rig, rig.data.bones[b.name]) for b in rig.pose.bones if b.select and not b.hide]
        active = bone_key(rig, rig.data.bones.active) if rig.data.bones.active is not None else None

    else:
        for o in context.selected_objects:
            if o.get(importer.KIND) == 'cubes':
                keys += [by_cube[(o.name, c)] for c in cube_ids(o) if (o.name, c) in by_cube]
            elif object_key(o) in nodes:
                keys.append(object_key(o))

        a = context.view_layer.objects.active

        if a is not None and a.select_get():
            if object_key(a) in nodes:
                active = object_key(a)
            elif a.get(importer.KIND) == 'cubes':
                active = next((k for k in keys if nodes[k]['obj'] == a.name), None)

    if active is None and keys:
        active = keys[-1]

    return keys, active


def sync(context):
    """What is selected in the 3D view is shown in the outliner: its row highlighted, what it is in unfolded"""
    root = link.active_root(context)

    if root is None or context.scene is None or not hasattr(context.scene, 'strut_rows'):
        return

    rig = link.rig_of(root)

    # the groups' bones are drawn only while a group is being moved
    if rig is not None and not (context.mode == 'POSE' and context.active_object == rig) and rig.visible_get():
        rig.hide_set(True)

    if not state['nodes']:
        refresh(context, force=True)

    keys, active = selected_keys(context, root, rig)
    signature = (context.mode, tuple(keys), active)

    if signature == state.get('selection'):
        return

    state['selection'] = signature
    picked.clear()
    picked.update(k for k in keys if state['nodes'].get(k, {}).get('kind') in ('group', 'cube', 'bone'))

    if active is not None:
        reveal_key(context, active)
    else:
        link.tag_redraw()


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Clicking and dragging rows
# ---------------------------------------------------------------------------------------------------------------------------------------------

drag = {'active': False, 'source': None, 'target': None, 'count': 0, 'busy': False, 'since': 0.0}


def row_index(context, key):
    return next((i for i, r in enumerate(context.scene.strut_rows) if r.key == key), -1)


def on_row_toggle(row, context):
    """A row's button pressed (a press starts a click or a drag), or dragged over (the drag is over this row now)"""
    if drag['busy'] or not row.on:
        return

    key = row.key

    if not drag['active']:
        drag.update(active=True, source=key, target=key, count=1, since=time.time())

        try:
            bpy.ops.strut.outliner_drag('INVOKE_DEFAULT')
        except RuntimeError:
            drag['active'] = False

        return

    previous = drag['target']
    drag['target'] = key
    drag['count'] += 1

    # only the row under the mouse is shown pressed
    if previous != key:
        rows = context.scene.strut_rows
        i = row_index(context, previous)

        if i >= 0:
            drag['busy'] = True
            rows[i].on = False
            drag['busy'] = False

    try:
        context.workspace.status_text_set(drop_text(key))
    except (AttributeError, RuntimeError):
        pass


def drop_text(target):
    node = state['nodes'].get(target)
    source = state['nodes'].get(drag['source'])

    if node is None or source is None or target == drag['source']:
        return 'Strut: drop it on a group to put it in, or on a part to put it after that part'

    if node['kind'] == 'group':
        return f"Strut: release to put {source['label']} in {node['label']}  (Shift: after {node['label']}; Ctrl: before it)"

    return f"Strut: release to put {source['label']} after {node['label']}  (Ctrl: before it)"


def end_drag(context):
    drag.update(active=False, busy=True)

    for r in context.scene.strut_rows:
        if r.on:
            r.on = False

    drag['busy'] = False

    try:
        context.workspace.status_text_set(None)
    except (AttributeError, RuntimeError):
        pass


class STRUT_OT_outliner_drag(bpy.types.Operator):
    """Watches a press on a row: let go there and it is a click, let go on another row and it is dropped there"""
    bl_idname = 'strut.outliner_drag'
    bl_label = 'Drag in the Outliner'
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if not drag['active']:
            return {'FINISHED', 'PASS_THROUGH'}

        if event.type == 'ESC' or event.type == 'RIGHTMOUSE' or (event.type == 'LEFTMOUSE' and event.value == 'PRESS') \
                or time.time() - drag['since'] > 120:
            end_drag(context)
            return {'CANCELLED', 'PASS_THROUGH'}

        # let go where it was pressed: a click (Blender is not dragging the toggle yet, so the release comes here)
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and drag['count'] <= 1:
            source = drag['source']
            end_drag(context)
            i = row_index(context, source)

            if i >= 0:
                if event.ctrl:
                    bpy.ops.strut.outliner_rename('INVOKE_DEFAULT', index=i)
                else:
                    bpy.ops.strut.outliner_click(index=i, extend=event.shift)

            return {'FINISHED', 'PASS_THROUGH'}

        # while Blender drags the toggle over the rows, nothing comes here; the first thing after is when it was let go
        if drag['count'] > 1 and event.type in ('MOUSEMOVE', 'LEFTMOUSE', 'INBETWEEN_MOUSEMOVE'):
            source, target = drag['source'], drag['target']
            end_drag(context)

            if target != source:
                try:
                    drop(context, source, target, before=event.ctrl, beside=event.shift)
                except Exception as e:  # noqa: BLE001 (the artist is told, nothing is left half done in the UI)
                    self.report({'WARNING'}, f"Could not move it: {e}")

            return {'FINISHED', 'PASS_THROUGH'}

        return {'PASS_THROUGH'}


def uuid_of(key):
    """The uuid a row's part is sent as: given one now if it was made in Blender, so the order can name it"""
    node = state['nodes'].get(key)

    if node is None:
        return None

    if node['uuid']:
        return node['uuid']

    obj = bpy.data.objects.get(node['obj'])

    if obj is None:
        return None

    target = obj.data.bones.get(node['bone']) if node['kind'] in ('group', 'bone') else obj

    if target is None:
        return None

    target[importer.UUID] = exporter.new_uuid()
    node['uuid'] = target[importer.UUID]

    return node['uuid']


def drop(context, source, target, before=False, beside=False):
    """Moves what was dragged (the source, or everything picked with it) onto target: into it when it is a group, else beside it"""
    nodes = state['nodes']
    root, rig = model_root_rig(context)
    t = nodes.get(target)

    if t is None or source not in nodes or rig is None:
        return False

    # what is dragged: the row, and what is picked or selected with it when it is one of them
    movable = ('group', 'cube', 'mesh', 'armature', 'other')
    selected = [object_key(o) for o in context.selected_objects]
    moving = [source] + (sorted(picked) if source in picked else []) + (selected if source in selected else [])
    moving = [k for k in dict.fromkeys(moving) if nodes.get(k, {}).get('kind') in movable]

    if t['kind'] == 'group' and not before and not beside:
        parent_key, anchor = target, None
    else:
        parent_key, anchor = t['parent'], target

    if parent_key is not None and nodes.get(parent_key, {}).get('kind') != 'group':
        raise ValueError('parts can be put only in groups or at the model\'s top')

    # a group cannot go into itself
    k = parent_key

    while k is not None:
        if k in moving:
            raise ValueError('a group cannot go into itself')

        k = nodes[k]['parent'] if nodes[k]['parent'] in nodes else None

    bone = nodes[parent_key]['bone'] if parent_key else ''
    siblings = [k for k in state['children'].get(parent_key, []) if k not in moving]
    at = len(siblings) if anchor is None or anchor not in siblings else siblings.index(anchor) + (0 if before else 1)
    order = siblings[:at] + moving + siblings[at:]
    uuids = [uuid_of(k) for k in order]

    move_keys(context, moving, bone)

    overrides = outliner_order(root)
    overrides['' if parent_key is None else uuid_of(parent_key)] = [u for u in uuids if u]
    root[importer.OUTLINER_ORDER] = json.dumps(overrides)
    link.dirty.add(root.name)

    refresh(context, force=True)
    reveal_key(context, source if source in state['nodes'] else target)

    return True


def descendants(key):
    out = []
    stack = list(state['children'].get(key, []))

    while stack:
        k = stack.pop()
        out.append(k)
        stack += state['children'].get(k, [])

    return out


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Selecting
# ---------------------------------------------------------------------------------------------------------------------------------------------

def to_object_mode(context):
    if context.mode != 'OBJECT' and context.view_layer.objects.active is not None:
        bpy.ops.object.mode_set(mode='OBJECT')


def deselect_all(context):
    for o in context.view_layer.objects:
        if o.select_get():
            o.select_set(False)


def select_objects(context, objects, extend=False):
    to_object_mode(context)

    if not extend:
        deselect_all(context)

    objects = [o for o in objects if o.name in context.view_layer.objects and o.visible_get()]

    for o in objects:
        o.select_set(True)

    if objects:
        context.view_layer.objects.active = next((o for o in objects if o.type == 'MESH' and o.get(importer.KIND) != 'cubes'), objects[0])

    return objects


def edit_objects(context, objects, extend=False):
    """Edit Mode on these meshes (with those already in it, when extending)"""
    keep = [o for o in context.objects_in_mode if o.type == 'MESH'] if extend and context.mode == 'EDIT_MESH' else []
    objects = [o for o in keep + [o for o in objects if o not in keep] if o.type == 'MESH']
    objects = select_objects(context, objects)

    if objects:
        bpy.ops.object.mode_set(mode='EDIT')

    return objects


def select_geometry(obj, test, extend):
    """In Edit Mode: selects the vertices of obj that pass test (an index -> bool), and drops the rest unless extending"""
    bm = bmesh.from_edit_mesh(obj.data)

    for v in bm.verts:
        if test(v):
            v.select = True
        elif not extend:
            v.select = False

    bm.select_mode = {'VERT'}
    bm.select_flush_mode()
    bm.select_flush(True)
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)


def select_cube(obj, cube, extend):
    bm = bmesh.from_edit_mesh(obj.data)
    layer = bm.verts.layers.int.get(importer.ATTR_CUBE)

    if layer is not None:
        select_geometry(obj, lambda v: v[layer] == cube, extend)


def row_selected(context, row):
    if row.kind in ('group', 'cube', 'bone'):
        return row.key in picked

    obj = bpy.data.objects.get(row.obj)

    try:
        return obj is not None and obj.select_get()
    except RuntimeError:
        return False


def row_hidden(context, row):
    obj = bpy.data.objects.get(row.obj)

    if obj is None:
        return False

    if row.kind == 'group':
        bone = obj.data.bones.get(row.bone)
        return bone is not None and bool(bone.get(importer.HIDDEN))

    if row.kind in ('mesh', 'armature', 'other'):
        try:
            return obj.hide_get()
        except RuntimeError:
            return False

    return False


def pose_groups(context, rig, names, extend=False):
    """Pose Mode on the groups' rig with these groups' bones selected: only they are drawn, so moving them is moving the groups"""
    if not (context.mode == 'POSE' and context.active_object == rig):
        to_object_mode(context)
        deselect_all(context)
        rig.hide_set(False)
        rig.select_set(True)
        context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode='POSE')

    keep = {b.name for b in rig.pose.bones if b.select} if extend else set()
    chosen = keep | set(names)

    for pb in rig.pose.bones:
        on = pb.name in chosen
        pb.hide = not on
        pb.select = on

    if names and names[-1] in rig.data.bones:
        rig.data.bones.active = rig.data.bones[names[-1]]


def model_root_rig(context):
    root = link.active_root(context)

    return root, (link.rig_of(root) if root is not None else None)


def pick(key, extend):
    if not extend:
        picked.clear()

    if extend and key in picked:
        picked.discard(key)
    else:
        picked.add(key)


class STRUT_OT_outliner_click(bpy.types.Operator):
    """Select it, as in Blockbench (Shift: add to the selection; Ctrl: rename)"""
    bl_idname = 'strut.outliner_click'
    bl_label = 'Select'
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty()
    extend: BoolProperty(default=False, options={'SKIP_SAVE'})

    def invoke(self, context, event):
        if event.ctrl:
            return bpy.ops.strut.outliner_rename('INVOKE_DEFAULT', index=self.index)

        self.extend = event.shift

        return self.execute(context)

    def execute(self, context):
        rows = context.scene.strut_rows

        if not 0 <= self.index < len(rows):
            return {'CANCELLED'}

        row = rows[self.index]
        obj = bpy.data.objects.get(row.obj)

        if obj is None:
            return {'CANCELLED'}

        mode = context.mode
        context.scene.strut_rows_index = self.index

        if row.kind == 'group':
            pick(row.key, self.extend)
            objects, _ = link.group_contents(obj, [row.bone])

            if mode == 'EDIT_MESH':
                meshes = edit_objects(context, objects, self.extend)

                for o in meshes:
                    if o in objects:
                        select_geometry(o, lambda v: True, True)
            else:
                # its pivot, ready to move: moving it (G, R, S or the gizmo) carries everything in it, as in Blockbench
                pose_groups(context, obj, [row.bone], self.extend)

        elif row.kind == 'cube':
            pick(row.key, self.extend)

            if edit_objects(context, [obj], self.extend):
                select_cube(obj, row.cube, self.extend)

        elif row.kind == 'mesh':
            if not self.extend:
                picked.clear()

            if mode == 'EDIT_MESH':
                edit_objects(context, [obj], self.extend)
            else:
                select_objects(context, [obj], self.extend)

        elif row.kind == 'bone':
            pick(row.key, self.extend)
            active = context.active_object

            if mode == 'PAINT_WEIGHT' and active is not None and row.bone in active.vertex_groups:
                # painting weights: the bone's group is the one painted
                active.vertex_groups.active_index = active.vertex_groups[row.bone].index
            else:
                select_objects(context, [obj], self.extend)
                obj.data.bones.active = obj.data.bones.get(row.bone)

        else:
            if not self.extend:
                picked.clear()

            select_objects(context, [obj], self.extend)

        link.tag_redraw()

        return {'FINISHED'}


class STRUT_OT_outliner_rename(bpy.types.Operator):
    """Rename it"""
    bl_idname = 'strut.outliner_rename'
    bl_label = 'Rename'
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty()
    name: StringProperty(name='Name')

    def invoke(self, context, event):
        rows = context.scene.strut_rows

        if not 0 <= self.index < len(rows):
            return {'CANCELLED'}

        if rows[self.index].kind == 'cube':
            self.report({'INFO'}, 'Cubes keep the names Blockbench gave them: rename them there')
            return {'CANCELLED'}

        self.name = rows[self.index].label

        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        rows = context.scene.strut_rows

        if not 0 <= self.index < len(rows) or not self.name.strip():
            return {'CANCELLED'}

        row = rows[self.index]
        obj = bpy.data.objects.get(row.obj)

        if obj is None:
            return {'CANCELLED'}

        if row.kind in ('group', 'bone'):
            # a bone renamed through its data renames the vertex groups weighted to it too
            obj.data.bones[row.bone].name = self.name.strip()
        elif row.kind != 'cube':
            obj.name = self.name.strip()

        refresh(context, force=True)

        return {'FINISHED'}


class STRUT_OT_outliner_fold(bpy.types.Operator):
    """Fold or unfold it (Shift: everything in it too)"""
    bl_idname = 'strut.outliner_fold'
    bl_label = 'Fold'

    key: StringProperty()
    every: BoolProperty(default=False, options={'SKIP_SAVE'})

    def invoke(self, context, event):
        self.every = event.shift
        return self.execute(context)

    def execute(self, context):
        row = next((r for r in context.scene.strut_rows if r.key == self.key), None)
        now = row.is_open if row is not None else opened.get(self.key, False)

        for k in [self.key] + (descendants(self.key) if self.every else []):
            opened[k] = not now

        refresh(context, force=True)

        return {'FINISHED'}


class STRUT_OT_outliner_fold_all(bpy.types.Operator):
    """Unfold everything, or fold it all"""
    bl_idname = 'strut.outliner_fold_all'
    bl_label = 'Fold All'

    open: BoolProperty()

    def execute(self, context):
        refresh(context, force=True)

        for key in state['nodes']:
            opened[key] = self.open

        refresh(context, force=True)

        return {'FINISHED'}


class STRUT_OT_outliner_eye(bpy.types.Operator):
    """Show or hide it, with everything in it (in Blender only: Blockbench's own eye is left as it is)"""
    bl_idname = 'strut.outliner_eye'
    bl_label = 'Show or Hide'
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty()

    def execute(self, context):
        rows = context.scene.strut_rows

        if not 0 <= self.index < len(rows):
            return {'CANCELLED'}

        row = rows[self.index]
        obj = bpy.data.objects.get(row.obj)

        if obj is None:
            return {'CANCELLED'}

        hide = not row_hidden(context, row)

        if row.kind == 'group':
            objects, names = link.group_contents(obj, [row.bone])

            for name in names:
                obj.data.bones[name][importer.HIDDEN] = hide
        else:
            objects = [obj] + list(obj.children_recursive)

        for o in objects:
            if o.name in context.view_layer.objects:
                o.hide_set(hide)

        return {'FINISHED'}


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------------------------------------------------------------------------

def picked_group(context):
    """The group new parts go in: the last group picked, or the group of what is selected"""
    root, rig = model_root_rig(context)

    if rig is None:
        return None

    for key in picked:
        node = state['nodes'].get(key)

        if node is not None and node['kind'] == 'group' and node['bone'] in rig.data.bones:
            return node['bone']

    obj = context.active_object

    if obj is not None and obj.parent == rig and obj.parent_type == 'BONE' and obj.parent_bone in rig.data.bones:
        return obj.parent_bone

    return None


def hang_on(obj, rig, bone_name, root):
    """Parents obj to a group's bone (or the model's root), where it is"""
    matrix = obj.matrix_world.copy()

    if bone_name:
        obj.parent = rig
        obj.parent_type = 'BONE'
        obj.parent_bone = bone_name
    else:
        obj.parent_type = 'OBJECT'
        obj.parent = root

    obj.matrix_parent_inverse = Matrix.Identity(4)
    obj.matrix_world = matrix


def group_pivot(rig, root, bone_name):
    """Where a group's pivot is, as a world matrix in the model's axes"""
    turn = root.matrix_world.to_3x3().normalized().to_4x4()

    if not bone_name or rig is None:
        return Matrix.Translation(root.matrix_world.translation) @ turn

    head = (rig.matrix_world @ rig.pose.bones[bone_name].matrix).translation

    return Matrix.Translation(head) @ turn


def model_material(root):
    for o in link.model_objects(root):
        if o.type == 'MESH':
            for m in o.data.materials:
                if m is not None and m.get(importer.TEXTURE) is not None:
                    return m

    return None


class STRUT_OT_add_group(bpy.types.Operator):
    """Add a group: in the group picked, at its pivot"""
    bl_idname = 'strut.add_group'
    bl_label = 'Add Group'
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(name='Name', default='group')
    parent: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    in_parent: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return model_root_rig(context)[1] is not None

    def execute(self, context):
        root, rig = model_root_rig(context)
        parent = (self.parent or None) if self.in_parent else picked_group(context)
        active = context.view_layer.objects.active
        to_object_mode(context)
        hidden = rig.hide_get()
        rig.hide_set(False)
        context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode='EDIT')
        eb = rig.data.edit_bones.new(self.name)
        eb.head = (0, 0, 0)
        eb.tail = (0, importer.GROUP_BONE_LENGTH, 0)

        if parent:
            eb.matrix = rig.data.edit_bones[parent].matrix.copy()
            eb.parent = rig.data.edit_bones[parent]

        name = eb.name
        bpy.ops.object.mode_set(mode='OBJECT')
        rig.hide_set(hidden)
        context.view_layer.objects.active = active
        key = bone_key(rig, rig.data.bones[name])
        picked.clear()
        picked.add(key)

        if parent:
            opened[bone_key(rig, rig.data.bones[parent])] = True

        refresh(context, force=True)

        return {'FINISHED'}


class STRUT_OT_add_mesh(bpy.types.Operator):
    """Add a mesh: a box in the group picked, at its pivot, ready to edit"""
    bl_idname = 'strut.add_mesh'
    bl_label = 'Add Mesh'
    bl_options = {'REGISTER', 'UNDO'}

    size: IntProperty(name='Size (pixels)', default=8, min=1, max=256)
    name: StringProperty(name='Name', default='mesh')
    parent: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    in_parent: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return link.active_root(context) is not None

    def execute(self, context):
        root, rig = model_root_rig(context)
        group = (self.parent or None) if self.in_parent else picked_group(context)
        to_object_mode(context)

        mesh = bpy.data.meshes.new(self.name)
        bm = bmesh.new()
        bm.loops.layers.uv.new(importer.UV_LAYER)
        bmesh.ops.create_cube(bm, size=self.size * bb.UNIT, calc_uvs=True)
        bm.to_mesh(mesh)
        bm.free()

        material = model_material(root)

        if material is not None:
            mesh.materials.append(material)

        obj = bpy.data.objects.new(self.name, mesh)
        obj[importer.KIND] = 'mesh'
        coll = link.model_collection(root)
        target = next((c for c in coll.children if c.get(importer.PART) == 'meshes'), coll) if coll is not None else context.collection
        target.objects.link(obj)
        obj.matrix_world = group_pivot(rig, root, group)
        hang_on(obj, rig, group, root)
        context.view_layer.update()

        edit_objects(context, [obj])
        bpy.ops.mesh.select_all(action='SELECT')
        picked.clear()

        if group:
            opened[bone_key(rig, rig.data.bones[group])] = True

        refresh(context, force=True)

        return {'FINISHED'}


def cubes_picked(context):
    """The cubes to work on, by cubes object: those touched by the selection in Edit Mode, else those picked in the outliner, else every cube
    of the cubes objects selected"""
    out = {}

    if context.mode == 'EDIT_MESH':
        objects = [o for o in context.objects_in_mode if o.get(importer.KIND) == 'cubes']
        to_object_mode(context)

        for o in objects:
            attr = o.data.attributes.get(importer.ATTR_CUBE)

            if attr is None:
                continue

            values = [0] * len(o.data.vertices)
            attr.data.foreach_get('value', values)
            ids = {values[v.index] for v in o.data.vertices if v.select and values[v.index] > 0}

            if ids:
                out[o.name] = ids

        return out

    for key in picked:
        node = state['nodes'].get(key)

        if node is not None and node['kind'] == 'cube':
            out.setdefault(node['obj'], set()).add(node['cube'])

    if out:
        return out

    for o in context.selected_objects:
        if o.get(importer.KIND) == 'cubes' and o.type == 'MESH':
            out[o.name] = set(cube_ids(o))

    return out


def keep_cubes(mesh, ids, keep):
    """Keeps only the cubes in ids (or all but them) in a cubes object's mesh"""
    bm = bmesh.new()
    bm.from_mesh(mesh)
    layer = bm.verts.layers.int.get(importer.ATTR_CUBE)

    if layer is not None:
        gone = [v for v in bm.verts if (v[layer] in ids) != keep]
        bmesh.ops.delete(bm, geom=gone, context='VERTS')

    bm.to_mesh(mesh)
    bm.free()


def weld(mesh):
    """One surface: corners that meet are one vertex, and the faces where two cubes touch (inside the mesh now) go"""
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    by_corners = {}

    for f in bm.faces:
        by_corners.setdefault(frozenset(f.verts), []).append(f)

    inside = [f for faces in by_corners.values() if len(faces) > 1 for f in faces]

    if inside:
        bmesh.ops.delete(bm, geom=inside, context='FACES_ONLY')

    loose = [v for v in bm.verts if not v.link_faces]

    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')

    bm.to_mesh(mesh)
    bm.free()


def cubes_to_mesh(context, chosen, name=None, join=True):
    """Turns the chosen cubes ({cubes object: cube numbers}) into one mesh, in the group of the first; returns the mesh object"""
    to_object_mode(context)
    root = link.root_of(bpy.data.objects[next(iter(chosen))])
    coll = link.model_collection(root)
    meshes_coll = next((c for c in coll.children if c.get(importer.PART) == 'meshes'), coll)
    pieces = []
    emptied = []
    tree, cube_list = snapshot(root)
    first_name = None

    for obj_name, ids in chosen.items():
        src = bpy.data.objects[obj_name]
        piece = src.copy()
        piece.data = src.data.copy()
        meshes_coll.objects.link(piece)

        if first_name is None and tree is not None:
            u = cube_list[min(ids) - 1] if 0 < min(ids) <= len(cube_list) else None
            first_name = (tree.data(u) or {}).get('name') if u else None

        keep_cubes(piece.data, ids, keep=True)
        keep_cubes(src.data, ids, keep=False)
        pieces.append(piece)

        if not src.data.vertices:
            emptied.append(src)

    result = pieces[0]

    if len(pieces) > 1:
        deselect_all(context)

        for p in pieces:
            p.select_set(True)

        context.view_layer.objects.active = result

        with context.temp_override(active_object=result, selected_editable_objects=pieces, selected_objects=pieces):
            bpy.ops.object.join()

    mesh = result.data

    for attr in (importer.ATTR_CUBE, importer.ATTR_CORNER, importer.ATTR_VKEY, importer.ATTR_FKEY):
        if attr in mesh.attributes:
            mesh.attributes.remove(mesh.attributes[attr])

    for prop in (importer.UUID, importer.BLENDER_NAME, importer.ORDER, importer.VKEYS, importer.FKEYS, importer.EXTRA):
        if prop in result:
            del result[prop]

    result[importer.KIND] = 'mesh'

    if join:
        weld(mesh)

    result.name = mesh.name = name or (f"{first_name} mesh" if first_name else 'mesh')

    for src in emptied:
        data = src.data
        bpy.data.objects.remove(src)

        if data.users == 0:
            bpy.data.meshes.remove(data)

    return result


class STRUT_OT_to_mesh(bpy.types.Operator):
    """Make the cubes picked (in Edit Mode: the cubes the selection touches) into one mesh, the corners where they meet joined and the faces
    where they touch removed. Their UVs and textures come with them. Sent to Blockbench, they are one mesh in place of the cubes"""
    bl_idname = 'strut.to_mesh'
    bl_label = 'Cubes to Mesh'
    bl_options = {'REGISTER', 'UNDO'}

    join: BoolProperty(name='Join where they meet', default=True,
                       description='Join the corners where the cubes meet into one vertex, and drop the faces where they touch')

    @classmethod
    def poll(cls, context):
        return link.active_root(context) is not None

    def execute(self, context):
        was_edit = context.mode == 'EDIT_MESH'
        chosen = cubes_picked(context)

        if not chosen:
            self.report({'INFO'}, 'Pick cubes in the outliner, or select them in Edit Mode, first')
            return {'CANCELLED'}

        count = sum(len(v) for v in chosen.values())
        result = cubes_to_mesh(context, chosen, join=self.join)
        picked.clear()

        if was_edit:
            edit_objects(context, [result])
        else:
            select_objects(context, [result])

        refresh(context, force=True)
        self.report({'INFO'}, f"{count} cube(s) made into the mesh {result.name}")

        return {'FINISHED'}


def group_items(self, context):
    root, rig = model_root_rig(context)
    items = [('/', '(the model, in no group)', '', 'OUTLINER_OB_EMPTY', 0)]

    if rig is None:
        return items

    def walk(bone, depth):
        items.append((bone.name, '   ' * depth + bone.name, '', 'GROUP_BONE', len(items)))

        for child in bone.children:
            walk(child, depth + 1)

    for bone in rig.data.bones:
        if bone.parent is None:
            walk(bone, 0)

    group_items.cache = items  # Blender needs the strings kept alive

    return items


class STRUT_OT_move_to_group(bpy.types.Operator):
    """Move it (or what is selected and picked) into another group, keeping where it is"""
    bl_idname = 'strut.move_to_group'
    bl_label = 'Move to Group'
    bl_options = {'REGISTER', 'UNDO'}
    bl_property = 'target'

    target: EnumProperty(name='Group', items=group_items)
    key: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return model_root_rig(context)[1] is not None

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        root, rig = model_root_rig(context)
        target = '' if self.target == '/' else self.target
        chosen_cubes = {} if self.key else cubes_picked(context)
        keys = [self.key] if self.key else list(picked) + [object_key(o) for o in context.selected_objects]
        moved = move_keys(context, keys, target, chosen_cubes)

        if target:
            reveal_key(context, bone_key(rig, rig.data.bones[target]))

        refresh(context, force=True)
        self.report({'INFO'}, f"{moved} moved into {target or 'the model'}")

        return {'FINISHED'} if moved else {'CANCELLED'}


def move_keys(context, keys, target, chosen_cubes=None):
    """Moves the parts and groups named by keys into the group target ('' for the model's top), each kept where it is in the world"""
    root, rig = model_root_rig(context)
    chosen_cubes = dict(chosen_cubes or {})
    to_object_mode(context)
    nodes = state['nodes']
    groups, objects = [], []

    for k in keys:
        node = nodes.get(k)

        if node is None:
            continue

        if node['kind'] == 'group':
            groups.append(node['bone'])
        elif node['kind'] == 'cube':
            chosen_cubes.setdefault(node['obj'], set()).add(node['cube'])
        elif node['kind'] in ('mesh', 'armature', 'other'):
            objects.append(bpy.data.objects.get(node['obj']))

    moved = 0

    for obj in objects:
        if obj is not None and obj not in (root, rig) and obj.get(importer.KIND) != 'cubes':
            hang_on(obj, rig, target, root)
            moved += 1

    if chosen_cubes:
        moved += move_cubes(context, chosen_cubes, rig, target, root)

    groups = [g for g in dict.fromkeys(groups) if g in rig.data.bones and g != target
              and not (target and rig.data.bones[target] in [rig.data.bones[g]] + list(rig.data.bones[g].children_recursive))]

    if groups:
        with rig_edit(context, rig):
            for g in groups:
                rig.data.edit_bones[g].parent = rig.data.edit_bones[target] if target else None

        moved += len(groups)

    context.view_layer.update()

    return moved


class rig_edit:
    """Edit Mode on the groups' rig, everything bone-parented kept where it is in the world"""

    def __init__(self, context, rig, apply_pose=False):
        self.context, self.rig, self.apply_pose = context, rig, apply_pose

    def __enter__(self):
        context, rig = self.context, self.rig
        to_object_mode(context)
        self.active = context.view_layer.objects.active
        self.hidden = rig.hide_get()
        context.view_layer.update()
        self.places = {o: o.matrix_world.copy() for o in rig.children_recursive}
        rig.hide_set(False)
        context.view_layer.objects.active = rig

        if self.apply_pose:
            # what the groups are posed to becomes where they are, so their bones can be moved where they are seen
            bpy.ops.object.mode_set(mode='POSE')
            hidden = {b.name for b in rig.pose.bones if b.hide}

            for b in rig.pose.bones:
                b.hide = False

            bpy.ops.pose.armature_apply(selected=False)

            for b in rig.pose.bones:
                b.hide = b.name in hidden

        bpy.ops.object.mode_set(mode='EDIT')

        return self

    def __exit__(self, *exc):
        context, rig = self.context, self.rig
        bpy.ops.object.mode_set(mode='OBJECT')
        context.view_layer.update()

        for o, m in self.places.items():
            if o.name in bpy.data.objects:
                o.matrix_world = m

        context.view_layer.update()
        rig.hide_set(self.hidden)
        context.view_layer.objects.active = self.active if self.active is not None and self.active.name in bpy.data.objects else None

        return False


def cubes_object_of(rig, root, bone_name):
    """The object holding a group's cubes (or the model's own cubes, outside any group), if it has one"""
    for o in (rig.children if bone_name else root.children):
        if o.get(importer.KIND) == 'cubes' and o.type == 'MESH' and (not bone_name or (o.parent_type == 'BONE' and o.parent_bone == bone_name)):
            return o

    return None


def move_cubes(context, chosen, rig, target, root):
    """Moves cubes ({cubes object: cube numbers}) into another group's cubes object, where they are in the world"""
    moved = 0
    dest = cubes_object_of(rig, root, target)

    for name, ids in chosen.items():
        src = bpy.data.objects.get(name)

        if src is None or src == dest:
            continue

        piece = src.copy()
        piece.data = src.data.copy()

        for coll in src.users_collection:
            coll.objects.link(piece)

        keep_cubes(piece.data, ids, keep=True)
        keep_cubes(src.data, ids, keep=False)
        hang_on(piece, rig, target, root)
        moved += len(ids)

        if dest is None:
            piece.name = piece.data.name = f"{target or root.name} cubes"
            dest = piece
        else:
            context.view_layer.update()

            with context.temp_override(active_object=dest, selected_editable_objects=[dest, piece], selected_objects=[dest, piece]):
                bpy.ops.object.join()

        if not src.data.vertices:
            data = src.data
            bpy.data.objects.remove(src)

            if data.users == 0:
                bpy.data.meshes.remove(data)

    return moved


class STRUT_OT_group_pivot(bpy.types.Operator):
    """Move the group's pivot, and nothing in it (as Blockbench's Pivot Tool does): to the 3D cursor, or to the middle of what is in it"""
    bl_idname = 'strut.group_pivot'
    bl_label = 'Set Pivot'
    bl_options = {'REGISTER', 'UNDO'}

    bone: StringProperty()
    where: EnumProperty(items=[('CURSOR', '3D Cursor', ''), ('CONTENTS', 'Middle of Contents', '')])

    def execute(self, context):
        root, rig = model_root_rig(context)

        if rig is None or self.bone not in rig.data.bones:
            return {'CANCELLED'}

        posing = context.mode == 'POSE' and context.active_object == rig

        if self.where == 'CURSOR':
            point = context.scene.cursor.location.copy()
        else:
            objects, _ = link.group_contents(rig, [self.bone])
            corners = [o.matrix_world @ Vector(c) for o in objects if o.type == 'MESH' for c in o.bound_box]

            if not corners:
                return {'CANCELLED'}

            point = sum(((min(c[i] for c in corners) + max(c[i] for c in corners)) / 2 * Vector([i == 0, i == 1, i == 2])
                         for i in range(3)), Vector())

        with rig_edit(context, rig, apply_pose=True):
            eb = rig.data.edit_bones[self.bone]
            delta = rig.matrix_world.inverted() @ point - eb.head
            eb.head += delta
            eb.tail += delta

        if posing:
            pose_groups(context, rig, [self.bone])

        return {'FINISHED'}


class STRUT_OT_delete_group(bpy.types.Operator):
    """Delete the group; what is in it stays where it is, in the group around it (as Blockbench's Resolve Group does)"""
    bl_idname = 'strut.delete_group'
    bl_label = 'Delete Group, Keep Contents'
    bl_options = {'REGISTER', 'UNDO'}

    bone: StringProperty()

    def execute(self, context):
        root, rig = model_root_rig(context)

        if rig is None or self.bone not in rig.data.bones:
            return {'CANCELLED'}

        to_object_mode(context)
        bone = rig.data.bones[self.bone]
        parent = bone.parent.name if bone.parent else ''

        for o in list(rig.children):
            if o.parent_type == 'BONE' and o.parent_bone == self.bone:
                if o.get(importer.KIND) == 'cubes' and cubes_object_of(rig, root, parent) is not None:
                    move_cubes(context, {o.name: set(cube_ids_now(o))}, rig, parent, root)
                else:
                    hang_on(o, rig, parent, root)

        with rig_edit(context, rig):
            eb = rig.data.edit_bones[self.bone]

            for child in list(eb.children):
                child.parent = eb.parent

            rig.data.edit_bones.remove(eb)

        picked.clear()
        refresh(context, force=True)

        return {'FINISHED'}


def cube_ids_now(obj):
    state['cubes'].pop(obj.name, None)
    return cube_ids(obj)


class STRUT_OT_delete_item(bpy.types.Operator):
    """Delete it"""
    bl_idname = 'strut.delete_item'
    bl_label = 'Delete'
    bl_options = {'REGISTER', 'UNDO'}

    key: StringProperty()

    def execute(self, context):
        node = state['nodes'].get(self.key)

        if node is None:
            return {'CANCELLED'}

        to_object_mode(context)
        obj = bpy.data.objects.get(node['obj'])

        if obj is None:
            return {'CANCELLED'}

        if node['kind'] == 'cube':
            keep_cubes(obj.data, {node['cube']}, keep=False)

            if not obj.data.vertices:
                bpy.data.objects.remove(obj)
        elif node['kind'] in ('mesh', 'armature', 'other'):
            bpy.data.objects.remove(obj)
        else:
            return {'CANCELLED'}

        picked.discard(self.key)
        refresh(context, force=True)

        return {'FINISHED'}


class STRUT_OT_group_contents(bpy.types.Operator):
    """Select everything in the group (to move its parts and not its pivot, or to edit them all)"""
    bl_idname = 'strut.group_contents'
    bl_label = 'Select Contents'
    bl_options = {'REGISTER', 'UNDO'}

    bone: StringProperty()
    edit: BoolProperty(default=False)

    def execute(self, context):
        root, rig = model_root_rig(context)

        if rig is None or self.bone not in rig.data.bones:
            return {'CANCELLED'}

        objects, _ = link.group_contents(rig, [self.bone])

        if self.edit:
            for o in edit_objects(context, objects):
                select_geometry(o, lambda v: True, True)
        else:
            select_objects(context, objects)

        return {'FINISHED'}


class STRUT_OT_show_kind(bpy.types.Operator):
    """Show or hide every part of this kind"""
    bl_idname = 'strut.show_kind'
    bl_label = 'Show or Hide'
    bl_options = {'REGISTER', 'UNDO'}

    kind: StringProperty()

    def execute(self, context):
        root = link.active_root(context)

        if root is None:
            return {'CANCELLED'}

        objects = kind_objects(root, self.kind)
        hide = any(o.visible_get() for o in objects)

        for o in objects:
            if o.name in context.view_layer.objects:
                o.hide_set(hide)

        return {'FINISHED'}


def kind_objects(root, kind):
    out = []

    for o in link.model_objects(root):
        k = o.get(importer.KIND)

        if kind == 'cubes' and k == 'cubes':
            out.append(o)
        elif kind == 'meshes' and o.type == 'MESH' and k != 'cubes':
            out.append(o)
        elif kind == 'armatures' and o.type == 'ARMATURE' and k != 'rig':
            out.append(o)

    return out


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------------------------------------------------------------------------

class STRUT_UL_outliner(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        layout.context_pointer_set('strut_row', item)
        split = layout.split(factor=0.9, align=True)
        row = split.row(align=True)
        row.alignment = 'LEFT'

        if item.depth:
            pad = row.row()
            pad.ui_units_x = item.depth * 0.45
            pad.label(text='')

        if item.has_children:
            row.operator('strut.outliner_fold', text='', emboss=False,
                         icon='DISCLOSURE_TRI_DOWN' if item.is_open else 'DISCLOSURE_TRI_RIGHT').key = item.key
        else:
            row.label(text='', icon='BLANK1')

        if item.kind == 'group':
            icon = GROUP_ICONS[item.color] if 0 <= item.color < len(GROUP_ICONS) else 'OUTLINER_COLLECTION'
        else:
            icon = ICONS.get(item.kind, 'DOT')

        selected = row_selected(context, item)
        row.prop(item, 'on', text=item.label, icon=icon, toggle=True, emboss=selected)

        if item.kind in ('group', 'mesh', 'armature', 'other'):
            eye = split.row()
            eye.alignment = 'RIGHT'
            eye.operator('strut.outliner_eye', text='', emboss=False, icon='HIDE_ON' if row_hidden(context, item) else 'HIDE_OFF').index = index

    def draw_filter(self, context, layout):
        pass

    def filter_items(self, context, data, propname):
        return [], []


def draw_outliner(layout, context):
    scene = context.scene
    root = link.active_root(context)

    if root is None:
        return

    row = layout.row(align=True)

    for kind, label, icon in (('cubes', 'Cubes', 'MESH_CUBE'), ('meshes', 'Meshes', 'MESH_ICOSPHERE'), ('armatures', 'Bones', 'OUTLINER_OB_ARMATURE')):
        objects = kind_objects(root, kind)

        if objects:
            shown = any(o.visible_get() for o in objects)
            row.operator('strut.show_kind', text=label, icon=icon, depress=shown).kind = kind

    row = layout.row(align=True)
    row.prop(scene, 'strut_filter', text='', icon='VIEWZOOM')
    row.operator('strut.outliner_fold_all', text='', icon='DISCLOSURE_TRI_DOWN').open = True
    row.operator('strut.outliner_fold_all', text='', icon='DISCLOSURE_TRI_RIGHT').open = False

    row = layout.row(align=True)
    row.operator('strut.add_group', text='Group', icon='ADD')
    row.operator('strut.add_mesh', text='Mesh', icon='ADD')
    row.operator('strut.to_mesh', text='To Mesh', icon='MOD_REMESH')
    row.operator('strut.move_to_group', text='', icon='FILE_PARENT')

    layout.template_list('STRUT_UL_outliner', '', scene, 'strut_rows', scene, 'strut_rows_index', rows=24)
    layout.label(text='Click: select. Shift: add. Right-click: more.')


def row_menu(self, context):
    """Right-click on a row of the outliner: what can be done with it"""
    row = getattr(context, 'strut_row', None)

    if row is None or not isinstance(row, StrutRow):
        return

    rows = context.scene.strut_rows
    index = next((i for i, r in enumerate(rows) if r.key == row.key), -1)
    layout = self.layout
    layout.operator_context = 'INVOKE_DEFAULT'
    icon = (GROUP_ICONS[row.color] if 0 <= row.color < len(GROUP_ICONS) else 'OUTLINER_COLLECTION') if row.kind == 'group' else ICONS.get(row.kind, 'DOT')
    layout.label(text=row.label, icon=icon)

    if row.kind != 'cube':
        layout.operator('strut.outliner_rename', text='Rename…', icon='SORTALPHA').index = index

    if row.kind == 'group':
        layout.operator('strut.outliner_click', text='Move Group (G, R, S)', icon='OBJECT_ORIGIN').index = index
        op = layout.operator('strut.group_contents', text='Select Contents', icon='RESTRICT_SELECT_OFF')
        op.bone = row.bone
        op = layout.operator('strut.group_contents', text='Edit Contents', icon='EDITMODE_HLT')
        op.bone, op.edit = row.bone, True
        layout.separator()
        op = layout.operator('strut.group_pivot', text='Pivot to 3D Cursor', icon='PIVOT_CURSOR')
        op.bone, op.where = row.bone, 'CURSOR'
        op = layout.operator('strut.group_pivot', text='Pivot to Middle of Contents', icon='PIVOT_BOUNDBOX')
        op.bone, op.where = row.bone, 'CONTENTS'
        layout.separator()
        op = layout.operator('strut.add_group', text='Add Group Inside', icon='COLLECTION_NEW')
        op.parent, op.in_parent = row.bone, True
        op = layout.operator('strut.add_mesh', text='Add Mesh Inside', icon='MESH_CUBE')
        op.parent, op.in_parent = row.bone, True
    elif row.kind == 'cube':
        layout.operator('strut.outliner_click', text='Edit Cube', icon='EDITMODE_HLT').index = index
        layout.operator('strut.to_mesh', text='To Mesh (with the cubes picked)', icon='MOD_REMESH')
    elif row.kind == 'mesh':
        op = layout.operator('strut.edit_item', text='Edit Mesh', icon='EDITMODE_HLT')
        op.key = row.key

    if row.kind != 'bone':
        layout.separator()
        layout.operator('strut.move_to_group', text='Move to Group…', icon='FILE_PARENT').key = row.key

    if row.has_children:
        op = layout.operator('strut.outliner_fold', text='Fold All Inside' if row.is_open else 'Unfold All Inside',
                             icon='DISCLOSURE_TRI_RIGHT' if row.is_open else 'DISCLOSURE_TRI_DOWN')
        op.key, op.every = row.key, True

    if row.kind in ('group', 'mesh', 'armature', 'other'):
        layout.operator('strut.outliner_eye', text='Show' if row_hidden(context, row) else 'Hide',
                        icon='HIDE_OFF' if row_hidden(context, row) else 'HIDE_ON').index = index

    if row.kind == 'group':
        layout.operator('strut.delete_group', text='Delete Group, Keep Contents', icon='TRASH').bone = row.bone
    elif row.kind in ('cube', 'mesh', 'armature', 'other'):
        layout.operator('strut.delete_item', text='Delete', icon='TRASH').key = row.key

    layout.separator()


class STRUT_OT_edit_item(bpy.types.Operator):
    """Edit Mode on it"""
    bl_idname = 'strut.edit_item'
    bl_label = 'Edit'
    bl_options = {'REGISTER', 'UNDO'}

    key: StringProperty()

    def execute(self, context):
        node = state['nodes'].get(self.key)
        obj = bpy.data.objects.get(node['obj']) if node else None

        if obj is None or obj.type != 'MESH':
            return {'CANCELLED'}

        edit_objects(context, [obj])

        return {'FINISHED'}


def on_filter(self, context):
    refresh(context, force=True)


CLASSES = (StrutRow, STRUT_OT_outliner_drag, STRUT_OT_outliner_click, STRUT_OT_outliner_rename, STRUT_OT_outliner_fold, STRUT_OT_outliner_fold_all, STRUT_OT_outliner_eye,
           STRUT_OT_add_group, STRUT_OT_add_mesh, STRUT_OT_to_mesh, STRUT_OT_move_to_group, STRUT_OT_show_kind, STRUT_OT_group_pivot,
           STRUT_OT_delete_group, STRUT_OT_delete_item, STRUT_OT_group_contents, STRUT_OT_edit_item, STRUT_UL_outliner)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)

    bpy.types.Scene.strut_rows = CollectionProperty(type=StrutRow)
    bpy.types.Scene.strut_rows_index = IntProperty(default=-1)
    bpy.types.Scene.strut_filter = StringProperty(name='Search', description='Show only the parts whose names have this in them',
                                                  update=on_filter, options={'TEXTEDIT_UPDATE'})

    bpy.types.UI_MT_button_context_menu.prepend(row_menu)

    if not bpy.app.timers.is_registered(tick):
        bpy.app.timers.register(tick, first_interval=0.5, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)

    bpy.types.UI_MT_button_context_menu.remove(row_menu)

    del bpy.types.Scene.strut_filter
    del bpy.types.Scene.strut_rows_index
    del bpy.types.Scene.strut_rows

    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
