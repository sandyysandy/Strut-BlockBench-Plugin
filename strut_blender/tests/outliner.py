"""
Run in Blender:  blender --background --factory-startup --python tests/outliner.py

The Strut outliner: it lists the model as Blockbench does (every group, cube, mesh and bone, in the model's order), its search keeps what
matches and what it is in, clicking selects as Blockbench does (a group its contents, a cube on its own in Edit Mode), and its tools make what
Blockbench would: cubes made into one mesh, a new group, a new mesh in it, a part moved to another group, a group renamed
"""

import os
import sys
import traceback
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness  # noqa: E402
import bpy  # noqa: E402
import strut_bridge  # noqa: E402
from strut_bridge import exporter, importer, link, outliner  # noqa: E402

failures = []


def check(what, ok, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what + (f"  ({detail})" if detail and not ok else ''), flush=True)

    if not ok:
        failures.append(what)


def rows():
    # copies: the outliner's rows are made again each time it changes
    fields = ('key', 'kind', 'label', 'obj', 'bone', 'cube', 'depth', 'has_children', 'is_open')
    return [SimpleNamespace(**{f: getattr(r, f) for f in fields}) for r in bpy.context.scene.strut_rows]


def index_of(key):
    return next(i for i, r in enumerate(rows()) if r.key == key)


def sent(root):
    bpy.context.view_layer.update()
    _, doc = exporter.send(bpy.context, root, dry_run=True)
    return importer.Tree(doc)


