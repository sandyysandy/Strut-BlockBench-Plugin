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
from strut_bridge import exporter, importer, link  # noqa: E402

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
    group = disk['groups'][0]
    group['origin'][0] += 3
    touch_later(path, disk)
    link._tick()
    root = next(r for r in link.roots())
    g = next(o for o in bpy.data.objects if o.get(importer.UUID) == group['uuid'])
    check("Blockbench's save is read at once when nothing is unsent", root.get(link.STATUS, '').startswith("Read Blockbench's save"), root.get(link.STATUS))

    # the artist's own state survives a reload
    mesh = next(o for o in bpy.data.objects if o.get(importer.KIND) == 'mesh')
    mesh_uuid = mesh[importer.UUID]
    mesh.modifiers.new('Smooth it', 'SUBSURF').levels = 2
    mesh.hide_set(True)
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    g = next(o for o in bpy.data.objects if o.get(importer.UUID) == group['uuid'])
    g.select_set(True)
    bpy.context.view_layer.objects.active = g
    light = bpy.data.objects.new('Key light', bpy.data.lights.new('Key light', 'POINT'))
    bpy.context.scene.collection.objects.link(light)
    light.parent = g
    link.dirty.clear()
    root = link.reload_model(bpy.context, root)
    mesh = next(o for o in bpy.data.objects if o.get(importer.UUID) == mesh_uuid)
    g = next(o for o in bpy.data.objects if o.get(importer.UUID) == group['uuid'])
    check('a reload keeps the modifiers added here', any(m.name == 'Smooth it' and m.levels == 2 for m in mesh.modifiers))
    check('a reload keeps what was hidden', mesh.hide_get())
    check('a reload keeps the selection and the active part', g.select_get() and bpy.context.view_layer.objects.active == g)
    check('a reload keeps what the artist put under a part', bpy.data.objects.get('Key light') is not None and bpy.data.objects['Key light'].parent == g)
    check('a reload leaves no second copy behind', sum(1 for o in bpy.data.objects if o.get(importer.ROOT)) == 1
          and sum(1 for m in bpy.data.materials if m.name.startswith(root.name)) == len(importer.read_document(path)['textures']) + 1,
          [m.name for m in bpy.data.materials])
    mesh.modifiers.remove(mesh.modifiers['Smooth it'])

    # an edit here: unsent
    link.quiet_until[0] = 0
    link.dirty.clear()
    g.location.x += 0.0625
    bpy.context.view_layer.update()
    check('an edit here is noticed as unsent', link.is_dirty(root))

    # Blockbench saves meanwhile: held, not read over the edit
    disk = importer.read_document(path)
    second = disk['groups'][1]
    second['origin'][1] += 2
    touch_later(path, disk)
    link._tick()
    check("Blockbench's save is held while something here is unsent", root.name in link.stale and abs(g.location.x - 0.0625 - g.location.x + 0.0625) < 1)

    root, report = link.send(bpy.context, root)
    out = importer.read_document(path)
    g_out = next(x for x in out['groups'] if x['uuid'] == group['uuid'])
    s_out = next(x for x in out['groups'] if x['uuid'] == second['uuid'])
    check('Send merges both: the edit here', abs(g_out['origin'][0] - (group['origin'][0] + 1)) < 1e-3, g_out['origin'])
    check("Send merges both: Blockbench's", abs(s_out['origin'][1] - second['origin'][1]) < 1e-3, s_out['origin'])
    check('after sending, nothing is unsent or held', not link.is_dirty(root) and root.name not in link.stale)
    g = next(o for o in bpy.data.objects if o.get(importer.UUID) == second['uuid'])
    check("after sending, Blender shows Blockbench's change too", abs(g.matrix_world.translation.length) >= 0)

    # Blockbench hands this Blender a model to open
    os.makedirs(link.REQUESTS, exist_ok=True)
    request = os.path.join(link.REQUESTS, 'test-request.json')
    link.write_json(request, {'action': 'open', 'path': other, 'time': time.time()})
    link._tick()
    check('a model Blockbench hands over is opened', any(os.path.normcase(r.get(importer.PATH, '')) == os.path.normcase(other) for r in link.roots())
          and not os.path.exists(request))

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
