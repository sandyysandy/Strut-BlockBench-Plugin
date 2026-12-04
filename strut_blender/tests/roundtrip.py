"""
Run in Blender:  blender --background --factory-startup --python tests/roundtrip.py [-- name-filter]

For every sample model: read it in and send it back untouched; what would be written must be the file exactly
"""

import json
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness  # noqa: E402
import bpy  # noqa: E402
from strut_bridge import exporter, importer  # noqa: E402


def differences(a, b, path='', out=None, limit=12):
    out = [] if out is None else out

    if len(out) >= limit:
        return out

    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            if k not in a:
                out.append(f"{path}/{k}: added {json.dumps(b[k])[:120]}")
            elif k not in b:
                out.append(f"{path}/{k}: removed")
            else:
                differences(a[k], b[k], f"{path}/{k}", out, limit)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            differences(x, y, f"{path}[{i}]", out, limit)
    elif a != b or type(a) is not type(b):
        out.append(f"{path}: {json.dumps(a)[:120]} -> {json.dumps(b)[:120]}")

    return out


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    failures = 0

    for path in harness.models():
        if argv and not any(a in os.path.basename(path) for a in argv):
            continue

        bpy.ops.wm.read_factory_settings(use_empty=True)
        name = os.path.basename(path)

        try:
            t = time.time()
            root = importer.import_model(bpy.context, path)
            t_import = time.time() - t
            t = time.time()
            report, doc = exporter.send(bpy.context, root, dry_run=True)
            t_send = time.time() - t
            original = importer.read_document(path)
            diff = differences(original, doc)

            if diff:
                failures += 1
                print(f"FAIL {name}: {len(diff)}+ differences ({report.summary()})", flush=True)

                for line in diff:
                    print('    ' + line, flush=True)
            else:
                print(f"ok   {name}: import {t_import:.1f}s, send {t_send:.1f}s ({report.summary()})", flush=True)

            for w in report.warnings[:5]:
                print('    warning: ' + w, flush=True)
        except Exception:
            failures += 1
            print(f"FAIL {name}: error", flush=True)
            traceback.print_exc()

    print('FAILURES', failures, flush=True)
    sys.exit(1 if failures else 0)


main()
