"""
The bridge between Blender and Blockbench: each side picks up the other's saves without being asked.

Blender, for every model it has open, keeps a small status file in the system's temp folder (strut_bridge/sessions), so Blockbench knows the model
is open here and only needs to save; and a file per running Blender (strut_bridge/instances), so Blockbench can hand this Blender a model to open
(strut_bridge/requests) instead of starting another one.

It watches each model's file: when Blockbench saves it and Blender has nothing unsent, the model is read again at once; when Blender has changes
of its own, the panel says so and Send merges both.
"""

import hashlib
import json
import os
import tempfile
import time

import bpy

from . import exporter, importer

BRIDGE = os.path.join(tempfile.gettempdir(), 'strut_bridge')
SESSIONS = os.path.join(BRIDGE, 'sessions')
INSTANCES = os.path.join(BRIDGE, 'instances')
REQUESTS = os.path.join(BRIDGE, 'requests')

TICK = 1.0
HEARTBEAT = 2.0

KNOWN_MTIME = 'strut_known_mtime'   # on a root: the file's time when Blender last read or wrote it
STATUS = 'strut_status'             # on a root: the last thing that happened, for the panel
WARNINGS = 'strut_warnings'         # on a root: the last send's warnings, as JSON
SENT_MTIME = 'strut_sent_mtime'     # on a root: the file's time right after Blender last wrote it (Blockbench tells Blender's saves from its own by it)

dirty = set()          # names of roots with changes Blender has not sent
stale = set()          # names of roots whose file Blockbench saved since Blender read it, while Blender had changes of its own
quiet_until = [0.0]    # updates before this time are Blender's own doing (reading, sending), not the artist's
last_mode = ['OBJECT']
last_beat = [0.0]
pending_send = set()   # roots to send on the next tick


def session_file(path):
    return os.path.join(SESSIONS, hashlib.sha1(os.path.normcase(os.path.abspath(path)).encode('utf-8')).hexdigest()[:16] + '.json')


def roots():
    return [o for o in bpy.data.objects if o.get(importer.ROOT)]


def root_of(obj):
    """The model an object belongs to: the root above it, or the model whose collection it was added to"""
    seen = 0

    while obj is not None and seen < 256:
        if obj.get(importer.ROOT):
            return obj

        if obj.parent is None:
            for coll in obj.users_collection:
                for o in coll.objects:
                    if o.get(importer.ROOT):
                        return o

            # added to one of a model's own collections (its cubes, meshes or rig)
            for r in roots():
                if any(coll in model_collection(r).children_recursive for coll in obj.users_collection if model_collection(r) is not None):
                    return r

        obj = obj.parent
        seen += 1

    return None


def model_collection(root):
    return root.users_collection[0] if root.users_collection else None


def part_layer(context, root, part):
    """The view layer's entry for one of a model's collections ('cubes', 'meshes', 'rig'), whose eye shows or hides all of that kind"""
    coll = model_collection(root)
    target = next((c for c in coll.children if c.get(importer.PART) == part), None) if coll is not None else None

    if target is None:
        return None

    def find(layer):
        if layer.collection == target:
            return layer

        for child in layer.children:
            found = find(child)

            if found is not None:
                return found

        return None

    return find(context.view_layer.layer_collection)


def rig_of(root):
    """The armature whose bones are the model's groups"""
    return next((o for o in model_objects(root) if o.get(importer.KIND) == 'rig' and o.type == 'ARMATURE'), None)


def group_contents(rig, bone_names):
    """Everything in the groups named (their subgroups' too): the objects on their bones and everything under those"""
    names = set()

    for name in bone_names:
        bone = rig.data.bones.get(name)

        if bone is not None:
            names.add(bone.name)
            names.update(b.name for b in bone.children_recursive)

    out = []

    for obj in rig.children:
        if obj.parent_type == 'BONE' and obj.parent_bone in names:
            out.append(obj)
            out += obj.children_recursive

    return out, names


