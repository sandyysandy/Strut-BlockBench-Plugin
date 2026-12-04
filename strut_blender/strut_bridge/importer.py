"""
Reads a .bbmodel into Blender.

Every node of the model becomes something an artist can work on, placed exactly where Blockbench draws it:
  - a group is an empty at its pivot, turned as the group is
  - a mesh is a mesh object, its vertices, faces, UVs and textures as Blockbench has them
  - the cubes of a group are one mesh object for the group (a model can have thousands), each cube's eight corners tagged with the cube and the
    corner, so the cube can be read back exactly; only the faces Blockbench draws (the ones with a texture) are made
  - an armature is an armature object, its bones placed and turned as Blockbench's, and the meshes it skins weighted to them by vertex groups
  - anything else (a locator, a null object, a type this add-on does not know) is an empty that is written back as it was

What was read is kept as a snapshot (a text block), so sending back can tell what Blender changed from what Blockbench changed since.
"""

import base64
import hashlib
import json
import os
import tempfile
import zlib

import bpy
from mathutils import Matrix, Vector

from . import bb

# What each Blender object is to the model
KIND = 'strut_kind'          # 'rig' (the groups, as bones), 'group' (one added in Blender as an empty), 'cubes', 'mesh', 'armature', 'other'
UUID = 'strut_uuid'          # the node's uuid in the model
ROOT = 'strut_root'          # on the model's root object: True
PATH = 'strut_path'          # on the root: the .bbmodel it is linked to
SNAPSHOT = 'strut_snapshot'  # on the root: the name of the text block holding what was read
TEXTURE = 'strut_texture'    # on a material and its image: the texture's uuid
HASH = 'strut_hash'          # on an image: the hash of the image file it was read from
ORDER = 'strut_order'        # on an object: its place among its parent's children in the model
BONE = 'strut_bone'          # on an object under an armature object: the uuid of the bone it is on in the model, if it is on one
VKEYS = 'strut_vkeys'        # on a mesh object: its vertices' keys, as JSON; the strut_vkey attribute is 1 + the index of a vertex's key (0: new)
FKEYS = 'strut_fkeys'        # on a mesh object: its faces' keys, as JSON; the strut_fkey attribute is 1 + the index of a face's key (0: new)
BLENDER_NAME = 'strut_blender_name'  # the name Blender gave a node when it was read: a different one means the artist renamed it
EXTRA = 'strut_extra_faces'  # on a mesh object: Blockbench faces of fewer than three corners (no polygon), as JSON

ATTR_VKEY = 'strut_vkey'
ATTR_FKEY = 'strut_fkey'
ATTR_CUBE = 'strut_cube'      # 1 + the cube's index in the snapshot's cube list (0: geometry added in Blender)
ATTR_CORNER = 'strut_corner'  # the corner of the cube: x + 2y + 4z, each 1 at the cube's "to" side

OUTLINER_ORDER = 'strut_outliner_order'  # on the root: the order the artist put parts in, in Blender's outliner, as JSON (until sent)
HIDDEN = 'strut_hidden'      # on a group's bone: the group is hidden (its bone's own hide only says whether the bone is drawn)
MESH_ORDER = 'strut_mesh_order'  # on a mesh object: 1 when it was placed turning as Blockbench turns a mesh (an older add-on turned it as a cube)
PART = 'strut_part'          # on a collection of the model's: what it holds ('cubes', 'meshes', 'rig')
GROUP_BONE_LENGTH = 0.1      # how long a group's bone is drawn (Blender units); only how it looks

UV_LAYER = 'UVMap'
NO_TEXTURE = 'Strut: no texture'


# ---------------------------------------------------------------------------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------------------------------------------------------------------------

def read_document(path):
    with open(path, 'r', encoding='utf-8-sig') as f:
        return json.load(f)


