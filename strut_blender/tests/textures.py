"""
Run in Blender:  blender --background --factory-startup --python tests/textures.py

The textures stay the model's own: read again, the model keeps the very images it had (the UV editor showing one keeps showing what the model
uses), with the file's pixels and nothing taken for paint; paint on an old copy of a texture is carried over to the model's image and sent
"""

import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness  # noqa: E402
import bpy  # noqa: E402
import strut_bridge  # noqa: E402
from strut_bridge import exporter, importer, link, workspace  # noqa: E402

failures = []


def check(what, ok, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what + (f"  ({detail})" if detail and not ok else ''), flush=True)

    if not ok:
        failures.append(what)


def sources(doc):
    return [t.get('source') for t in doc.get('textures') or []]


def main():
    strut_bridge.register()
    path = harness.rich_model()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    root = importer.import_model(bpy.context, path)
    image = workspace.model_images(root)[0]
    pointer, name = image.as_pointer(), image.name
    # what the UV editor does: it keeps a user on the image it shows
    image.use_fake_user = True
    disk = importer.read_document(path)

    root = link.reload_model(bpy.context, root) or link.roots()[0]
    live = workspace.model_images(root)
    check('read again, the model keeps its image', any(i.as_pointer() == pointer for i in live) and image.name == name, [i.name for i in live])
    check('no second copy of it', not any(i.name.startswith(name + '.') for i in bpy.data.images), [i.name for i in bpy.data.images])
    _, doc = exporter.send(bpy.context, root, dry_run=True)
    check('and nothing is taken for paint', sources(doc) == sources(disk))

    # an old copy of the texture, painted (as the UV editor showed it before this was fixed)
    stale = image.copy()
    stale[importer.TEXTURE] = image[importer.TEXTURE]
    pixels = list(stale.pixels)
    pixels[0:4] = [1.0, 0.0, 0.0, 1.0]
    stale.pixels.foreach_set(pixels)
    check('the copy is painted', stale.is_dirty)
    check('its paint is carried over', workspace.carry_paint(stale, image) and abs(image.pixels[0] - 1.0) < 1e-6 and image.is_dirty)
    _, doc = exporter.send(bpy.context, root, dry_run=True)
    check('and sent', sources(doc) != sources(disk))

    print('FAILURES', len(failures), flush=True)
    sys.exit(1 if failures else 0)


try:
    main()
except SystemExit:
    raise
except Exception:
    traceback.print_exc()
    sys.exit(1)