def active_root(context):
    obj = context.active_object
    root = root_of(obj) if obj is not None else None

    if root is not None:
        return root

    all_roots = roots()

    return all_roots[0] if len(all_roots) == 1 else None


def is_dirty(root):
    if root.name in dirty:
        return True

    # paint on a texture is not a scene update
    for image in bpy.data.images:
        if image.get(importer.TEXTURE) is not None and image.is_dirty:
            return True

    return False


def quiet(seconds=1.5):
    quiet_until[0] = time.time() + seconds


def mark_known(root):
    path = root.get(importer.PATH)

    if path and os.path.isfile(path):
        root[KNOWN_MTIME] = os.path.getmtime(path)

    dirty.discard(root.name)
    stale.discard(root.name)


def tag_redraw():
    wm = bpy.context.window_manager

    if wm is None:
        return

    for window in wm.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def view3d_override():
    """A context with a 3D view, for operators run from a timer"""
    wm = bpy.context.window_manager

    if wm is None:
        return {}

    for window in wm.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                region = next((r for r in area.regions if r.type == 'WINDOW'), None)
                return {'window': window, 'screen': window.screen, 'area': area, 'region': region}

    if wm.windows:
        return {'window': wm.windows[0], 'screen': wm.windows[0].screen}

    return {}


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Reading and sending, keeping the artist's place
# ---------------------------------------------------------------------------------------------------------------------------------------------

def model_objects(root):
    scene = exporter.Scene(root)

    return [o for o in scene.objects if o.get(importer.UUID) or o.get(importer.KIND) or o.type in ('MESH', 'EMPTY', 'ARMATURE')]


def node_of(obj):
    """The uuid of the model node an object hangs from: the group bone it is parented to, or the nearest part above it with a uuid"""
    p = obj.parent

    if p is not None and p.type == 'ARMATURE' and obj.parent_type == 'BONE' and obj.parent_bone in p.data.bones:
        uuid = p.data.bones[obj.parent_bone].get(importer.UUID)

        if uuid:
            return uuid

    while p is not None and p.get(importer.UUID) is None and not p.get(importer.ROOT):
        p = p.parent

    return p.get(importer.UUID) if p is not None else None


def hang(obj, uuid, root, by_uuid):
    """Parents obj to the node with uuid in a model read again: to its group bone, or its object, or else the root, keeping where it is"""
    matrix = obj.matrix_world.copy()

    for rig in [o for o in by_uuid.get('__rigs__', [])]:
        for bone in rig.data.bones:
            if bone.get(importer.UUID) == uuid:
                obj.parent = rig
                obj.parent_type = 'BONE'
                obj.parent_bone = bone.name
                obj.matrix_world = matrix
                return

    obj.parent_type = 'OBJECT'
    obj.parent = by_uuid.get(uuid, root)
    obj.matrix_world = matrix


def remove_model(root, keep_images=None):
    """Removes a model's objects and what only they used, keeping anything else the artist put under them (lights, cameras, references)"""
    parts = model_objects(root)
    part_names = {o.name for o in parts} | {root.name}
    kept = []

    for obj in bpy.data.objects:
        if obj.name in part_names or obj.parent is None or obj.parent.name not in part_names:
            continue

        kept.append((obj, node_of(obj), obj.matrix_world.copy()))

    data = set()
    materials = set()

    for obj in parts:
        if obj.data is not None:
            data.add(obj.data)

            for m in getattr(obj.data, 'materials', []) or []:
                if m is not None:
                    materials.add(m)

    images = {n.image for m in materials if m.node_tree for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image is not None}
    text = bpy.data.texts.get(root.get(importer.SNAPSHOT) or '')

    for obj in parts + [root]:
        bpy.data.objects.remove(obj, do_unlink=True)

    for block in data:
        if block.users == 0:
            if isinstance(block, bpy.types.Mesh):
                bpy.data.meshes.remove(block)
            elif isinstance(block, bpy.types.Armature):
                bpy.data.armatures.remove(block)

    for m in materials:
        if m.users == 0:
            bpy.data.materials.remove(m)

    if keep_images is not None:
        # read again: the same images take the file's pixels, so whatever shows them (the UV editor) shows the model's texture still
        for image in images:
            if image.get(importer.TEXTURE):
                keep_images.setdefault(image[importer.TEXTURE], image)

    for image in images:
        if image.users == 0 and image not in (keep_images or {}).values():
            bpy.data.images.remove(image)

    if text is not None:
        bpy.data.texts.remove(text)

    return kept


