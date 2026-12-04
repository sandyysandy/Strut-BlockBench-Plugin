"""
Run in Blender:  blender --background --factory-startup --python tests/groups.py

The groups are the bones of one armature. Moving a group, by posing its bone or by moving the bone in Edit Mode, carries everything in it as
moving a group does in Blockbench: its cubes, its meshes and its subgroups move with it; nothing outside it moves
"""

import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness  # noqa: E402
import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402
from strut_bridge import bb, exporter, importer  # noqa: E402

failures = []


def check(what, ok, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what + (f"  ({detail})" if detail and not ok else ''), flush=True)

    if not ok:
        failures.append(what)


def shifted(a, b, dx, tol=2e-3):
    return a is not None and b is not None and abs(a[0] - b[0] - dx) < tol and abs(a[1] - b[1]) < tol and abs(a[2] - b[2]) < tol


def main():
    path = harness.rich_model()
    doc = importer.read_document(path)
    tree = importer.Tree(doc)
    tops = [u for u in tree.children.get(None, []) if tree.kind(u) == 'group']

    def inside(uuid, group):
        while uuid is not None:
            if uuid == group:
                return True

            uuid = tree.parent(uuid)

        return False

    # a top group with cubes in it, and something outside it
    group = max(tops, key=lambda g: sum(1 for u in tree.nodes if tree.kind(u) == 'cube' and inside(u, g)))
    contents = [u for u in tree.nodes if u != group and inside(u, group)]
    outside = [u for u in tree.nodes if not inside(u, group) and tree.kind(u) in ('cube', 'group', 'mesh')]

    for how in ('pose', 'edit'):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        root = importer.import_model(bpy.context, path)
        rig = next(o for o in bpy.data.objects if o.get(importer.KIND) == 'rig')
        name = next(b.name for b in rig.data.bones if b.get(importer.UUID) == group)
        move = Matrix.Translation((bb.UNIT, 0, 0))

        if how == 'pose':
            rig.pose.bones[name].matrix = move @ rig.pose.bones[name].matrix
        else:
            # Edit Mode moves one bone: the artist selects the group's bone and its children (Shift+G > Children) and moves them together
            with importer.edit_mode(bpy.context, rig):
                bones = [b for b in rig.data.edit_bones if b.name == name or rig.data.edit_bones[name] in b.parent_recursive]

                for b in bones:
                    b.matrix = move @ b.matrix

        bpy.context.view_layer.update()
        _, out = exporter.send(bpy.context, root, dry_run=True)
        after = importer.Tree(out)
        g0, g1 = tree.data(group), after.data(group)
        check(f'{how}: the group moves', shifted(g1['origin'], g0['origin'], 1), (g0['origin'], g1['origin']))

        cubes = [u for u in contents if tree.kind(u) == 'cube']
        check(f'{how}: its cubes move with it', all(shifted(after.data(u)['from'], tree.data(u)['from'], 1)
                                                    and shifted(after.data(u)['to'], tree.data(u)['to'], 1) for u in cubes), len(cubes))

        subgroups = [u for u in contents if tree.kind(u) == 'group']
        check(f'{how}: its subgroups move with it', all(shifted(after.data(u)['origin'], tree.data(u)['origin'], 1) for u in subgroups),
              [(tree.data(u)['origin'], after.data(u)['origin']) for u in subgroups][:3])

        meshes = [u for u in contents if tree.kind(u) == 'mesh' and tree.kind(tree.parent(u)) == 'group']
        check(f'{how}: its meshes move with it', all(shifted(after.data(u)['origin'], tree.data(u)['origin'], 1) for u in meshes)
              and all(after.data(u)['vertices'] == tree.data(u)['vertices'] for u in meshes))

        check(f'{how}: nothing outside it moves', all(after.data(u) == tree.data(u) for u in outside))

    print('FAILURES', len(failures), flush=True)
    sys.exit(1 if failures else 0)


try:
    main()
except SystemExit:
    raise
except Exception:
    traceback.print_exc()
    sys.exit(1)