class Tree:
    """The model's nodes, walked from the outliner: each node's kind, its data, its parent and its place among its siblings"""

    def __init__(self, doc):
        self.doc = doc
        self.groups = {g['uuid']: g for g in doc.get('groups') or [] if isinstance(g, dict) and 'uuid' in g}
        self.elements = {e['uuid']: e for e in doc.get('elements') or [] if isinstance(e, dict) and 'uuid' in e}
        self.nodes = {}       # uuid -> (kind, data, parent uuid or None, place)
        self.order = []       # uuids, parents before children
        self.children = {}    # parent uuid or None -> [uuid]

        for place, entry in enumerate(doc.get('outliner') or []):
            self._visit(entry, None, place)

    def _add(self, uuid, kind, data, parent, place):
        if uuid in self.nodes:
            return False

        self.nodes[uuid] = (kind, data, parent, place)
        self.order.append(uuid)
        self.children.setdefault(parent, []).append(uuid)

        return True

    def _visit(self, entry, parent, place):
        # the outliner is what Blockbench reads the hierarchy from: a string is an element with no children, a dict a group or an element
        # that has children (an armature, a bone), its children listed on the dict
        if isinstance(entry, str):
            uuid, children = entry, None
        elif isinstance(entry, dict) and 'uuid' in entry:
            uuid, children = entry['uuid'], entry.get('children') or []
        else:
            return

        element = self.elements.get(uuid)

        if element is not None:
            kind = element.get('type') or 'cube'

            if not self._add(uuid, kind, element, parent, place):
                return
        else:
            if children is None:
                return

            # format 5 keeps a group's data in "groups"; older files keep it on the outliner node itself
            if not self._add(uuid, 'group', self.groups.get(uuid) or entry, parent, place):
                return

        for i, child in enumerate(children or []):
            self._visit(child, uuid, i)

    def kind(self, uuid):
        return self.nodes[uuid][0] if uuid in self.nodes else None

    def data(self, uuid):
        return self.nodes[uuid][1] if uuid in self.nodes else None

    def parent(self, uuid):
        return self.nodes[uuid][2] if uuid in self.nodes else None


def texture_index(value, textures):
    """A face's texture as an index into the model's textures, or None: Blockbench saves an index, an older file a uuid, and None or false for none"""
    if value is None or value is False:
        return None

    if isinstance(value, bool):
        return None

    if isinstance(value, int):
        return value if 0 <= value < len(textures) else None

    if isinstance(value, str):
        for i, t in enumerate(textures):
            if t.get('uuid') == value:
                return i

    return None


def uv_size(doc, textures, index):
    """The UV grid of a texture (per-texture UV size), or the project's"""
    if index is not None and 0 <= index < len(textures):
        t = textures[index]
        w = t.get('uv_width') or t.get('width')
        h = t.get('uv_height') or t.get('height')

        if w and h:
            return float(w), float(h)

    res = doc.get('resolution') or {}

    return float(res.get('width') or 16), float(res.get('height') or 16)


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Textures and materials
# ---------------------------------------------------------------------------------------------------------------------------------------------

def texture_bytes(texture, model_dir):
    """The image file of a texture: embedded in the model, or read from its path"""
    source = texture.get('source') or ''

    if source.startswith('data:') and ',' in source:
        try:
            return base64.b64decode(source.split(',', 1)[1])
        except ValueError:
            pass

    for candidate in (texture.get('path'), texture.get('relative_path')):
        if not candidate:
            continue

        full = candidate if os.path.isabs(candidate) else os.path.normpath(os.path.join(model_dir, candidate))

        if os.path.isfile(full):
            with open(full, 'rb') as f:
                return f.read()

    return None


def cache_dir():
    path = os.path.join(tempfile.gettempdir(), 'strut_bridge', 'images')
    os.makedirs(path, exist_ok=True)

    return path


def load_image(texture, model_dir, reuse=None):
    """The texture's image: a new one, or (reading the model again) the one Blender already had for it, its pixels made the file's, so the
    UV editor and anything else showing it keep showing the texture the model uses"""
    data = texture_bytes(texture, model_dir)
    name = texture.get('name') or 'texture'

    if reuse is not None and data is not None:
        digest = hashlib.sha1(data).hexdigest()
        file = os.path.join(cache_dir(), digest + '.png')

        if not os.path.isfile(file):
            with open(file, 'wb') as f:
                f.write(data)

        # the file's own bytes packed again (not the pixels re-encoded), so its hash says it is unpainted
        if reuse.packed_file is not None:
            reuse.unpack(method='REMOVE')

        reuse.source = 'FILE'
        reuse.filepath = file
        reuse.reload()
        reuse.pack()
        reuse[TEXTURE] = texture.get('uuid', '')
        reuse[HASH] = digest

        return reuse

    if data is None:
        image = bpy.data.images.new(name, 16, 16, alpha=True)
        image.generated_color = (1.0, 0.0, 1.0, 1.0)
        image[TEXTURE] = texture.get('uuid', '')
        image[HASH] = ''

        return image

    digest = hashlib.sha1(data).hexdigest()
    file = os.path.join(cache_dir(), digest + '.png')

    if not os.path.isfile(file):
        with open(file, 'wb') as f:
            f.write(data)

    image = bpy.data.images.load(file, check_existing=False)
    image.name = name
    image.pack()
    image[TEXTURE] = texture.get('uuid', '')
    image[HASH] = digest

    return image


