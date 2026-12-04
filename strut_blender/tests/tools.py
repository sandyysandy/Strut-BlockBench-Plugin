"""
Run in Blender:  blender --background --factory-startup --python tests/tools.py

The panel's group tools: Move Groups puts the rig in Pose Mode, a group picked from the list is selected, Select Contents takes what is in the
picked groups (their subgroups' parts too) and nothing else, the eye hides a group with all in it, and none of it changes what is sent
"""

import os
import sys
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


def main():
    strut_bridge.register()
    path = harness.rich_model()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    root = importer.import_model(bpy.context, path)
    bpy.context.view_layer.update()
    _, before = exporter.send(bpy.context, root, dry_run=True)

    rig = link.rig_of(root)
    check('the model has its rig', rig is not None)

    # the icons the panel draws are Blender's
    icons = set(bpy.types.UILayout.bl_rna.functions['prop'].parameters['icon'].enum_items.keys())
    used = {'MESH_CUBE', 'MESH_DATA', 'BONE_DATA', 'GROUP_BONE', 'RESTRICT_SELECT_OFF', 'POSE_HLT', 'HIDE_OFF', 'HIDE_ON', 'VIS_SEL_11',
            'DISCLOSURE_TRI_RIGHT', 'DISCLOSURE_TRI_DOWN', 'BLANK1', 'INFO'}
    check('the panel\'s icons exist', used <= icons, used - icons)

    for part in ('cubes', 'meshes', 'rig'):
        check(f'the {part} collection has its eye', link.part_layer(bpy.context, root, part) is not None)

    bpy.context.view_layer.objects.active = root
    check('Move Groups', bpy.ops.strut.edit_groups() == {'FINISHED'} and bpy.context.mode == 'POSE' and bpy.context.active_object == rig)

        # a group with parts in it but not all of them, and another one outside it
    count = len(rig.children)
    group = max((b for b in rig.data.bones if len(link.group_contents(rig, [b.name])[0]) < count),
                key=lambda b: len(link.group_contents(rig, [b.name])[0]))
    other = next(b for b in rig.data.bones if b != group and b not in group.children_recursive and group not in b.parent_recursive
                 and b not in group.parent_recursive and link.group_contents(rig, [b.name])[0])

    check('a group picked from the list', bpy.ops.strut.pick_group(bone=group.name) == {'FINISHED'}
          and [p.name for p in rig.pose.bones if p.select] == [group.name] and rig.data.bones.active.name == group.name)
    bpy.ops.strut.pick_group(bone=other.name, extend=True)
    check('Shift adds one', {p.name for p in rig.pose.bones if p.select} == {group.name, other.name})
    bpy.ops.strut.pick_group(bone=group.name)

    expected, _ = link.group_contents(rig, [group.name])
    check('Select Contents', bpy.ops.strut.select_contents() == {'FINISHED'} and bpy.context.mode == 'OBJECT'
          and set(bpy.context.selected_objects) == {o for o in expected if o.visible_get()}, len(expected))
    check('the contents are the parts on its bones and its subgroups\' bones',
          all(o.parent_bone in {group.name} | {b.name for b in group.children_recursive} for o in expected if o.parent == rig))

    bpy.ops.strut.pick_group(bone=other.name, contents=True)
    check('Ctrl takes a group with its parts', set(bpy.context.selected_objects) == {o for o in link.group_contents(rig, [other.name])[0]
                                                                                     if o.visible_get()})

    bpy.ops.strut.show_group(bone=group.name)
    check('the eye hides a group, its subgroups and its parts', strut_bridge.group_hidden(rig, group.name)
          and all(strut_bridge.group_hidden(rig, b.name) for b in group.children_recursive) and not any(o.visible_get() for o in expected))
    bpy.ops.strut.show_group(bone=group.name)
    check('and shows them again', not strut_bridge.group_hidden(rig, group.name) and all(o.visible_get() for o in expected))

    bpy.ops.strut.fold_group(bone=group.name)
    check('a group folds in the list', (rig.name, group.name) in strut_bridge.folded)

    bpy.context.view_layer.update()
    _, after = exporter.send(bpy.context, root, dry_run=True)
    check('none of it changes what is sent', after == before)

    print('FAILURES', len(failures), flush=True)
    sys.exit(1 if failures else 0)


try:
    main()
except SystemExit:
    raise
except Exception:
    traceback.print_exc()
    sys.exit(1)