def copy_modifier(src, dst):
    for prop in src.bl_rna.properties:
        if prop.is_readonly or prop.identifier in ('name', 'type'):
            continue

        try:
            setattr(dst, prop.identifier, getattr(src, prop.identifier))
        except (AttributeError, TypeError, ValueError):
            pass


def reload_model(context, root):
    """Reads the model's file again in place of what Blender has, keeping what is selected, hidden and active, and the artist's modifiers"""
    path = root[importer.PATH]
    name = root.name
    collection = root.users_collection[0] if root.users_collection else None

    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')

    parts = model_objects(root)
    active = context.view_layer.objects.active
    active_uuid = active.get(importer.UUID) if active is not None else None
    selected = {o.get(importer.UUID) for o in parts if o.select_get() and o.get(importer.UUID)}
    hidden = {o.get(importer.UUID) for o in parts if o.hide_get() and o.get(importer.UUID)}
    hidden_cubes = {node_of(o) for o in parts if o.get(importer.KIND) == 'cubes' and o.hide_get()}
    rig = next((o for o in parts if o.get(importer.KIND) == 'rig'), None)
    hidden_groups = {b.get(importer.UUID) for b in rig.data.bones if b.get(importer.HIDDEN)} if rig is not None else set()
    modifiers = {}

    for o in parts:
        if o.get(importer.UUID):
            mods = [(m.name, m.type, m) for m in o.modifiers if m.type != 'ARMATURE']

            if mods:
                modifiers[o.get(importer.UUID)] = mods

    # the modifiers are copied before their objects go
    saved = {}

    for uuid, mods in modifiers.items():
        holder = bpy.data.objects.new('strut_modifiers', bpy.data.meshes.new('strut_modifiers'))
        saved[uuid] = holder

        for name_, type_, m in mods:
            copy_modifier(m, holder.modifiers.new(name_, type_))

    quiet()
    images = {}
    kept = remove_model(root, images)
    root = importer.import_model(context, path, name=name, collection=collection, images=images)

    # an image whose texture is gone from the model goes too
    for image in images.values():
        if image is not None and image.name in bpy.data.images and image.users == 0:
            bpy.data.images.remove(image)

    root.name = name
    parts = model_objects(root)
    by_uuid = {o.get(importer.UUID): o for o in parts if o.get(importer.UUID)}

    for uuid, holder in saved.items():
        target = by_uuid.get(uuid)

        if target is not None:
            for m in holder.modifiers:
                copy_modifier(m, target.modifiers.new(m.name, m.type))

        mesh = holder.data
        bpy.data.objects.remove(holder)
        bpy.data.meshes.remove(mesh)

    for o in parts:
        uuid = o.get(importer.UUID)

        if uuid in hidden:
            o.hide_set(True)

        if o.get(importer.KIND) == 'cubes' and node_of(o) in hidden_cubes:
            o.hide_set(True)

        if uuid in selected:
            o.select_set(True)

    if active_uuid in by_uuid:
        context.view_layer.objects.active = by_uuid[active_uuid]

    by_uuid['__rigs__'] = [o for o in parts if o.get(importer.KIND) == 'rig']

    for rig in by_uuid['__rigs__']:
        for bone in rig.data.bones:
            if bone.get(importer.UUID) in hidden_groups:
                bone[importer.HIDDEN] = True

    context.view_layer.update()

    for obj, parent_uuid, matrix in kept:
        hang(obj, parent_uuid, root, by_uuid)

    mark_known(root)
    quiet()

    return root