def make_material(name, image=None, colour=(0.5, 0.5, 0.5, 1.0)):
    mat = bpy.data.materials.new(name)

    if hasattr(mat, 'use_nodes') and not mat.use_nodes:
        mat.use_nodes = True

    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)

    if bsdf is None:
        bsdf = nodes.new('ShaderNodeBsdfPrincipled')
        out = next((n for n in nodes if n.type == 'OUTPUT_MATERIAL'), None) or nodes.new('ShaderNodeOutputMaterial')
        links.new(bsdf.outputs[0], out.inputs[0])

    if 'Roughness' in bsdf.inputs:
        bsdf.inputs['Roughness'].default_value = 1.0

    if image is not None:
        node = nodes.new('ShaderNodeTexImage')
        node.image = image
        node.interpolation = 'Closest'
        node.location = (bsdf.location.x - 320, bsdf.location.y)
        links.new(node.outputs['Color'], bsdf.inputs['Base Color'])

        if 'Alpha' in bsdf.inputs:
            links.new(node.outputs['Alpha'], bsdf.inputs['Alpha'])

        mat[TEXTURE] = image.get(TEXTURE, '')
    else:
        bsdf.inputs['Base Color'].default_value = colour
        mat.diffuse_color = colour

    # cut-out alpha, as Blockbench draws it, and both sides
    if hasattr(mat, 'surface_render_method'):
        mat.surface_render_method = 'DITHERED'
    elif hasattr(mat, 'blend_method'):
        mat.blend_method = 'CLIP'

    mat.use_backface_culling = False

    return mat


def build_materials(doc, model_dir, name, images=None):
    """A material per texture, in the model's order, and one last for faces with no texture (images: texture uuid -> an image to reuse)"""
    materials = []

    for i, texture in enumerate(doc.get('textures') or []):
        image = load_image(texture, model_dir, (images or {}).pop(texture.get('uuid'), None) if texture.get('uuid') else None)
        materials.append(make_material(f"{name}: {texture.get('name') or 'texture %d' % i}", image))

    none = make_material(f"{name}: {NO_TEXTURE}", None, (0.35, 0.35, 0.38, 1.0))
    none[TEXTURE] = ''
    materials.append(none)

    return materials


def give_materials(mesh, materials):
    for m in materials:
        mesh.materials.append(m)


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Building meshes
# ---------------------------------------------------------------------------------------------------------------------------------------------

def set_uvs(mesh, uvs):
    layer = mesh.uv_layers.get(UV_LAYER) or mesh.uv_layers.new(name=UV_LAYER)
    flat = [c for uv in uvs for c in uv]
    layer.uv.foreach_set('vector', flat)


def set_int_attribute(mesh, name, domain, values):
    attribute = mesh.attributes.get(name) or mesh.attributes.new(name, 'INT', domain)
    attribute.data.foreach_set('value', values)


