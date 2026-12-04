"""
What the tests share: the add-on's package on the path (the tests run straight from the source tree, in Blender's own Python), and the sample
models they run on: every .bbmodel under the folder named by the STRUT_TEST_MODELS environment variable
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

MODELS = os.environ.get('STRUT_TEST_MODELS', '')


def models():
    if not MODELS or not os.path.isdir(MODELS):
        print('No sample models: set STRUT_TEST_MODELS to a folder of .bbmodel files', flush=True)
        sys.exit(0)

    out = []

    for folder, _, files in os.walk(MODELS):
        out += [os.path.join(folder, f) for f in sorted(files) if f.endswith('.bbmodel')]

    return sorted(out)


def rich_model():
    """
    The first sample model with everything the edit tests touch: cubes, meshes, an armature that weighs a mesh, a texture, groups (or the one
    named by STRUT_TEST_MODEL)
    """
    if os.environ.get('STRUT_TEST_MODEL'):
        return os.environ['STRUT_TEST_MODEL']

    for path in models():
        with open(path, encoding='utf-8-sig') as f:
            doc = json.load(f)

        elements = doc.get('elements') or []
        cubes = [e for e in elements if (e.get('type') or 'cube') == 'cube']
        meshes = [e for e in elements if e.get('type') == 'mesh']
        bones = [e for e in elements if e.get('type') == 'armature_bone' and e.get('vertex_weights')]

        if len(cubes) >= 4 and len(meshes) >= 2 and bones and doc.get('textures') and len(doc.get('groups') or []) >= 2:
            return path

    print('No sample model has cubes, meshes, a weighted armature, a texture and groups', flush=True)
    sys.exit(0)