def open_model(context, path):
    """Reads a model in, or brings forward the one already here for that file"""
    path = os.path.abspath(path)

    for root in roots():
        if os.path.normcase(root.get(importer.PATH, '')) == os.path.normcase(path):
            focus(context, root)

            return root, False

    quiet()
    root = importer.import_model(context, path)
    mark_known(root)
    quiet()
    focus(context, root)
    beat(force=True)

    return root, True


def focus(context, root):
    for o in context.view_layer.objects:
        o.select_set(False)

    if root.name in context.view_layer.objects:
        context.view_layer.objects.active = root
        root.select_set(True)


def send(context, root):
    """Sends a model and brings Blender in step with what was written; returns the report"""
    quiet()
    report, reload = exporter.send(context, root)
    sent = root.get(SENT_MTIME)
    mark_known(root)
    # Blockbench is told at once that this write is Blender's, before the model is read again here
    beat(force=True)

    if reload:
        root = reload_model(context, root)

    if sent is not None:
        root[SENT_MTIME] = sent

    root[STATUS] = f"Sent at {time.strftime('%H:%M:%S')}: {report.summary()}"
    root[WARNINGS] = json.dumps(report.warnings)
    quiet()
    beat(force=True)

    return root, report


# ---------------------------------------------------------------------------------------------------------------------------------------------
# What Blockbench reads
# ---------------------------------------------------------------------------------------------------------------------------------------------

def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'

    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f)

    os.replace(tmp, path)


def beat(force=False):
    now = time.time()

    if not force and now - last_beat[0] < HEARTBEAT:
        return

    last_beat[0] = now

    try:
        write_json(os.path.join(INSTANCES, f"{os.getpid()}.json"), {'pid': os.getpid(), 'time': now, 'blend': bpy.data.filepath,
                                                                     'version': bpy.app.version_string})

        for root in roots():
            path = root.get(importer.PATH)

            if path:
                write_json(session_file(path), {'path': path, 'pid': os.getpid(), 'time': now, 'unsent': is_dirty(root),
                                                'sent_mtime': root.get(SENT_MTIME)})
    except OSError:
        pass


def clear_files():
    try:
        os.remove(os.path.join(INSTANCES, f"{os.getpid()}.json"))
    except OSError:
        pass

    for root in roots():
        try:
            file = session_file(root[importer.PATH])

            with open(file, encoding='utf-8') as f:
                mine = json.load(f).get('pid') == os.getpid()

            if mine:
                os.remove(file)
        except (OSError, ValueError, KeyError):
            pass


def take_requests():
    """Models Blockbench asked a running Blender to open: a request names the Blender it is for (one with no model open), and one that names
    none (from an older plugin) is taken only by a Blender with no model open, so each model has a Blender of its own"""
    if not os.path.isdir(REQUESTS):
        return []

    out = []
    idle = not roots()

    for name in os.listdir(REQUESTS):
        if not name.endswith('.json'):
            continue

        src = os.path.join(REQUESTS, name)

        try:
            with open(src, encoding='utf-8') as f:
                pid = json.load(f).get('pid')
        except (OSError, ValueError, AttributeError):
            continue

        if (pid is None and not idle) or (pid is not None and pid != os.getpid()):
            continue

        mine = src + f".{os.getpid()}"

        try:
            os.rename(src, mine)
        except OSError:
            continue

        try:
            with open(mine, encoding='utf-8') as f:
                request = json.load(f)

            if time.time() - float(request.get('time', 0)) < 60:
                out.append(request)
        except (OSError, ValueError):
            pass
        finally:
            try:
                os.remove(mine)
            except OSError:
                pass

    return out


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Watching
# ---------------------------------------------------------------------------------------------------------------------------------------------

def prefs():
    addon = bpy.context.preferences.addons.get(__package__)

    return addon.preferences if addon is not None else None


@bpy.app.handlers.persistent
def on_depsgraph(scene, depsgraph):
    if time.time() < quiet_until[0]:
        return

    for update in depsgraph.updates:
        if not (update.is_updated_geometry or update.is_updated_transform):
            continue

        block = update.id.original if hasattr(update.id, 'original') else update.id

        if isinstance(block, bpy.types.Object):
            root = root_of(block)

            if root is not None:
                dirty.add(root.name)