def build_mesh_object(name, element, doc, materials, coll):
    """A Blockbench mesh as a mesh object: vertices in its own frame, faces in Blockbench's walking order, per-corner UVs, a material per texture"""
    textures = doc.get('textures') or []
    vertices = element.get('vertices') or {}
    vkeys = list(vertices.keys())
    vindex = {k: i for i, k in enumerate(vkeys)}
    positions = [Vector(vertices[k]) * bb.UNIT for k in vkeys]

    polygons = []
    loop_uvs = []
    material_indices = []
    fkeys = []
    extra = {}

    for fkey, face in (element.get('faces') or {}).items():
        keys = [k for k in face.get('vertices') or [] if k in vindex]

        if len(keys) < 3:
            extra[fkey] = face
            continue

        keys = bb.sorted_face_vertices(keys, vertices)
        index = texture_index(face.get('texture'), textures)
        w, h = uv_size(doc, textures, index)
        uv = face.get('uv') or {}

        polygons.append([vindex[k] for k in keys])
        loop_uvs.extend((uv.get(k, [0, 0])[0] / w, 1.0 - uv.get(k, [0, 0])[1] / h) for k in keys)
        material_indices.append(index if index is not None else len(materials) - 1)
        fkeys.append(fkey)

    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(p) for p in positions], [], polygons)
    give_materials(mesh, materials)
    set_uvs(mesh, loop_uvs)
    mesh.polygons.foreach_set('material_index', material_indices)
    set_int_attribute(mesh, ATTR_VKEY, 'POINT', list(range(1, len(vkeys) + 1)))
    set_int_attribute(mesh, ATTR_FKEY, 'FACE', list(range(1, len(fkeys) + 1)))

    if element.get('shading', 'smooth') == 'flat':
        mesh.polygons.foreach_set('use_smooth', [False] * len(polygons))
    else:
        mesh.polygons.foreach_set('use_smooth', [True] * len(polygons))

    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    coll.objects.link(obj)
    obj[VKEYS] = json.dumps(vkeys)
    obj[FKEYS] = json.dumps(fkeys)

    if extra:
        obj[EXTRA] = json.dumps(extra)

    return obj, vindex


def build_cubes_object(name, cubes, tree, parent_uuid, cube_list, materials, coll):
    """The cubes of one parent as a single mesh: eight tagged corners a cube, a polygon for each side Blockbench draws"""
    doc = tree.doc
    textures = doc.get('textures') or []
    parent_data = tree.data(parent_uuid)
    parent_kind = tree.kind(parent_uuid)

    positions = []
    cube_ids = []
    corner_ids = []
    polygons = []
    loop_uvs = []
    material_indices = []

    for uuid in cubes:
        cube = tree.data(uuid)
        frame = bb.local_matrix(cube, 'cube', parent_data, parent_kind)
        base = len(positions)
        cube_list.append(uuid)
        index = len(cube_list)

        for corner, p in enumerate(bb.cube_corners(cube)):
            positions.append(frame @ (p * bb.UNIT))
            cube_ids.append(index)
            corner_ids.append(corner)

        faces = cube.get('faces') or {}

        for side in bb.SIDES:
            face = faces.get(side)

            if not face:
                continue

            tex = texture_index(face.get('texture'), textures)

            if tex is None:
                continue

            w, h = uv_size(doc, textures, tex)
            corner_uvs = bb.rect_corner_uvs(bb.face_rect(cube, side), face.get('rotation') or 0)
            corners = bb.SIDE_CORNERS[side]

            polygons.append([base + corners[i] for i in bb.SIDE_LOOP])
            loop_uvs.extend((corner_uvs[i][0] / w, 1.0 - corner_uvs[i][1] / h) for i in bb.SIDE_LOOP)
            material_indices.append(tex)

    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(p) for p in positions], [], polygons)
    give_materials(mesh, materials)
    set_uvs(mesh, loop_uvs)
    mesh.polygons.foreach_set('material_index', material_indices)
    mesh.polygons.foreach_set('use_smooth', [False] * len(polygons))
    set_int_attribute(mesh, ATTR_CUBE, 'POINT', cube_ids)
    set_int_attribute(mesh, ATTR_CORNER, 'POINT', corner_ids)
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    coll.objects.link(obj)

    return obj


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Armatures
# ---------------------------------------------------------------------------------------------------------------------------------------------

def bone_matrices(tree, armature_uuid):
    """Each bone of an armature at rest, in the armature's frame (Blender units), parents first"""
    out = {}

    def visit(uuid, parent_matrix, parent_uuid):
        for child in tree.children.get(uuid, []):
            if tree.kind(child) != 'armature_bone':
                continue

            data = tree.data(child)
            m = parent_matrix @ bb.local_matrix(data, 'armature_bone', tree.data(parent_uuid), tree.kind(parent_uuid))
            out[child] = (m, uuid if uuid != armature_uuid else None)
            visit(child, m, child)

    visit(armature_uuid, Matrix.Identity(4), armature_uuid)

    return out


