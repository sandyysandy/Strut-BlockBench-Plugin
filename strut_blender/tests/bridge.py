"""
Run in Blender:  blender --background --factory-startup --python tests/bridge.py

The add-on registered as it is installed, and the bridge driven as it runs: a model opened, its status file written, Blockbench's save read at once
when nothing is unsent, held (and merged on Send) when something is, a model handed over by Blockbench opened, and a reload keeping the artist's
modifiers, hidden parts and selection
"""

import json
import os
import shutil
import sys
import tempfile
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness  # noqa: E402
import bpy  # noqa: E402
import strut_bridge  # noqa: E402
from mathutils import Matrix  # noqa: E402
from strut_bridge import bb, exporter, importer, link  # noqa: E402

failures = []


def check(what, ok, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what + (f"  ({detail})" if detail and not ok else ''), flush=True)

    if not ok:
        failures.append(what)


def touch_later(path, doc):
    """Writes the file as Blockbench would, a moment later (so its time is newer)"""
    time.sleep(0.05)
    exporter.write_document(path, doc)
    os.utime(path, (time.time() + 2, time.time() + 2))


def main():
    strut_bridge.register()
    source = harness.rich_model()
    work = tempfile.mkdtemp(prefix='strut_bridge_')
    path = os.path.join(work, 'model.bbmodel')
    other = os.path.join(work, 'other.bbmodel')
    shutil.copy(source, path)
    shutil.copy(next(p for p in harness.models() if p != source), other)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    root, new = link.open_model(bpy.context, path)
    check('a model opens', new and root is not None)
    again, new2 = link.open_model(bpy.context, path)
    check('opening it again brings the same one forward', again == root and not new2)

    link.beat(force=True)
    session = link.session_file(path)
    check('its status file says it is open here', os.path.isfile(session) and json.load(open(session))['pid'] == os.getpid())
    check('this Blender says it is running', os.path.isfile(os.path.join(link.INSTANCES, f"{os.getpid()}.json")))

    # Blockbench saves while nothing is unsent: read at once
    link.quiet_until[0] = 0
    disk = importer.read_document(path)
    top = [e['uuid'] for e in disk['outliner'] if isinstance(e, dict) and any(g['uuid'] == e['uuid'] for g in disk['groups'])]
    group = next(g for g in disk['groups'] if g['uuid'] == top[0])
    group['origin'][0] += 3
    touch_later(path, disk)
    link._tick()
    root = next(r for r in link.roots())
    check("Blockbench's save is read at once when nothing is unsent", root.get(link.STATUS, '').startswith("Read Blockbench's save"), root.get(link.STATUS))

    def rig():
        return next(o for o in bpy.data.objects if o.get(importer.KIND) == 'rig')

    def bone_of(uuid):
        return next(b for b in rig().data.bones if b.get(importer.UUID) == uuid)

    check('the groups are the bones of one armature', bone_of(group['uuid']) is not None
          and not any(o.get(importer.KIND) == 'group' for o in bpy.data.objects))

    # the artist's own state survives a reload
    meshes = [o for o in bpy.data.objects if o.get(importer.KIND) == 'mesh']
    mesh = meshes[0]
    mesh_uuid = mesh[importer.UUID]
    mesh.modifiers.new('Smooth it', 'SUBSURF').levels = 2
    mesh.hide_set(True)
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    active = meshes[1]
    active_uuid = active[importer.UUID]
    active.select_set(True)
    bpy.context.view_layer.objects.active = active
    light = bpy.data.objects.new('Key light', bpy.data.lights.new('Key light', 'POINT'))
    bpy.context.scene.collection.objects.link(light)
    light.parent = rig()
    light.parent_type = 'BONE'
    light.parent_bone = bone_of(group['uuid']).name
    hidden_group = disk['groups'][-1]['uuid']
    bone_of(hidden_group)[importer.HIDDEN] = True
    link.dirty.clear()
    root = link.reload_model(bpy.context, root)
    mesh = next(o for o in bpy.data.objects if o.get(importer.UUID) == mesh_uuid)
    active = next(o for o in bpy.data.objects if o.get(importer.UUID) == active_uuid)
    check('a reload keeps the modifiers added here', any(m.name == 'Smooth it' and m.levels == 2 for m in mesh.modifiers))
    check('a reload keeps what was hidden, parts and groups', mesh.hide_get() and bone_of(hidden_group).get(importer.HIDDEN))
    check('a reload keeps the selection and the active part', active.select_get() and bpy.context.view_layer.objects.active == active)
    lamp = bpy.data.objects.get('Key light')
    check('a reload keeps what the artist put on a group', lamp is not None and lamp.parent == rig() and lamp.parent_type == 'BONE'
          and lamp.parent_bone == bone_of(group['uuid']).name)
    check('a reload leaves no second copy behind', sum(1 for o in bpy.data.objects if o.get(importer.ROOT)) == 1
          and sum(1 for o in bpy.data.objects if o.get(importer.KIND) == 'rig') == 1
          and sum(1 for m in bpy.data.materials if m.name.startswith(root.name)) == len(importer.read_document(path)['textures']) + 1,
          [m.name for m in bpy.data.materials])
    mesh.modifiers.remove(mesh.modifiers['Smooth it'])
    bpy.data.objects.remove(lamp)

    # an edit here: a group moved a pixel along x by posing its bone, as moving it in Blockbench
    link.quiet_until[0] = 0
    link.dirty.clear()
    pose = rig().pose.bones[bone_of(group['uuid']).name]
    pose.matrix = Matrix.Translation((bb.UNIT, 0, 0)) @ pose.matrix
    bpy.context.view_layer.update()
    check('an edit here is noticed as unsent', link.is_dirty(root))

    # Blockbench saves meanwhile: held, not read over the edit
    disk = importer.read_document(path)
    second = next(g for g in disk['groups'] if g['uuid'] != group['uuid'])
    second['name'] = second['name'] + '_renamed'
    touch_later(path, disk)
    link._tick()
    check("Blockbench's save is held while something here is unsent", root.name in link.stale)

    root, report = link.send(bpy.context, root)
    out = importer.read_document(path)
    g_out = next(x for x in out['groups'] if x['uuid'] == group['uuid'])
    s_out = next(x for x in out['groups'] if x['uuid'] == second['uuid'])
    check('Send merges both: the edit here', abs(g_out['origin'][0] - (group['origin'][0] + 1)) < 1e-3, g_out['origin'])
    check("Send merges both: Blockbench's", s_out['name'] == second['name'], s_out['name'])
    check('after sending, nothing is unsent or held', not link.is_dirty(root) and root.name not in link.stale)

    # each model has a Blender of its own: with a model open, this Blender leaves a request for another Blender, or one naming no Blender
    os.makedirs(link.REQUESTS, exist_ok=True)
    request = os.path.join(link.REQUESTS, 'test-request.json')
    opened = lambda: any(os.path.normcase(r.get(importer.PATH, '')) == os.path.normcase(other) for r in link.roots())
    link.write_json(request, {'action': 'open', 'path': other, 'time': time.time(), 'pid': os.getpid() + 1})
    link._tick()
    check("a model handed to another Blender is left to it", not opened() and os.path.exists(request))
    link.write_json(request, {'action': 'open', 'path': other, 'time': time.time()})
    link._tick()
    check('a model handed to no Blender in particular is left while one is open here', not opened() and os.path.exists(request))

    # Blockbench hands this Blender a model to open
    link.write_json(request, {'action': 'open', 'path': other, 'time': time.time(), 'pid': os.getpid()})
    link._tick()
    check('a model Blockbench hands this Blender is opened', opened() and not os.path.exists(request))

    strut_bridge.unregister()
    check('closing removes this Blender\'s status files', not os.path.isfile(session) and not os.path.isfile(os.path.join(link.INSTANCES, f"{os.getpid()}.json")))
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
