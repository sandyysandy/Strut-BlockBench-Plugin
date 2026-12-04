"""
Run in Blender:  blender --background --factory-startup --python tests/meshes.py

A mesh turns as Blockbench turns a mesh: three.js's default order, R = Rx * Ry * Rz (Blockbench turns groups and cubes the other way about,
Rz * Ry * Rx). A mesh is read in where Blockbench draws it; one sent untouched keeps its numbers; one turned in Blender about more than one
axis is sent with the turn in its vertices, and is read back where Blender had it; and a mesh placed by an older add-on (which turned it as a
cube) is still sent as it was read
"""

import json
import math
import os
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness  # noqa: E402,F401
import bpy  # noqa: E402
from mathutils import Euler, Matrix, Vector  # noqa: E402
import strut_bridge  # noqa: E402
from strut_bridge import bb, exporter, importer, link  # noqa: E402

failures = []

MESH = 'aaaaaaaa-0000-4000-8000-000000000001'
GROUP = 'aaaaaaaa-0000-4000-8000-000000000002'
TURN = [39.7885, -178.9123, -2.6212]
VERTS = {'a': [1.4, 0.3, -0.6], 'b': [0.0, 2.0, 0.5], 'c': [-1.0, 0.5, 1.0]}


def check(what, ok, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what + (f"  ({detail})" if detail and not ok else ''), flush=True)

    if not ok:
        failures.append(what)


def model():
    return {
        'meta': {'format_version': '5.0', 'model_format': 'free', 'box_uv': False}, 'name': 'turns', 'resolution': {'width': 16, 'height': 16},
        'elements': [{'name': 'piece', 'color': 0, 'origin': [1, 15, 0.5], 'rotation': list(TURN), 'export': True, 'visibility': True,
                      'locked': False, 'render_order': 'default', 'allow_mirror_modeling': True, 'vertices': VERTS,
                      'faces': {'f': {'uv': {'a': [0, 0], 'b': [1, 0], 'c': [1, 1]}, 'vertices': ['a', 'b', 'c']}}, 'type': 'mesh',
                      'uuid': MESH}],
        'groups': [{'name': 'part', 'origin': [0, 12, 0], 'rotation': [10, 20, 0], 'color': 0, 'uuid': GROUP, 'export': True,
                    'visibility': True}],
        'outliner': [{'uuid': GROUP, 'isOpen': True, 'children': [MESH]}],
        'textures': [],
    }


def blockbench_world(doc, key):
    """Where Blockbench draws a vertex of the mesh, in Blender's world: the group (Rz Ry Rx about its pivot), then the mesh (Rx Ry Rz)"""
    g = doc['groups'][0]
    m = doc['elements'][0]
    rad = [math.radians(a) for a in m['rotation']]
    mesh_r = Matrix.Rotation(rad[0], 3, 'X') @ Matrix.Rotation(rad[1], 3, 'Y') @ Matrix.Rotation(rad[2], 3, 'Z')
    gr = [math.radians(a) for a in g['rotation']]
    group_r = Matrix.Rotation(gr[2], 3, 'Z') @ Matrix.Rotation(gr[1], 3, 'Y') @ Matrix.Rotation(gr[0], 3, 'X')
    in_group = (Vector(m['origin']) - Vector(g['origin'])) + mesh_r @ Vector(m['vertices'][key])
    p = Vector(g['origin']) + group_r @ in_group

    return bb.ROOT_MATRIX @ (p * bb.UNIT)


def piece(root):
    return next(o for o in link.model_objects(root) if o.get(importer.UUID) == MESH)


def world_of(obj, key):
    keys = json.loads(obj[importer.VKEYS])
    attr = obj.data.attributes[importer.ATTR_VKEY]

    for i, v in enumerate(obj.data.vertices):
        if keys[attr.data[i].value - 1] == key:
            return obj.matrix_world @ v.co


def read(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)

    return importer.import_model(bpy.context, path)


def main():
    strut_bridge.register()
    path = os.path.join(tempfile.mkdtemp(), 'turns.bbmodel')
    doc = model()

    with open(path, 'w', encoding='utf-8') as f:
        json.dump(doc, f)

    root = read(path)
    obj = piece(root)
    far = max((world_of(obj, k) - blockbench_world(doc, k)).length for k in VERTS)
    check('a mesh is read in where Blockbench draws it', far < 1e-5, far)

    _, sent = exporter.send(bpy.context, root, dry_run=True)
    check('sent untouched, it keeps its numbers', sent['elements'][0]['rotation'] == TURN and sent['elements'][0]['vertices'] == VERTS,
          sent['elements'][0])

    # turned in Blender about two axes
    obj.matrix_world = obj.matrix_world @ Euler((0.4, 0.0, 0.7)).to_matrix().to_4x4()
    bpy.context.view_layer.update()
    placed = {k: world_of(obj, k) for k in VERTS}
    _, sent = exporter.send(bpy.context, root, dry_run=True)
    check('turned about two axes, the turn goes into its vertices', sent['elements'][0]['rotation'] == [0, 0, 0], sent['elements'][0]['rotation'])

    with open(path, 'w', encoding='utf-8') as f:
        json.dump(sent, f)

    obj = piece(read(path))
    far = max((world_of(obj, k) - placed[k]).length for k in VERTS)
    check('and is read back where Blender had it', far < 1e-5, far)
    far = max((world_of(obj, k) - blockbench_world(sent, k)).length for k in VERTS)
    check('which is where Blockbench draws it', far < 1e-5, far)

    # placed by an older add-on: turned as a cube, and not marked
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(doc, f)

    root = read(path)
    obj = piece(root)
    del obj[importer.MESH_ORDER]
    frame = obj.matrix_world.copy()
    t, r, _ = bb.split_matrix(frame)
    old = bb.rotation_matrix(TURN)
    new = bb.rotation_matrix(TURN, 'mesh')
    obj.matrix_world = Matrix.Translation(t) @ (r @ new.inverted() @ old).to_4x4()
    bpy.context.view_layer.update()
    _, sent = exporter.send(bpy.context, root, dry_run=True)
    check('a mesh an older add-on placed is sent as it was read', sent['elements'][0]['rotation'] == TURN and sent['elements'][0]['vertices'] == VERTS,
          sent['elements'][0])

    print('FAILURES', len(failures), flush=True)
    sys.exit(1 if failures else 0)


try:
    main()
except SystemExit:
    raise
except Exception:
    traceback.print_exc()
    sys.exit(1)