def build_armature_object(context, name, tree, armature_uuid, coll):
    data = bpy.data.armatures.new(name)
    data.display_type = 'OCTAHEDRAL'
    obj = bpy.data.objects.new(name, data)
    coll.objects.link(obj)
    obj.show_in_front = True

    bones = bone_matrices(tree, armature_uuid)
    names = {}

    if not bones:
        return obj, names, bones

    with edit_mode(context, obj):
        edit = data.edit_bones

        for uuid, (matrix, parent) in bones.items():
            bone = tree.data(uuid)
            eb = edit.new(bone.get('name') or 'bone')
            length = max(float(bone.get('length') or 8.0) * bb.UNIT, 1e-4)
            eb.head = (0, 0, 0)
            eb.tail = (0, length, 0)
            eb.matrix = matrix
            eb.use_connect = False
            eb[UUID] = uuid
            eb[BLENDER_NAME] = eb.name

            if parent is not None and parent in names:
                eb.parent = edit[names[parent]]

            names[uuid] = eb.name

    return obj, names, bones


class edit_mode:
    """Runs a block with an object in Edit Mode, in the background or the UI alike, and puts everything back"""

    def __init__(self, context, obj):
        self.context = context
        self.obj = obj

    def __enter__(self):
        view_layer = self.context.view_layer
        self.active = view_layer.objects.active
        self.mode = self.context.mode

        if self.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        view_layer.objects.active = self.obj
        bpy.ops.object.mode_set(mode='EDIT')

        return self

    def __exit__(self, *exc):
        bpy.ops.object.mode_set(mode='OBJECT')
        self.context.view_layer.objects.active = self.active

        return False


# ---------------------------------------------------------------------------------------------------------------------------------------------
# The whole model
# ---------------------------------------------------------------------------------------------------------------------------------------------

def snapshot_of(doc, cube_list):
    """What was read, kept to compare against when sending back: the document as it was, its textures' images by hash only"""
    kept = dict(doc)
    kept['textures'] = []

    for t in doc.get('textures') or []:
        t = dict(t)
        source = t.pop('source', '') or ''

        if source.startswith('data:') and ',' in source:
            try:
                t['strut_source_hash'] = hashlib.sha1(base64.b64decode(source.split(',', 1)[1])).hexdigest()
            except ValueError:
                pass

        kept['textures'].append(t)

    return {'doc': kept, 'cubes': cube_list}


def store_snapshot(name, snapshot, text=None):
    """Keeps a snapshot in a text block saved with the .blend: compressed, in short lines (Blender's text editor is slow with one long line)"""
    packed = base64.b64encode(zlib.compress(json.dumps(snapshot, separators=(',', ':')).encode('utf-8'), 6)).decode('ascii')

    if text is None:
        text = bpy.data.texts.new(name)

    text.from_string('\n'.join(packed[i:i + 100] for i in range(0, len(packed), 100)))
    text.use_fake_user = True

    return text.name


def load_snapshot(name):
    text = bpy.data.texts.get(name or '')

    if text is None:
        return None

    try:
        return json.loads(zlib.decompress(base64.b64decode(''.join(text.as_string().split()))).decode('utf-8'))
    except (ValueError, zlib.error):
        return None


def part_collection(collection, part, label):
    """The model's collection for one kind of part (cubes, meshes, the rig), so each can be shown or hidden at once"""
    for child in collection.children:
        if child.get(PART) == part:
            return child

    child = bpy.data.collections.new(f"{label}")
    child[PART] = part
    collection.children.link(child)

    return child


def group_frames(tree):
    """Every group's frame in the model (Blender units, Blockbench's axes), parents first"""
    frames = {}

    for uuid in tree.order:
        if tree.kind(uuid) != 'group':
            continue

        parent = tree.parent(uuid)
        local = bb.local_matrix(tree.data(uuid), 'group', tree.data(parent), tree.kind(parent))
        frames[uuid] = (frames[parent] @ local) if parent in frames else local

    return frames


