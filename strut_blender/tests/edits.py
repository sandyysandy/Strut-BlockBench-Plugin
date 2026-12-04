"""
Run in Blender:  blender --background --factory-startup --python tests/edits.py

Reads a sample model (a copy), makes the kinds of edits an artist makes in Blender, changes the file as Blockbench would meanwhile, sends, and
checks what was written: each edit lands as Blockbench would have it, everything else is the file as it was, Blockbench's own change is kept, and
the file written reads back and sends back unchanged
"""

import json
import math
import os
import shutil
import sys
import tempfile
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


def near(a, b, tol=2e-3):
    return bb.close(a, b, tol)


def by_name(doc, name, kind=None, n=0):
    found = [e for e in doc['elements'] if e.get('name') == name and (kind is None or (e.get('type') or 'cube') == kind)]

    return found[n] if len(found) > n else None


def element(doc, uuid):
    return next((e for e in doc['elements'] if e['uuid'] == uuid), None)


def cube_vertices(obj, index):
    values = [0] * len(obj.data.vertices)
    obj.data.attributes[importer.ATTR_CUBE].data.foreach_get('value', values)

    return [i for i, v in enumerate(values) if v == index + 1]


def main():
    source = harness.rich_model()
    work = tempfile.mkdtemp(prefix='strut_edits_')
    path = os.path.join(work, 'model.bbmodel')
    shutil.copy(source, path)
    original = importer.read_document(path)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    root = importer.import_model(bpy.context, path)
    snapshot = importer.load_snapshot(root[importer.SNAPSHOT])
    cube_list = snapshot['cubes']
    objects = {o.get(importer.UUID): o for o in bpy.data.objects if o.get(importer.UUID)}
    cube_objects = [o for o in bpy.data.objects if o.get(importer.KIND) == 'cubes']

    def cube_object(uuid):
        index = cube_list.index(uuid)

        for o in cube_objects:
            if cube_vertices(o, index):
                return o, index

    tree = importer.Tree(original)
    cubes = [e for e in original['elements'] if (e.get('type') or 'cube') == 'cube']
    drawn = lambda c, side: (c.get('faces') or {}).get(side, {}).get('texture') is not None  # noqa: E731
    # the parts edited: picked by what they are, not by name, so any rich enough model will do
    moved_cube = next(c for c in cubes if all(drawn(c, s) for s in ('north', 'east', 'south')) and not c.get('box_uv'))
    turned_cube = next(c for c in cubes if c is not moved_cube and any(drawn(c, s) for s in bb.SIDES))
    broken_cube = next(c for c in cubes if c not in (moved_cube, turned_cube) and any(drawn(c, s) for s in bb.SIDES))
    untouched = next(c for c in reversed(cubes) if c not in (moved_cube, turned_cube, broken_cube))
    meshes = [e for e in original['elements'] if e.get('type') == 'mesh' and len(e.get('vertices') or {}) > 5]

    if not meshes or not any(e.get('type') == 'armature_bone' and e.get('vertex_weights') for e in original['elements']):
        print(f"SKIP {os.path.basename(source)}: it has no mesh or no weights to edit", flush=True)
        sys.exit(0)
    moved_mesh = meshes[0]
    copied_mesh = meshes[1] if len(meshes) > 1 else meshes[0]

    # A: a cube moved one pixel along x
    obj, index = cube_object(moved_cube['uuid'])

    for i in cube_vertices(obj, index):
        obj.data.vertices[i].co.x += bb.UNIT

    # E: its north side's UVs one pixel right
    corner = [0] * len(obj.data.vertices)
    obj.data.attributes[importer.ATTR_CORNER].data.foreach_get('value', corner)
    mine = set(cube_vertices(obj, index))
    north = set(bb.SIDE_CORNERS['north'])
    east = set(bb.SIDE_CORNERS['east'])
    uv = obj.data.uv_layers[importer.UV_LAYER]
    east_polygon = None

    for p in obj.data.polygons:
        if set(p.vertices) <= mine:
            ids = {corner[v] for v in p.vertices}

            if ids == north:
                uv_width, _ = importer.uv_size(original, original['textures'],
                                               importer.texture_index(moved_cube['faces']['north'].get('texture'), original['textures']))

                for li in p.loop_indices:
                    uv.uv[li].vector.x += 1 / uv_width
            elif ids == east:
                east_polygon = p.index

    # F: its east side deleted
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[east_polygon]], context='FACES_ONLY')
    bm.to_mesh(obj.data)
    bm.free()

    # B: another cube turned 10 degrees about its parent's x, round its pivot
    obj, index = cube_object(turned_cube['uuid'])
    parent = tree.parent(turned_cube['uuid'])
    parent_origin = Vector(tree.data(parent).get('origin') or (0, 0, 0)) if tree.kind(parent) == 'group' else Vector((0, 0, 0))
    pivot = (Vector(turned_cube['origin']) - parent_origin) * bb.UNIT
    turn = Matrix.Translation(pivot) @ Matrix.Rotation(math.radians(10), 4, 'X') @ Matrix.Translation(-pivot)

    for i in cube_vertices(obj, index):
        obj.data.vertices[i].co = turn @ obj.data.vertices[i].co

    # D: one corner of a third cube pulled out: no box any more
    obj, index = cube_object(broken_cube['uuid'])
    vs = cube_vertices(obj, index)
    obj.data.vertices[vs[0]].co += Vector((0.05, 0.03, 0.0))

    # C: a vertex of a mesh half a pixel up
    moved_obj = objects[moved_mesh['uuid']]
    vkeys = json.loads(moved_obj[importer.VKEYS])
    values = [0] * len(moved_obj.data.vertices)
    moved_obj.data.attributes[importer.ATTR_VKEY].data.foreach_get('value', values)
    moved_key = vkeys[values[5] - 1]
    moved_obj.data.vertices[5].co.y += 0.5 * bb.UNIT

    # H: a vertex of a weighted mesh given half a weight on its first bone
    weighted = next(o for o in bpy.data.objects if o.type == 'MESH' and o.vertex_groups and o.get(importer.KIND) == 'mesh')
    weighted_bone = weighted.vertex_groups[0].name
    weighted.vertex_groups[0].add([0], 0.5, 'REPLACE')
    wvalues = [0] * len(weighted.data.vertices)
    weighted.data.attributes[importer.ATTR_VKEY].data.foreach_get('value', wvalues)
    weighted_key = weighted[importer.UUID][:6] + ':' + json.loads(weighted[importer.VKEYS])[wvalues[0] - 1]
    weighted_uuid = weighted[importer.UUID]

    # G: a bone moved a pixel up in its armature
    armature = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
    bone_name = armature.data.bones[0].name
    bone_uuid = armature.data.bones[0][importer.UUID]

    with importer.edit_mode(bpy.context, armature):
        eb = armature.data.edit_bones[bone_name]
        eb.translate(Vector((0, bb.UNIT, 0)))

    # I: a pixel of the texture painted red
    image = next(i for i in bpy.data.images if i.get(importer.TEXTURE))
    pixels = list(image.pixels[:4])
    image.pixels[0:4] = [1.0, 0.0, 0.0, 1.0]
    image.update()

    # K: a mesh duplicated
    copied_obj = objects[copied_mesh['uuid']]
    copy = copied_obj.copy()
    copy.data = copied_obj.data.copy()
    for c in copied_obj.users_collection:
        c.objects.link(copy)

    # J: meanwhile, Blockbench moved another cube and added a group
    disk = importer.read_document(path)
    element(disk, untouched['uuid'])['from'][0] += 5
    disk['groups'].append({'name': 'added_in_blockbench', 'uuid': '00000000-1111-2222-3333-444444444444', 'origin': [1, 2, 3], 'rotation': [0, 0, 0],
                           'children': [], 'export': True, 'visibility': True})
    disk['outliner'].append({'uuid': '00000000-1111-2222-3333-444444444444', 'isOpen': False, 'children': []})
    exporter.write_document(path, disk)

    report, reload = exporter.send(bpy.context, root)
    print('report:', report.summary(), report.warnings, flush=True)
    out = importer.read_document(path)

    n = element(out, moved_cube['uuid'])
    check('A: a moved cube keeps its size and moves its pivot with it',
          n is not None and near(n['from'], [moved_cube['from'][0] + 1, *moved_cube['from'][1:]]) and near(n['to'], [moved_cube['to'][0] + 1, *moved_cube['to'][1:]])
          and near(n['origin'], [moved_cube['origin'][0] + 1, *moved_cube['origin'][1:]]), n and (n['from'], n['to'], n['origin']))
    check('E: a side\'s UVs moved a pixel', n is not None and near(n['faces']['north']['uv'], [moved_cube['faces']['north']['uv'][0] + 1,
                                                                                             moved_cube['faces']['north']['uv'][1],
                                                                                             moved_cube['faces']['north']['uv'][2] + 1,
                                                                                             moved_cube['faces']['north']['uv'][3]]),
          n and n['faces']['north'])
    check('E: the other sides\' UVs are as they were', n is not None and n['faces']['south'] == moved_cube['faces']['south'])
    check('F: a deleted side draws nothing', n is not None and n['faces']['east']['texture'] is None, n and n['faces']['east'])

    turned = element(out, turned_cube['uuid'])
    expected = Matrix.Rotation(math.radians(10), 3, 'X') @ bb.rotation_matrix(turned_cube.get('rotation') or [0, 0, 0])
    turn_matrix = bb.rotation_matrix(turned['rotation']) if turned is not None else None
    check('B: a turned cube turns, keeping its box and pivot',
          turned is not None and all(abs(turn_matrix[i][j] - expected[i][j]) < 1e-4 for i in range(3) for j in range(3))
          and near(turned['from'], turned_cube['from'])
          and near(turned['to'], turned_cube['to']) and near(turned['origin'], turned_cube['origin']), turned and (turned['rotation'], turned['from'], turned['to'], turned['origin']))

    check('D: a cube that is no box any more is a mesh in its place', element(out, broken_cube['uuid']) is None
          and any(e.get('type') == 'mesh' and e['name'] == broken_cube['name'] for e in out['elements']))

    b = element(out, moved_mesh['uuid'])
    changed = [k for k in moved_mesh['vertices'] if b['vertices'].get(k) != moved_mesh['vertices'][k]]
    check('C: only the moved vertex of a mesh changes', changed == [moved_key] and near(b['vertices'][moved_key][1], moved_mesh['vertices'][moved_key][1] + 0.5),
          changed[:5])
    check('C: the mesh\'s faces are as they were', b['faces'] == moved_mesh['faces'])

    bone = next(e for e in out['elements'] if e.get('type') == 'armature_bone' and e['name'] == weighted_bone)
    base_bone = next(e for e in original['elements'] if e['uuid'] == bone['uuid'])
    check('H: a painted weight is written', near(bone['vertex_weights'].get(weighted_key), 0.5), bone['vertex_weights'].get(weighted_key))
    others = {k: v for k, v in bone['vertex_weights'].items() if k != weighted_key}
    before = {k: v for k, v in base_bone['vertex_weights'].items() if k != weighted_key}
    check('H: the other weights of the bone are as they were', near(others, before, 1e-3) and others.keys() == before.keys())

    bone = element(out, bone_uuid)
    base_bone = element(original, bone_uuid)
    check('G: a moved bone moves', near(bone['origin'][1], base_bone['origin'][1] + 1, 1e-3), (bone['origin'], base_bone['origin']))

    tex = out['textures'][0]
    check('I: a painted texture is written', tex['source'] != original['textures'][0]['source'] and tex['source'].startswith('data:image/png;base64,'))

    copies = [e for e in out['elements'] if e.get('type') == 'mesh' and e['name'] == copied_mesh['name']]
    check('K: a duplicated mesh is a new mesh', len(copies) == 2 and len({c['uuid'] for c in copies}) == 2 and copies[1]['vertices'].keys() == copies[0]['vertices'].keys())

    u = element(out, untouched['uuid'])
    check('J: Blockbench\'s own change since is kept', u is not None and near(u['from'][0], untouched['from'][0] + 5))
    check('J: what Blockbench added since is kept', any(g['uuid'] == '00000000-1111-2222-3333-444444444444' for g in out['groups'])
          and any(isinstance(e, dict) and e['uuid'] == '00000000-1111-2222-3333-444444444444' for e in out['outliner']))

    rest = [k for k in original if k not in ('elements', 'groups', 'outliner', 'textures')]
    check('everything else in the file is as it was', all(out.get(k) == original.get(k) for k in rest),
          [k for k in rest if out.get(k) != original.get(k)])
    check('Blender is told to read the file again (new parts, Blockbench\'s changes)', reload)
    check('a .bak of the file before is kept', os.path.isfile(path + '.bak'))

    # what was written reads back and sends back as it is
    bpy.ops.wm.read_factory_settings(use_empty=True)
    root = importer.import_model(bpy.context, path)
    _, doc = exporter.send(bpy.context, root, dry_run=True)
    check('the file written reads in and sends back unchanged', doc == out)

    shutil.rmtree(work, ignore_errors=True)
    print('FAILURES', len(failures), flush=True)
    sys.exit(1 if failures else 0)


try:
    main()
except SystemExit:
    raise
except Exception:
    traceback.print_exc()
    sys.exit(1)