def tick():
    try:
        _tick()
    except Exception as e:  # a timer that raises is removed: keep it running
        print('Strut Bridge:', e)

    return TICK


def _tick():
    p = prefs()
    context = bpy.context
    beat()

    for request in take_requests():
        if request.get('action') == 'open' and request.get('path') and os.path.isfile(request['path']):
            with context.temp_override(**view3d_override()):
                root, _ = open_model(bpy.context, request['path'])
                frame_view(root)

    # leaving a mode where things are edited
    mode = context.mode
    left_edit = last_mode[0] != 'OBJECT' and mode == 'OBJECT'
    last_mode[0] = mode

    for root in roots():
        path = root.get(importer.PATH)

        if not path or not os.path.isfile(path):
            continue

        if left_edit and p is not None and p.send_on_edit_exit and is_dirty(root):
            pending_send.add(root.name)

        mtime = os.path.getmtime(path)

        if mtime > float(root.get(KNOWN_MTIME, 0)) + 1e-3:
            if is_dirty(root):
                if root.name not in stale:
                    stale.add(root.name)
                    root[STATUS] = "Blockbench saved this model: Send merges both, Reload takes Blockbench's"
                    tag_redraw()
            elif p is None or p.auto_reload:
                if mode != 'OBJECT':
                    continue

                with context.temp_override(**view3d_override()):
                    root = reload_model(bpy.context, root)

                root[STATUS] = f"Read Blockbench's save at {time.strftime('%H:%M:%S')}"
                tag_redraw()

    for name in list(pending_send):
        pending_send.discard(name)
        root = bpy.data.objects.get(name)

        if root is None or mode != 'OBJECT':
            continue

        try:
            with context.temp_override(**view3d_override()):
                send(bpy.context, root)
        except Exception as e:
            root[STATUS] = f"Could not send: {e}"

        tag_redraw()


def frame_view(root):
    """Shows the whole model in the 3D view, its textures on"""
    override = view3d_override()

    if 'area' not in override:
        return

    space = override['area'].spaces.active

    if space.type == 'VIEW_3D':
        space.shading.type = 'SOLID' if space.shading.type == 'WIREFRAME' else space.shading.type
        space.shading.color_type = 'TEXTURE'
        # the dashed lines from every part to its group's bone only clutter the view
        space.overlay.show_relationship_lines = False

    try:
        with bpy.context.temp_override(**override):
            for o in bpy.context.view_layer.objects:
                o.select_set(False)

            for o in model_objects(root):
                if o.visible_get() and o.type == 'MESH':
                    o.select_set(True)

            # the model's front, as Blockbench shows it first
            bpy.ops.view3d.view_axis(type='FRONT')
            bpy.ops.view3d.view_selected()

            for o in bpy.context.view_layer.objects:
                o.select_set(False)

            root.select_set(True)
            bpy.context.view_layer.objects.active = root
    except RuntimeError:
        pass


@bpy.app.handlers.persistent
def on_save_post(*_):
    p = prefs()

    if p is None or not p.send_on_save:
        return

    for root in roots():
        if is_dirty(root):
            pending_send.add(root.name)


@bpy.app.handlers.persistent
def on_load_post(*_):
    # a .blend opened: whether its models are behind their files is found by the watch, as for any save of Blockbench's
    dirty.clear()
    stale.clear()
    quiet()
    beat(force=True)


def register():
    bpy.app.handlers.depsgraph_update_post.append(on_depsgraph)
    bpy.app.handlers.save_post.append(on_save_post)
    bpy.app.handlers.load_post.append(on_load_post)

    if not bpy.app.timers.is_registered(tick):
        bpy.app.timers.register(tick, first_interval=TICK, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)

    for handlers, fn in ((bpy.app.handlers.depsgraph_update_post, on_depsgraph), (bpy.app.handlers.save_post, on_save_post),
                         (bpy.app.handlers.load_post, on_load_post)):
        if fn in handlers:
            handlers.remove(fn)

    clear_files()