def build_rig(context, name, tree, frames, coll):
    """
    The model's groups as the bones of one armature: the group tree is the bone tree, each bone at its group's pivot and turned as the group
    is. Posing a bone moves everything in its group, its subgroups too, as moving a group does in Blockbench
    """
    data = bpy.data.armatures.new(f"{name} groups")
    data.display_type = 'OCTAHEDRAL'
    obj = bpy.data.objects.new(f"{name} groups", data)
    coll.objects.link(obj)
    obj.show_in_front = True
    obj[KIND] = 'rig'
    names = {}

    if not frames:
        return obj, names

    with edit_mode(context, obj):
        for uuid, frame in frames.items():
            group = tree.data(uuid)
            eb = data.edit_bones.new(group.get('name') or 'group')
            eb.head = (0, 0, 0)
            eb.tail = (0, GROUP_BONE_LENGTH, 0)
            eb.matrix = frame
            eb[UUID] = uuid
            eb[BLENDER_NAME] = eb.name
            parent = tree.parent(uuid)

            if parent in names:
                eb.parent = data.edit_bones[names[parent]]

            names[uuid] = eb.name

    for uuid, bone_name in names.items():
        if tree.data(uuid).get('visibility') is False:
            data.bones[bone_name][HIDDEN] = True

    return obj, names


def on_group_bone(obj, rig, bone_name, basis):
    """Parents obj to a group's bone, its matrix given in the model's frame (Blender keeps a bone's children at the bone's tail: undone here)"""
    bone = rig.data.bones[bone_name]
    obj.parent = rig
    obj.parent_type = 'BONE'
    obj.parent_bone = bone_name
    obj.matrix_parent_inverse = (bone.matrix_local @ Matrix.Translation((0, bone.length, 0))).inverted()
    obj.matrix_basis = basis


