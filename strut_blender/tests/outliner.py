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

    # clicking a group selects what is in it
    group = max((r for r in rows() if r.kind == 'group'), key=lambda r: len(link.group_contents(rig, [r.bone])[0]))
    bpy.ops.strut.outliner_click(index=index_of(group.key))
    contents = {o for o in link.group_contents(rig, [group.bone])[0] if o.visible_get()}
    check('a group selects its contents', set(bpy.context.selected_objects) == contents and contents, len(contents))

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

    print('FAILURES', len(failures), flush=True)
    sys.exit(1 if failures else 0)


try:
    main()
except SystemExit:
    raise
except Exception:
    traceback.print_exc()
    sys.exit(1)