def main():
    strut_bridge.register()
    path = harness.rich_model()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    root = importer.import_model(bpy.context, path)
    bpy.context.view_layer.objects.active = root
    tree = importer.Tree(importer.read_document(path))
    rig = link.rig_of(root)

    check('the groups\' bones are not drawn', rig.hide_get())

    bpy.ops.strut.outliner_fold_all(open=True)
    keys = [r.key for r in rows()]
    groups = [u for u in tree.order if tree.kind(u) == 'group']
    cubes = [u for u in tree.order if tree.kind(u) == 'cube']
    check('every group is listed once', sorted(k for k in keys if k in set(groups)) == sorted(groups), len(groups))
    check('every cube is listed once', sorted(k for k in keys if k in set(cubes)) == sorted(cubes), len(cubes))
    meshes = [r for r in rows() if r.kind == 'mesh']
    check('every mesh is listed', len(meshes) == sum(1 for u in tree.order if tree.kind(u) == 'mesh'))

    # in the model's order: the groups, cubes and meshes under each group as Blockbench has them
    order = {u: i for i, u in enumerate(tree.order)}
    ok = True

    for r in rows():
        if r.kind != 'group':
            continue

        kids = [k for k in outliner.state['children'].get(r.key, []) if k in order]
        ok = ok and kids == sorted(kids, key=lambda k: order[k])

    check('each group\'s contents in the model\'s order', ok)
    depth_ok = all(r.depth == 0 or any(p.key == outliner.state['nodes'][r.key]['parent'] for p in rows()) for r in rows())
    check('each row sits under its parent', depth_ok)

    # folding
    top = next(r for r in rows() if r.kind == 'group' and r.has_children)
    n = len(rows())
    bpy.ops.strut.outliner_fold(key=top.key)
    check('a group folds', len(rows()) < n and not rows()[index_of(top.key)].is_open)
    bpy.ops.strut.outliner_fold(key=top.key)
    check('and unfolds', len(rows()) == n)

    # search
    deep = max((r for r in rows() if r.kind == 'cube'), key=lambda r: r.depth)
    bpy.context.scene.strut_filter = deep.label
    found = rows()
    check('the search keeps what matches and what it is in', any(r.key == deep.key for r in found)
          and all(deep.label.lower() in r.label.lower() or r.kind == 'group' for r in found) and len(found) < n, len(found))
    bpy.context.scene.strut_filter = ''

    # clicking a group: its pivot, ready to move
    group = max((r for r in rows() if r.kind == 'group'), key=lambda r: len(link.group_contents(rig, [r.bone])[0]))
    bpy.ops.strut.outliner_click(index=index_of(group.key))
    shown = [b.name for b in rig.pose.bones if not b.hide]
    check('a group click: its pivot alone, in Pose Mode', bpy.context.mode == 'POSE' and shown == [group.bone]
          and [b.name for b in rig.pose.bones if b.select] == [group.bone], shown[:4])
    bpy.ops.strut.group_contents(bone=group.bone)
    contents = {o for o in link.group_contents(rig, [group.bone])[0] if o.visible_get()}
    check('Select Contents takes what is in it', set(bpy.context.selected_objects) == contents and contents, len(contents))

    # clicking a cube: Edit Mode, that cube alone
    cube = next(r for r in rows() if r.kind == 'cube')
    bpy.ops.strut.outliner_click(index=index_of(cube.key))
    obj = bpy.data.objects[cube.obj]
    bpy.ops.object.mode_set(mode='OBJECT')
    attr = obj.data.attributes[importer.ATTR_CUBE]
    chosen = {v.index for v in obj.data.vertices if v.select}
    check('a cube is selected on its own, in Edit Mode', chosen and all(attr.data[i].value == cube.cube for i in chosen)
          and all(v.index in chosen for v in obj.data.vertices if attr.data[v.index].value == cube.cube), len(chosen))

    # two cubes of different groups, made into one mesh
    by_obj = {}

    for r in rows():
        if r.kind == 'cube':
            by_obj.setdefault(r.obj, []).append(r)

    two = [v[0] for v in list(by_obj.values())[:2]]
    before = sent(root)
    bpy.ops.strut.outliner_click(index=index_of(two[0].key))
    bpy.ops.strut.outliner_click(index=index_of(two[1].key), extend=True)
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.strut.to_mesh()
    after = sent(root)
    made = [u for u in after.nodes if u not in before.nodes]
    check('the cubes are gone', all(r.key not in after.nodes for r in two))
    check('one mesh in their place', len(made) == 1 and after.kind(made[0]) == 'mesh', made)

    if made:
        m = after.data(made[0])
        check('it has their corners and faces', 0 < len(m['vertices']) <= 16 and 0 < len(m['faces']) <= 12, (len(m['vertices']), len(m['faces'])))
        check('its faces keep a texture', all(f.get('texture') is not None for f in m['faces'].values()))

    untouched = [u for u in before.nodes if u not in {r.key for r in two} and before.kind(u) in ('cube', 'mesh', 'group')]
    check('nothing else changes', all(after.data(u) == before.data(u) for u in untouched))

    # a new group in a group, a new mesh in it
    bpy.ops.strut.outliner_click(index=index_of(group.key))
    bpy.ops.strut.add_group(name='added')
    bpy.ops.strut.add_mesh(name='new part', size=4)
    bpy.ops.object.mode_set(mode='OBJECT')
    after = sent(root)
    added = [u for u in after.nodes if after.kind(u) == 'group' and after.data(u).get('name') == 'added']
    check('a new group, in the group picked', len(added) == 1 and after.parent(added[0]) == rig.data.bones[group.bone].get(importer.UUID))
    part = [u for u in after.nodes if after.kind(u) == 'mesh' and after.data(u).get('name') == 'new part']
    check('a new mesh, in the new group', len(part) == 1 and added and after.parent(part[0]) == added[0])

    # moved out of its group
    obj = bpy.data.objects['new part']
    outliner.select_objects(bpy.context, [obj])
    outliner.picked.clear()
    bpy.ops.strut.move_to_group(target='/')
    after = sent(root)
    check('a part moved to the model\'s top', part and after.parent(part[0]) is None)

    # renamed
    outliner.refresh(bpy.context, force=True)
    bpy.ops.strut.outliner_rename(index=index_of(group.key), name='renamed')
    after = sent(root)
    check('a group renamed', after.data(rig.data.bones['renamed'].get(importer.UUID)).get('name') == 'renamed')

    # the kinds shown or hidden at once
    bpy.ops.strut.show_kind(kind='cubes')
    check('the cubes hide at once', not any(o.visible_get() for o in outliner.kind_objects(root, 'cubes')))
    bpy.ops.strut.show_kind(kind='cubes')
    check('and show again', all(o.visible_get() for o in outliner.kind_objects(root, 'cubes')))

    # what is selected in the 3D view is shown in the outliner
    bpy.ops.strut.outliner_fold_all(open=False)
    def depth(key):
        n = 0

        while outliner.state['nodes'][key]['parent'] in outliner.state['nodes']:
            key = outliner.state['nodes'][key]['parent']
            n += 1

        return n

    deep = max(((k, n) for k, n in outliner.state['nodes'].items() if n['kind'] == 'cube'), key=lambda kn: depth(kn[0]))
    key, node = deep
    obj = bpy.data.objects[node['obj']]
    outliner.edit_objects(bpy.context, [obj])
    outliner.select_cube(obj, node['cube'], False)
    outliner.sync(bpy.context)
    r = rows()
    check('a cube selected in the 3D view is unfolded to and made the active row', any(x.key == key for x in r)
          and r[bpy.context.scene.strut_rows_index].key == key and key in outliner.picked)
    bpy.ops.object.mode_set(mode='OBJECT')

    # the pivot moved, and nothing in it
    outliner.refresh(bpy.context, force=True)
    groups_with_cubes = [b.name for b in rig.data.bones if outliner.cubes_object_of(rig, root, b.name) is not None]
    g, other = groups_with_cubes[0], groups_with_cubes[1]
    before = sent(root)
    bpy.context.scene.cursor.location = (rig.matrix_world @ rig.pose.bones[other].matrix).translation
    bpy.ops.strut.group_pivot(bone=g, where='CURSOR')
    after = sent(root)
    gu, ou = rig.data.bones[g].get(importer.UUID), rig.data.bones[other].get(importer.UUID)
    close = lambda a, b: all(abs(x - y) < 2e-3 for x, y in zip(a, b))
    check('Pivot to 3D Cursor moves the pivot', close(after.data(gu)['origin'], after.data(ou)['origin']),
          (after.data(gu)['origin'], after.data(ou)['origin']))
    cubes_in = [u for u in before.nodes if before.kind(u) == 'cube' and before.parent(u) == gu]
    check('and nothing in the group', all(close(after.data(u)['from'], before.data(u)['from']) and close(after.data(u)['to'], before.data(u)['to'])
                                          for u in cubes_in) and cubes_in)

    # a cube moved into another group stays where it is
    outliner.refresh(bpy.context, force=True)
    cube_key = cubes_in[0]
    bpy.ops.strut.move_to_group(target=other, key=cube_key)
    after2 = sent(root)
    check('a cube moved to another group', after2.parent(cube_key) == ou and close(after2.data(cube_key)['from'], after.data(cube_key)['from']),
          after2.parent(cube_key))

    # a group deleted: what was in it stays, in the group around it
    outliner.refresh(bpy.context, force=True)
    victim = next(b for b in rig.data.bones if b.parent is not None and outliner.cubes_object_of(rig, root, b.name) is not None)
    vu, pu = victim.get(importer.UUID), victim.parent.get(importer.UUID)
    inside = [u for u in after2.nodes if after2.parent(u) == vu]
    bpy.ops.strut.delete_group(bone=victim.name)
    after3 = sent(root)
    check('Delete Group, Keep Contents', vu not in after3.nodes and inside and all(after3.parent(u) == pu for u in inside)
          and all(after3.data(u).get('from') == after2.data(u).get('from') for u in inside if after2.kind(u) == 'cube'), len(inside))

    # a cube deleted
    outliner.refresh(bpy.context, force=True)
    gone = next(k for k, n in outliner.state['nodes'].items() if n['kind'] == 'cube')
    bpy.ops.strut.delete_item(key=gone)
    check('a cube deleted', gone not in sent(root).nodes)

    # dragging rows onto rows
    def fresh():
        outliner.picked.clear()
        outliner.deselect_all(bpy.context)
        bpy.context.view_layer.objects.active = root
        outliner.refresh(bpy.context, force=True)

    fresh()
    nodes = outliner.state['nodes']
    cube_groups = [k for k, n in nodes.items() if n['kind'] == 'group' and any(nodes[c]['kind'] == 'cube' for c in outliner.state['children'].get(k, []))]
    ga, gb = cube_groups[0], cube_groups[1]
    ca = next(c for c in outliner.state['children'][ga] if nodes[c]['kind'] == 'cube')
    cb = next(c for c in outliner.state['children'][gb] if nodes[c]['kind'] == 'cube')
    before = sent(root)
    outliner.drop(bpy.context, ca, cb)
    after = sent(root)
    kids = after.children.get(gb, [])
    check('a cube dropped on a cube of another group: in that group, just after it', after.parent(ca) == gb and cb in kids
          and kids.index(ca) == kids.index(cb) + 1 and close(after.data(ca)['from'], before.data(ca)['from']), kids[:6])
    rows_now = [r.key for r in rows()]
    check('and the outliner shows it there', rows_now.index(ca) == rows_now.index(cb) + 1)

    fresh()
    kids = outliner.state['children'][gb]
    first, last = kids[0], kids[-1]
    outliner.drop(bpy.context, last, first, before=True)
    after = sent(root)
    check('Ctrl: dropped before a part, first in its group', after.children.get(gb, [])[0] == last, after.children.get(gb, [])[:3])

    fresh()
    leaf_groups = [k for k, n in outliner.state['nodes'].items() if n['kind'] == 'group' and k not in (ga, gb)
                   and gb not in outliner.descendants(k) and k not in outliner.descendants(gb)]
    moved_group = leaf_groups[0]
    outliner.drop(bpy.context, moved_group, gb)
    after = sent(root)
    check('a group dropped on a group goes in it, last', after.parent(moved_group) == gb and after.children[gb][-1] == moved_group)

    fresh()
    try:
        outliner.drop(bpy.context, gb, moved_group)
        refused = False
    except ValueError:
        refused = True

    check('a group cannot go into what is in it', refused and sent(root).parent(moved_group) == gb)

    fresh()
    bpy.ops.strut.add_mesh(name='dragged', size=2, parent='', in_parent=True)
    bpy.ops.object.mode_set(mode='OBJECT')
    fresh()
    mesh_key = 'obj:dragged'
    outliner.drop(bpy.context, mesh_key, ca, before=True)
    after = sent(root)
    u = bpy.data.objects['dragged'].get(importer.UUID)
    kids = after.children.get(gb, [])
    check('a new mesh dragged keeps the uuid it was given, and its place', u in after.nodes and after.parent(u) == gb and kids.index(u) + 1 == kids.index(ca),
          kids[:6])

    print('FAILURES', len(failures), flush=True)
    sys.exit(1 if failures else 0)


try:
    main()
except SystemExit:
    raise
except Exception:
    traceback.print_exc()
    sys.exit(1)