def import_model(context, path, name=None, collection=None, images=None):
    """
    Reads the .bbmodel at path into a new collection and returns its root object

    :param collection: The collection to put it in (made when None)
    """
    path = os.path.abspath(path)
    doc = read_document(path)
    tree = Tree(doc)
    model_dir = os.path.dirname(path)
    name = name or doc.get('name') or os.path.splitext(os.path.basename(path))[0]

    if collection is None:
        collection = bpy.data.collections.new(f"Strut: {name}")
        context.scene.collection.children.link(collection)

    root = bpy.data.objects.new(name, None)
    root.empty_display_type = 'ARROWS'
    root.empty_display_size = 0.5
    collection.objects.link(root)
    root.matrix_world = bb.ROOT_MATRIX
    root[ROOT] = True
    root[PATH] = path

    cubes_coll = part_collection(collection, 'cubes', f"{name}: cubes")
    meshes_coll = part_collection(collection, 'meshes', f"{name}: meshes")
    rig_coll = part_collection(collection, 'rig', f"{name}: rig")
    frames = group_frames(tree)
    rig, group_bones = build_rig(context, name, tree, frames, rig_coll)
    rig.parent = root
    # the groups' bones carry the model's parts; they are not drawn (the Strut outliner shows the groups)
    rig.hide_set(True)
    rig.matrix_parent_inverse = Matrix.Identity(4)
    rig.matrix_basis = Matrix.Identity(4)

    materials = build_materials(doc, model_dir, name, images)
    objects = {}           # uuid -> Blender object
    armature_of = {}       # node uuid inside an armature -> the armature's uuid
    bone_frames = {}       # bone uuid -> its matrix in the armature's frame
    bone_names = {}        # bone uuid -> its Blender name
    mesh_keys = {}         # mesh uuid -> {vertex key: index}
    cube_list = []
    cubes_by_parent = {}

    def hidden_by_group(parent):
        while parent is not None:
            if tree.kind(parent) == 'group' and tree.data(parent).get('visibility') is False:
                return True

            parent = tree.parent(parent)

        return False

    def place(obj, uuid, kind, data, parent):
        """Parents obj where the node sits and places it there"""
        parent_kind = tree.kind(parent)
        local = bb.local_matrix(data, kind, tree.data(parent), parent_kind)

        if parent_kind == 'group':
            on_group_bone(obj, rig, group_bones[parent], frames[parent] @ local)
        elif parent_kind == 'armature_bone':
            # a node on a bone: placed from the bone, under the armature object
            obj.parent = objects[armature_of[parent]]
            obj[BONE] = parent
            obj.matrix_parent_inverse = Matrix.Identity(4)
            obj.matrix_basis = bone_frames[parent] @ local
        else:
            obj.parent = objects.get(parent, root)
            obj.matrix_parent_inverse = Matrix.Identity(4)
            obj.matrix_basis = local

        obj[UUID] = uuid
        obj[ORDER] = tree.nodes[uuid][3]

        if kind == 'mesh':
            obj[MESH_ORDER] = 1

    for uuid in tree.order:
        kind, data, parent, _ = tree.nodes[uuid]

        if parent in armature_of or tree.kind(parent) == 'armature':
            armature_of[uuid] = armature_of.get(parent, parent)

        label = data.get('name') or kind

        if kind == 'group':
            # a bone of the rig, made above
            continue

        elif kind == 'cube':
            cubes_by_parent.setdefault(parent, []).append(uuid)

        elif kind == 'mesh':
            obj, vindex = build_mesh_object(label, data, doc, materials, meshes_coll)
            obj[KIND] = 'mesh'
            place(obj, uuid, kind, data, parent)
            objects[uuid] = obj
            mesh_keys[uuid] = vindex

            if data.get('visibility') is False or hidden_by_group(parent):
                obj.hide_set(True)

        elif kind == 'armature':
            obj, names, arm_frames = build_armature_object(context, label, tree, uuid, rig_coll)
            obj[KIND] = 'armature'
            place(obj, uuid, kind, data, parent)
            objects[uuid] = obj
            bone_names.update(names)

            for bone_uuid, (matrix, _) in arm_frames.items():
                bone_frames[bone_uuid] = matrix

        elif kind == 'armature_bone':
            continue

        else:
            obj = bpy.data.objects.new(label, None)
            obj.empty_display_type = 'SPHERE'
            obj.empty_display_size = 0.05
            rig_coll.objects.link(obj)
            obj[KIND] = 'other'
            place(obj, uuid, kind, data, parent)
            objects[uuid] = obj

    # the cubes of each parent, as one object under it
    for parent, cubes in cubes_by_parent.items():
        label = f"{tree.data(parent).get('name') or 'bone'} cubes" if parent is not None else f"{name} cubes"
        obj = build_cubes_object(label, cubes, tree, parent, cube_list, materials, cubes_coll)
        obj[KIND] = 'cubes'

        if hidden_by_group(parent):
            obj.hide_set(True)

        if tree.kind(parent) == 'group':
            on_group_bone(obj, rig, group_bones[parent], frames[parent])
        else:
            obj.parent = objects[armature_of[parent]] if tree.kind(parent) == 'armature_bone' else root
            obj.matrix_parent_inverse = Matrix.Identity(4)
            obj.matrix_basis = bone_frames[parent] if tree.kind(parent) == 'armature_bone' else Matrix.Identity(4)

        if tree.kind(parent) == 'armature_bone':
            obj[BONE] = parent
        obj[ORDER] = min(tree.nodes[c][3] for c in cubes)

    # skin weights: a vertex group per bone on each mesh a bone weighs, and an armature modifier
    by_prefix = {}

    for uuid in mesh_keys:
        by_prefix.setdefault(uuid[:6], uuid)

    skinned = {}

    for bone_uuid, bone_name in bone_names.items():
        weights = tree.data(bone_uuid).get('vertex_weights') or {}
        batches = {}

        for key, weight in weights.items():
            if ':' not in key or not isinstance(weight, (int, float)) or weight <= 0:
                continue

            prefix, vkey = key.split(':', 1)
            mesh_uuid = by_prefix.get(prefix)

            if mesh_uuid is None or vkey not in mesh_keys[mesh_uuid]:
                continue

            batches.setdefault((mesh_uuid, float(weight)), []).append(mesh_keys[mesh_uuid][vkey])

        for (mesh_uuid, weight), indices in batches.items():
            obj = objects[mesh_uuid]
            group = obj.vertex_groups.get(bone_name) or obj.vertex_groups.new(name=bone_name)
            group.add(indices, weight, 'REPLACE')
            skinned[mesh_uuid] = armature_of.get(bone_uuid)

    for mesh_uuid, armature_uuid in skinned.items():
        if armature_uuid is None or armature_uuid not in objects:
            continue

        modifier = objects[mesh_uuid].modifiers.new('Armature', 'ARMATURE')
        modifier.object = objects[armature_uuid]

    for obj in objects.values():
        obj[BLENDER_NAME] = obj.name

    context.view_layer.update()

    root[SNAPSHOT] = store_snapshot(f"strut.{name}.snapshot", snapshot_of(doc, cube_list))

    return root
