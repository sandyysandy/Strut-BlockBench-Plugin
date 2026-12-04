"""
Sends what was done in Blender back into the .bbmodel.

The file on disk stays the one source of truth. Sending reads it fresh and patches it:
  - what Blender changed (against the snapshot taken when the model was read) is written over it
  - what Blockbench changed since, and Blender did not, is kept
  - everything Blender has no part in (animations, physics, scenes, Strut's own settings, anything unknown) is left as it is

A cube stays a cube: its eight corners are read back as a box (moved, turned, resized as the artist left it) and its UVs as a face rectangle. Only a
cube that is no longer a box, or whose UVs no longer lie on its sides as a rectangle, is turned into a mesh, and the report says which.
"""

import base64
import hashlib
import json
import math
import os
import random
import re
import shutil
import string
import time
import uuid as uuidlib

import bpy
from mathutils import Matrix, Vector

from . import bb
from .importer import (OUTLINER_ORDER, ATTR_CORNER, BLENDER_NAME, ATTR_CUBE, ATTR_FKEY, ATTR_VKEY, BONE, EXTRA, FKEYS, HASH, KIND, MESH_ORDER, NO_TEXTURE, PATH,
                       ROOT, SNAPSHOT, TEXTURE,
                       UUID, UV_LAYER, VKEYS, Tree, load_snapshot, read_document, snapshot_of, store_snapshot, texture_index, uv_size)

# Within these a value read back is the one that was read in, and is written as it was (Blender keeps 32-bit floats)
POSITION_TOLERANCE = 1e-3
UV_TOLERANCE = 2e-3
ROTATION_TOLERANCE = 1e-4

# How far a cube's corners may be from a box for it to still be one (Blockbench units)
BOX_TOLERANCE = 2e-3

NAME_SUFFIX = re.compile(r'\.\d{3}$')


class Report:
    def __init__(self):
        self.lines = []
        self.warnings = []
        self.counts = {}

    def count(self, what, n=1):
        self.counts[what] = self.counts.get(what, 0) + n

    def warn(self, text):
        self.warnings.append(text)

    def summary(self):
        parts = [f"{n} {what}" for what, n in self.counts.items() if n]

        return ', '.join(parts) if parts else 'no changes'


def new_uuid():
    return str(uuidlib.uuid4())


def new_key(taken, length=8):
    alphabet = string.ascii_letters + string.digits

    while True:
        key = ''.join(random.choice(alphabet) for _ in range(length))

        if key not in taken:
            taken.add(key)
            return key


def plain_name(name):
    return NAME_SUFFIX.sub('', name)


def name_of(obj_or_bone, base_name):
    """The node's name: as it was read unless the artist renamed it in Blender (Blender's own .001 suffixes are not a rename)"""
    if base_name is not None and obj_or_bone.name == obj_or_bone.get(BLENDER_NAME):
        return base_name

    return plain_name(obj_or_bone.name)


def rigid(matrix):
    t, r, _ = bb.split_matrix(matrix)

    return Matrix.Translation(t) @ r.to_4x4()


def kept(value, base, tolerance):
    """value, or base when value is within tolerance of it, so what was not changed is written exactly as it was read"""
    if base is not None and bb.close(value, base, tolerance):
        return base

    return value


def kept_vector(values, base, tolerance):
    if isinstance(base, (list, tuple)) and len(base) == len(values) and all(abs(float(a) - float(b)) <= tolerance for a, b in zip(values, base)):
        return list(base)

    return bb.tidy_list(values)


def rotation_of(r3, base_rotation, kind=None):
    """The Blockbench rotation of a rotation matrix: the one read in when the turn is the same, else the euler closest to it"""
    base_rotation = list(base_rotation) if isinstance(base_rotation, (list, tuple)) and len(base_rotation) == 3 else [0, 0, 0]

    if matrices_close(r3, bb.rotation_matrix(base_rotation, kind)):
        return base_rotation

    return bb.tidy_list(bb.euler_degrees(r3, base_rotation, kind), 4)


def one_axis(rotation):
    return sum(1 for a in rotation if abs(float(a)) > 1e-4) <= 1


def matrices_close(a, b, tolerance=ROTATION_TOLERANCE):
    return all(abs(a[i][j] - b[i][j]) <= tolerance for i in range(3) for j in range(3))


# ---------------------------------------------------------------------------------------------------------------------------------------------
# What Blender holds
# ---------------------------------------------------------------------------------------------------------------------------------------------

class Scene:
    """The model's objects in Blender, by what they are to the model"""

    def __init__(self, root):
        self.root = root
        self.inverse = root.matrix_world.inverted()
        self.objects = []
        self.collections = set()

        def gather(coll):
            if coll not in self.collections:
                self.collections.add(coll)

                for child in coll.children:
                    gather(child)

        # the model's collection and its parts' collections (cubes, meshes, rig)
        for coll in root.users_collection:
            gather(coll)

        seen = set()

        def walk(obj):
            for child in obj.children:
                if child.name in seen:
                    continue

                seen.add(child.name)
                self.objects.append(child)
                walk(child)

        walk(root)

        # parts added at the top of the model's collection, outside the root
        for coll in self.collections:
            for obj in coll.objects:
                if obj is root or obj.name in seen or obj.parent is not None or obj.get(ROOT):
                    continue

                if obj.type in ('MESH', 'EMPTY', 'ARMATURE'):
                    seen.add(obj.name)
                    self.objects.append(obj)
                    walk(obj)

    def world(self, obj):
        """The object's matrix in the model (Blockbench's axes, Blender units)"""
        return self.inverse @ obj.matrix_world


def object_kind(obj):
    kind = obj.get(KIND)

    if kind:
        return kind

    return {'MESH': 'mesh', 'EMPTY': 'group', 'ARMATURE': 'armature'}.get(obj.type)


class Derived:
    """Everything the model's parts are in Blender, in Blockbench's terms, keyed by uuid"""

    def __init__(self):
        self.nodes = {}          # uuid -> dict: kind, parent, fields (what Blender says of the node), new (the node's data when Blender made it)
        self.converted = {}      # cube uuid -> the mesh uuid it became
        self.images = {}         # texture uuid (or a new one) -> (image, bytes or None, hash)
        self.new_textures = []   # uuids of textures Blender added
        self.weights = {}        # bone uuid -> {mesh prefix: {key: weight}}
        self.weighed_meshes = set()  # the uuid prefixes of the meshes Blender sent: their weights are Blender's
        self.structural = False  # whether anything was made that Blender must be told of (new uuids, new keys)
        self.order = {}          # parent uuid ('' for the model's top) -> its children's uuids, in the order the artist put them in Blender

    def add(self, uuid, kind, parent, fields, new=None, order=None):
        if uuid in self.nodes:
            raise KeyError(uuid)

        self.nodes[uuid] = {'kind': kind, 'parent': parent, 'fields': fields, 'new': new, 'order': order}


class Deriver:
    def __init__(self, context, root, snapshot, report):
        self.context = context
        self.root = root
        self.report = report
        self.base = snapshot['doc']
        self.cube_list = snapshot['cubes']
        self.tree = Tree(self.base)
        self.scene = Scene(root)
        self.out = Derived()

        try:
            self.out.order = json.loads(root.get(OUTLINER_ORDER) or '{}')
        except ValueError:
            self.out.order = {}
        self.frames = {}         # node uuid -> its Blockbench frame in the model (Blender units)
        self.origins = {}        # group uuid -> its absolute origin (Blockbench units), as sent
        self.object_uuid = {}    # object name -> the uuid it is sent as
        self.bone_uuid = {}      # (armature object name, bone name) -> uuid
        self.textures = {}       # material name -> texture uuid or None
        self.taken = set(self.tree.nodes) | set(self.tree.elements) | set(self.tree.groups)

    # -- ids ------------------------------------------------------------------------------------------------------------------------------------

    def claim(self, uuid):
        """The uuid a part is sent as: its own, or a new one when it has none or another part already took it (a duplicate made in Blender)"""
        if uuid and uuid in self.tree.nodes and uuid not in self.out.nodes and uuid not in self.claimed:
            self.claimed.add(uuid)
            return uuid, False

        # a part made in Blender that was given its uuid there (so the outliner's order can name it) keeps it
        if uuid and uuid not in self.taken and uuid not in self.claimed and uuid not in self.out.nodes:
            self.claimed.add(uuid)
            self.out.structural = True
            return uuid, True

        fresh = new_uuid()
        self.claimed.add(fresh)
        self.out.structural = True

        return fresh, True

    # -- frames ---------------------------------------------------------------------------------------------------------------------------------

    def parent_of(self, obj):
        """The uuid of the node an object sits in, in the model: a bone, a group, an armature, or None for the model's top"""
        p = obj.parent

        if p is None or p is self.root:
            return None

        if p.type == 'ARMATURE':
            arm = self.object_uuid.get(p.name)
            bone_name = obj.parent_bone if obj.parent_type == 'BONE' else None

            if bone_name and (p.name, bone_name) in self.bone_uuid:
                return self.bone_uuid[(p.name, bone_name)]

            if object_kind(p) == 'rig':
                # on the rig but on no bone of it: in what the rig is in
                return self.parent_of(p)

            on = obj.get(BONE)

            if on and any(u == on for (a, _), u in self.bone_uuid.items() if a == p.name):
                return on

            return arm

        # a mesh or a cube object holds nothing in Blockbench: what is under it goes in what it is in
        if object_kind(p) in ('mesh', 'cubes', 'other') or p.type not in ('EMPTY', 'ARMATURE'):
            return self.parent_of(p)

        return self.object_uuid.get(p.name)

    def frame_of(self, uuid):
        return self.frames.get(uuid, Matrix.Identity(4)) if uuid is not None else Matrix.Identity(4)

    def kind_of(self, uuid):
        node = self.out.nodes.get(uuid)

        return node['kind'] if node else None

    def absolute(self, parent, local_translation):
        """A child's origin as Blockbench saves it: in a group, the group's origin plus the offset; anywhere else, the offset itself"""
        p = Vector(local_translation) / bb.UNIT

        if parent is not None and self.kind_of(parent) == 'group':
            p = p + Vector(self.origins[parent])

        return p

    def parent_origin(self, parent):
        if parent is not None and self.kind_of(parent) == 'group':
            return Vector(self.origins[parent])

        return Vector((0, 0, 0))

    # -- the walk -------------------------------------------------------------------------------------------------------------------------------

    def run(self):
        self.claimed = set()
        objects = self.scene.objects
        # parents first, so each node's frame is known before its children's; of an original and its copies, the original first
        ordered = sorted(objects, key=lambda o: (depth(o), o.name != o.get(BLENDER_NAME)))

        # uuids first: objects that are nodes (cube objects are not)
        for obj in ordered:
            kind = object_kind(obj)

            if kind in (None, 'cubes'):
                continue

            if kind == 'rig' and obj.type == 'ARMATURE':
                # the groups, as bones: each bone is a group
                for bone in sorted(obj.data.bones, key=lambda b: b.name != b.get(BLENDER_NAME)):
                    buuid, _ = self.claim(bone.get(UUID))
                    self.bone_uuid[(obj.name, bone.name)] = buuid

                continue

            if obj.type not in ('MESH', 'EMPTY', 'ARMATURE'):
                continue

            # a copy made in Blender (Shift+D) carries its original's uuid: the copy gets a new one
            uuid, _ = self.claim(obj.get(UUID))
            self.object_uuid[obj.name] = uuid

            if obj.type == 'ARMATURE':
                for bone in sorted(obj.data.bones, key=lambda b: b.name != b.get(BLENDER_NAME)):
                    buuid, _ = self.claim(bone.get(UUID))
                    self.bone_uuid[(obj.name, bone.name)] = buuid

        for obj in ordered:
            kind = object_kind(obj)

            if obj.type == 'MESH' and kind == 'cubes':
                continue

            if obj.type == 'ARMATURE' and kind == 'rig':
                self.derive_rig(obj)
                continue

            if obj.name not in self.object_uuid:
                if obj.type not in ('MESH', 'EMPTY', 'ARMATURE'):
                    self.report.warn(f"{obj.name}: a {obj.type.lower()} is not part of a Blockbench model, so it was not sent")
                continue

            uuid = self.object_uuid[obj.name]
            parent = self.parent_of(obj)

            if obj.type == 'EMPTY':
                self.derive_empty(obj, uuid, parent, kind)
            elif obj.type == 'ARMATURE':
                self.derive_armature(obj, uuid, parent)
            elif obj.type == 'MESH':
                self.derive_mesh(obj, uuid, parent)

        for obj in ordered:
            if obj.type == 'MESH' and object_kind(obj) == 'cubes':
                self.derive_cubes(obj, self.parent_of(obj))

        return self.out

    # -- groups and other empties ---------------------------------------------------------------------------------------------------------------

    def derive_empty(self, obj, uuid, parent, kind):
        base = self.tree.data(uuid) if uuid in self.tree.nodes else None
        base_kind = self.tree.kind(uuid) if base is not None else 'group'
        frame = rigid(self.scene.world(obj))
        self.frames[uuid] = frame

        if base_kind != 'group':
            # a locator, a null object or a type this add-on does not know: written back as it was, only its place in the model can change
            self.out.add(uuid, base_kind, parent, {}, None if base is not None else None)
            return

        self.derive_group(uuid, parent, frame, obj, base)

    def derive_rig(self, rig):
        """The groups, from the rig's bones as they are posed (posing a bone is moving the group, and everything in it, as in Blockbench)"""
        world = self.scene.world(rig)
        top = self.parent_of(rig)

        for bone in sorted(rig.data.bones, key=lambda b: len(b.parent_recursive)):
            uuid = self.bone_uuid[(rig.name, bone.name)]
            parent = self.bone_uuid[(rig.name, bone.parent.name)] if bone.parent else top
            pose = rig.pose.bones.get(bone.name)
            frame = rigid(world @ (pose.matrix if pose is not None else bone.matrix_local))
            self.frames[uuid] = frame
            base = self.tree.data(uuid) if self.tree.kind(uuid) == 'group' else None
            self.derive_group(uuid, parent, frame, bone, base)

    def derive_group(self, uuid, parent, frame, named, base):
        local = self.frame_of(parent).inverted() @ frame
        t, r, _ = bb.split_matrix(local)
        origin = self.absolute(parent, t)
        base_origin = base.get('origin') if base else None
        origin = kept_vector(origin, base_origin, POSITION_TOLERANCE)
        self.origins[uuid] = origin
        rotation = rotation_of(r, base.get('rotation') if base else None)
        fields = {'name': name_of(named, base.get('name') if base else None), 'origin': origin, 'rotation': rotation}

        if base is None:
            new = {'name': fields['name'], 'origin': origin, 'rotation': rotation, 'color': 0, 'uuid': uuid, 'export': True, 'mirror_uv': False,
                   'isOpen': False, 'locked': False, 'visibility': True, 'autouv': 0, 'children': []}
            self.out.add(uuid, 'group', parent, fields, new)
            self.report.count('groups added')
        else:
            self.out.add(uuid, 'group', parent, fields)

    # -- armatures ------------------------------------------------------------------------------------------------------------------------------

    def derive_armature(self, obj, uuid, parent):
        base = self.tree.data(uuid) if self.tree.kind(uuid) == 'armature' else None
        # Blockbench cannot move an armature: it sits where its parent is, and moving it in Blender moves its bones instead
        frame = self.frame_of(parent)
        self.frames[uuid] = frame
        world = self.scene.world(obj)
        fields = {'name': name_of(obj, base.get('name') if base else None)}

        if base is None:
            new = {'name': fields['name'], 'type': 'armature', 'uuid': uuid, 'children': [], 'export': True, 'locked': False, 'isOpen': True,
                   'visibility': True}
            self.out.add(uuid, 'armature', parent, fields, new)
            self.report.count('armatures added')
        else:
            self.out.add(uuid, 'armature', parent, fields)

        bones = list(obj.data.bones)
        bones.sort(key=lambda b: len(b.parent_recursive))

        for bone in bones:
            buuid = self.bone_uuid[(obj.name, bone.name)]
            bparent = self.bone_uuid[(obj.name, bone.parent.name)] if bone.parent else uuid
            bframe = rigid(world @ bone.matrix_local)
            self.frames[buuid] = bframe
            base_bone = self.tree.data(buuid) if self.tree.kind(buuid) == 'armature_bone' else None
            local = self.frame_of(bparent).inverted() @ bframe
            t, r, _ = bb.split_matrix(local)
            origin = kept_vector(Vector(t) / bb.UNIT, base_bone.get('origin') if base_bone else None, POSITION_TOLERANCE)
            rotation = rotation_of(r, base_bone.get('rotation') if base_bone else None)
            length = kept(bb.tidy(bone.length / bb.UNIT), base_bone.get('length') if base_bone else None, POSITION_TOLERANCE)
            fields = {'name': name_of(bone, base_bone.get('name') if base_bone else None), 'origin': origin, 'rotation': rotation, 'length': length}

            if base_bone is None:
                new = {'name': fields['name'], 'type': 'armature_bone', 'uuid': buuid, 'children': [], 'export': True, 'locked': False,
                       'isOpen': True, 'origin': origin, 'rotation': rotation, 'length': length, 'width': 0.1, 'connected': False, 'color': 0,
                       'vertex_weights': {}}
                self.out.add(buuid, 'armature_bone', bparent, fields, new)
                self.report.count('bones added')
            else:
                self.out.add(buuid, 'armature_bone', bparent, fields)

    # -- textures -------------------------------------------------------------------------------------------------------------------------------

    def texture_of_material(self, mat):
        """The uuid of the texture a material draws (None for none), its image noted for sending; a new image becomes a new texture"""
        if mat is None:
            return None

        if mat.name in self.textures:
            return self.textures[mat.name]

        image = None

        if mat.node_tree is not None:
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image is not None:
                    image = node.image
                    break

        if image is None:
            self.textures[mat.name] = None
            return None

        tex = image.get(TEXTURE) or mat.get(TEXTURE) or None
        known = {t.get('uuid') for t in self.base.get('textures') or []}

        if not tex or tex not in known:
            tex = image.get('strut_new_texture') or new_uuid()
            image['strut_new_texture'] = tex

            if tex not in self.out.new_textures:
                self.out.new_textures.append(tex)
                self.out.structural = True

        if tex not in self.out.images:
            self.out.images[tex] = image_state(image)

        self.textures[mat.name] = tex

        return tex

    def uv_size_of(self, tex):
        textures = self.base.get('textures') or []

        for i, t in enumerate(textures):
            if t.get('uuid') == tex:
                return uv_size(self.base, textures, i)

        return uv_size(self.base, textures, None)

    def face_texture(self, obj, mesh, polygon):
        slots = obj.material_slots

        if polygon.material_index < len(slots):
            return self.texture_of_material(slots[polygon.material_index].material)

        return None

    # -- meshes ---------------------------------------------------------------------------------------------------------------------------------

    def evaluated(self, obj):
        """The object's mesh as it is drawn, its modifiers applied but for the armature (the rest pose is what is sent)"""
        if not any(m.type != 'ARMATURE' and m.show_viewport for m in obj.modifiers):
            return obj.data, None

        hidden = [m for m in obj.modifiers if m.type == 'ARMATURE' and m.show_viewport]

        for m in hidden:
            m.show_viewport = False

        try:
            depsgraph = self.context.evaluated_depsgraph_get()
            depsgraph.update()
            ev = obj.evaluated_get(depsgraph)
            mesh = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=depsgraph)
        finally:
            for m in hidden:
                m.show_viewport = True

        self.report.warn(f"{obj.name}: its modifiers were applied in what was sent")

        return mesh, mesh

    def derive_mesh(self, obj, uuid, parent):
        base = self.tree.data(uuid) if self.tree.kind(uuid) == 'mesh' else None
        mesh, temp = self.evaluated(obj)

        try:
            self._derive_mesh(obj, mesh, uuid, parent, base)
        finally:
            if temp is not None:
                bpy.data.meshes.remove(temp)

    def _derive_mesh(self, obj, mesh, uuid, parent, base):
        world = self.scene.world(obj)
        frame = rigid(world)
        parent_frame = self.frame_of(parent)
        local = parent_frame.inverted() @ frame
        t, r, _ = bb.split_matrix(local)
        origin = kept_vector(self.absolute(parent, t), base.get('origin') if base else None, POSITION_TOLERANCE)
        base_rotation = base.get('rotation') if base else None

        if base is not None and not obj.get(MESH_ORDER) and matrices_close(r, bb.rotation_matrix(base_rotation or [0, 0, 0])):
            # placed by an older add-on, which turned a mesh as a cube: still as it was read, so it is kept as it was
            rotation = list(base_rotation or [0, 0, 0])
        else:
            rotation = rotation_of(r, base_rotation, 'mesh')

            if rotation != base_rotation and not one_axis(rotation):
                # a new turn about more than one axis is put into the vertices: Blockbench turns a mesh in an order of its own (see bb), and
                # a mesh not turned at all is placed the same by everything that reads the model
                rotation = [0, 0, 0]
                frame = parent_frame @ Matrix.Translation(t)

        self.frames[uuid] = frame
        # vertices in the mesh's own frame, whatever scale the object carries
        to_mesh = frame.inverted() @ world

        base_vertices = (base or {}).get('vertices') or {}
        base_faces = (base or {}).get('faces') or {}
        vkeys = json.loads(obj.get(VKEYS) or '[]')
        fkeys = json.loads(obj.get(FKEYS) or '[]')
        vattr = mesh.attributes.get(ATTR_VKEY)
        fattr = mesh.attributes.get(ATTR_FKEY)
        vvalues = [0] * len(mesh.vertices)
        fvalues = [0] * len(mesh.polygons)

        if vattr is not None and vattr.domain == 'POINT' and vattr.data_type == 'INT':
            vattr.data.foreach_get('value', vvalues)

        if fattr is not None and fattr.domain == 'FACE' and fattr.data_type == 'INT':
            fattr.data.foreach_get('value', fvalues)

        taken = set(base_vertices)
        used = set()
        keys = []

        for i, v in enumerate(mesh.vertices):
            n = vvalues[i]
            key = vkeys[n - 1] if 0 < n <= len(vkeys) else None

            if key is None or key in used:
                key = new_key(taken | used, 4)
                self.out.structural = True

            used.add(key)
            keys.append(key)

        vertices = {}

        for i, v in enumerate(mesh.vertices):
            p = (to_mesh @ v.co) / bb.UNIT
            vertices[keys[i]] = kept_vector(p, base_vertices.get(keys[i]), POSITION_TOLERANCE)

        uv_layer = mesh.uv_layers.get(UV_LAYER) or (mesh.uv_layers.active if mesh.uv_layers else None)
        uvs = uv_layer.uv if uv_layer is not None else None
        faces = {}
        ftaken = set(base_faces)
        fused = set()

        for pi, polygon in enumerate(mesh.polygons):
            n = fvalues[pi]
            fkey = fkeys[n - 1] if 0 < n <= len(fkeys) else None

            if fkey is None or fkey in fused:
                fkey = new_key(ftaken | fused)
                self.out.structural = True

            fused.add(fkey)
            loops = list(polygon.loop_indices)
            tex = self.face_texture(obj, mesh, polygon)
            w, h = self.uv_size_of(tex)
            corner_keys = [keys[mesh.loops[li].vertex_index] for li in loops]
            corner_uvs = [(uvs[li].vector[0] * w, (1.0 - uvs[li].vector[1]) * h) if uvs is not None else (0.0, 0.0) for li in loops]

            # Blockbench's faces have three or four corners: a larger one is cut into a fan of triangles
            pieces = [list(range(len(loops)))] if len(loops) <= 4 else [[0, i, i + 1] for i in range(1, len(loops) - 1)]

            if len(pieces) > 1:
                self.report.count('faces of more than four corners split')

            for k, piece in enumerate(pieces):
                key = fkey if k == 0 else new_key(ftaken | fused)
                fused.add(key)
                pkeys = [corner_keys[i] for i in piece]

                if len(set(pkeys)) != len(pkeys):
                    continue

                base_face = base_faces.get(key) if k == 0 else None
                order = face_order(pkeys, base_face, base_vertices)
                base_uv = (base_face or {}).get('uv') or {}
                face_uv = {}

                for i in piece:
                    face_uv[corner_keys[i]] = kept_vector(corner_uvs[i], base_uv.get(corner_keys[i]), UV_TOLERANCE)

                face = {'uv': {k2: face_uv[k2] for k2 in order}, 'vertices': order, 'texture': tex}
                faces[key] = face

        # Blockbench faces of fewer than three corners (no polygon in Blender) are kept while their vertices are
        for fkey, face in json.loads(obj.get(EXTRA) or '{}').items():
            if fkey not in faces and all(k in vertices for k in face.get('vertices') or []):
                face = dict(face)
                face['texture'] = texture_uuid(face.get('texture'), self.base)
                faces[fkey] = face

        fields = {'name': name_of(obj, base.get('name') if base else None), 'origin': origin, 'rotation': rotation, 'vertices': vertices,
                  'faces': faces}

        if base is None:
            new = {'name': fields['name'], 'color': 0, 'origin': origin, 'rotation': rotation, 'export': True, 'visibility': True, 'locked': False,
                   'render_order': 'default', 'allow_mirror_modeling': True, 'vertices': vertices, 'faces': faces, 'type': 'mesh', 'uuid': uuid,
                   'shading': 'flat' if mesh.polygons and not mesh.polygons[0].use_smooth else 'smooth'}
            self.out.add(uuid, 'mesh', parent, fields, new)
            self.report.count('meshes added')
        else:
            self.out.add(uuid, 'mesh', parent, fields)

        self.collect_weights(obj, mesh, uuid, keys)

    # -- weights --------------------------------------------------------------------------------------------------------------------------------

    def collect_weights(self, obj, mesh, uuid, keys):
        """The weights of the mesh's vertices on each bone of the armature its modifier follows, by the bone's vertex group"""
        self.out.weighed_meshes.add(uuid[:6])
        armatures = [m.object for m in obj.modifiers if m.type == 'ARMATURE' and m.object is not None]

        if not armatures:
            p = obj.parent

            while p is not None and p.type != 'ARMATURE':
                p = p.parent

            armatures = [p] if p is not None else [o for o in self.scene.objects if o.type == 'ARMATURE'][:1]

        if not armatures:
            return

        arm = armatures[0]
        by_group = {}

        for group in obj.vertex_groups:
            buuid = self.bone_uuid.get((arm.name, group.name))

            if buuid is not None:
                by_group[group.index] = buuid

        if not by_group:
            return

        prefix = uuid[:6]
        influences = 0

        for i, v in enumerate(mesh.vertices):
            n = 0

            for g in v.groups:
                buuid = by_group.get(g.group)

                if buuid is None or g.weight <= 0:
                    continue

                n += 1
                self.out.weights.setdefault(buuid, {}).setdefault(prefix, {})[f"{prefix}:{keys[i]}"] = bb.tidy(g.weight, 4)

            influences = max(influences, n)

        if influences > 4:
            self.report.warn(f"{obj.name}: some vertices are weighted to {influences} bones; Strut uses the four strongest")

    # -- cubes ----------------------------------------------------------------------------------------------------------------------------------

    def derive_cubes(self, obj, parent):
        mesh, temp = self.evaluated(obj)

        try:
            self._derive_cubes(obj, mesh, parent)
        finally:
            if temp is not None:
                bpy.data.meshes.remove(temp)

    def _derive_cubes(self, obj, mesh, parent):
        world = self.scene.world(obj)
        # corners in the parent's frame, in Blockbench's absolute numbers (a group's children are saved with the group's origin added)
        to_parent = self.frame_of(parent).inverted() @ world
        offset = self.parent_origin(parent)
        count = len(mesh.vertices)
        cube_ids = [0] * count
        corner_ids = [0] * count
        cattr = mesh.attributes.get(ATTR_CUBE)
        kattr = mesh.attributes.get(ATTR_CORNER)

        if cattr is not None and cattr.domain == 'POINT':
            cattr.data.foreach_get('value', cube_ids)

        if kattr is not None and kattr.domain == 'POINT':
            kattr.data.foreach_get('value', corner_ids)

        points = [(to_parent @ v.co) / bb.UNIT + offset for v in mesh.vertices]

        # each vertex to a cube: its tag says which, and a cube copied in Blender has its tags twice (the first of each corner is the original's)
        instance = [None] * count
        seen = {}

        for i in range(count):
            c = cube_ids[i]

            if not (0 < c <= len(self.cube_list)) or not (0 <= corner_ids[i] < 8):
                continue

            key = (c, corner_ids[i])
            k = seen.get(key, 0)
            seen[key] = k + 1
            instance[i] = (c, k)

        groups = {}

        for i, inst in enumerate(instance):
            if inst is not None:
                groups.setdefault(inst, {})[corner_ids[i]] = i

        polygons_of = {}
        loose = []

        for polygon in mesh.polygons:
            insts = {instance[v] for v in polygon.vertices}

            if len(insts) == 1 and None not in insts:
                polygons_of.setdefault(next(iter(insts)), []).append(polygon)
            else:
                loose.append(polygon)

        # a cube whose faces were joined to other geometry is no cube any more
        broken = set()

        for polygon in loose:
            for v in polygon.vertices:
                if instance[v] is not None:
                    broken.add(instance[v])

        uv_layer = mesh.uv_layers.get(UV_LAYER) or (mesh.uv_layers.active if mesh.uv_layers else None)
        as_mesh = []

        for inst, corners in sorted(groups.items()):
            c, k = inst
            base_uuid = self.cube_list[c - 1]
            base = self.tree.data(base_uuid) if self.tree.kind(base_uuid) == 'cube' else None

            if base is None:
                continue

            uuid, fresh = self.claim(base_uuid if k == 0 else None)
            polygons = polygons_of.get(inst, [])

            if inst in broken or len(corners) != 8:
                as_mesh.append((uuid, base, [i for i in corners.values()], polygons, 'its corners were joined to other geometry' if inst in broken else
                                'it lost corners'))
                continue

            result = self.fit_cube(base, [points[corners[n]] for n in range(8)])

            if result is None:
                as_mesh.append((uuid, base, list(corners.values()), polygons, 'it is no longer a box'))
                continue

            geometry = result
            faces = self.cube_faces(obj, mesh, uv_layer, base, polygons, corners)

            if faces is None:
                as_mesh.append((uuid, base, list(corners.values()), polygons, 'its UVs are no longer a rectangle on each side'))
                continue

            fields = dict(geometry)
            fields['faces'] = faces

            if base.get('box_uv') and not faces_match_box(base, faces):
                fields['box_uv'] = False

            if fresh:
                new = json.loads(json.dumps(base))
                new['uuid'] = uuid
                new.update(fields)
                new['faces'] = merge_cube_faces(base.get('faces') or {}, faces)
                self.out.add(uuid, 'cube', parent, fields, new, order=base_uuid)
                self.report.count('cubes copied')
            else:
                self.out.add(uuid, 'cube', parent, fields)

        for uuid, base, vertex_indices, polygons, why in as_mesh:
            mesh_uuid, _ = self.claim(None)
            new = self.mesh_from(obj, mesh, uv_layer, base, vertex_indices, polygons, points, mesh_uuid)
            self.out.add(mesh_uuid, 'mesh', parent, {}, new, order=uuid)

            if uuid in self.tree.nodes:
                self.out.converted[uuid] = mesh_uuid

            self.report.count('cubes turned into meshes')
            self.report.warn(f"Cube \"{base.get('name')}\" became a mesh: {why}")

        # geometry added to a cube object in Blender (not from any cube) becomes a mesh of its own
        free = [p for p in loose if all(instance[v] is None for v in p.vertices)]

        if free:
            mesh_uuid, _ = self.claim(None)
            vertex_indices = sorted({v for p in free for v in p.vertices})
            base = {'name': plain_name(obj.name) + ' mesh', 'color': 0, 'origin': [0, 0, 0]}
            new = self.mesh_from(obj, mesh, uv_layer, base, vertex_indices, free, points, mesh_uuid, origin=self.parent_origin(parent))
            self.out.add(mesh_uuid, 'mesh', parent, {}, new)
            self.report.count('meshes added')

    def fit_cube(self, base, q):
        """
        The cube's from, to, origin and rotation for its eight corners (by corner id, in the parent's absolute numbers), or None when they are no
        box. A cube only moved, turned or resized keeps its pivot where it was on the cube
        """
        lo0, hi0 = bb.cube_extent(base)
        origin0 = Vector(base.get('origin') or (0, 0, 0))
        rot0 = list(base.get('rotation') or [0, 0, 0])
        r0 = bb.rotation_matrix(rot0)
        corners0 = [origin0 + r0 @ p for p in bb.cube_corners(base)]

        if all((a - b).length <= POSITION_TOLERANCE for a, b in zip(q, corners0)):
            return {'from': base['from'], 'to': base['to'], 'origin': base.get('origin'), 'rotation': base.get('rotation')}

        size0 = hi0 - lo0
        axes = []

        for axis in range(3):
            bit = 1 << axis
            d = Vector((0, 0, 0))

            for c in range(8):
                if not c & bit:
                    d += q[c | bit] - q[c]

            axes.append(d / 4)

        lengths = [axes[i].length for i in range(3)]
        dirs = [None, None, None]

        for i in range(3):
            if abs(size0[i]) > 1e-6 and lengths[i] > 1e-6:
                dirs[i] = axes[i] / lengths[i] * (1 if size0[i] > 0 else -1)

        missing = [i for i in range(3) if dirs[i] is None]

        if len(missing) == 1:
            i = missing[0]
            a, b = dirs[(i + 1) % 3], dirs[(i + 2) % 3]
            dirs[i] = a.cross(b).normalized()
        elif len(missing) > 1:
            # a line or a point: only where it is can be read, not how it is turned
            known = [i for i in range(3) if dirs[i] is not None]
            r1 = r0.copy()

            if known:
                return None

            dirs = [Vector(r1.col[i]) for i in range(3)]

        r1 = Matrix((dirs[0], dirs[1], dirs[2])).transposed()
        _, r1, _ = bb.split_matrix(r1.to_4x4())

        if r1.determinant() < 0:
            return None

        size = Vector([(lengths[i] if dirs[i] is not None and abs(size0[i]) > 1e-6 else 0.0) * (1 if size0[i] >= 0 else -1) for i in range(3)])
        center = sum(q, Vector((0, 0, 0))) / 8

        for c in range(8):
            bits = bb.corner_bits(c)
            expect = center + r1 @ Vector([(bits[i] - 0.5) * size[i] for i in range(3)])

            if (expect - q[c]).length > BOX_TOLERANCE * max(1.0, size.length / 16):
                return None

        # the pivot goes where the cube took it
        center0 = origin0 + r0 @ ((lo0 + hi0) / 2 - origin0)
        pivot = center + r1 @ (r0.transposed() @ (origin0 - center0))
        rotation = rotation_of(r1, rot0)
        r1 = bb.rotation_matrix(rotation)
        unturned = pivot + r1.transposed() @ (center - pivot)
        lo = unturned - size / 2
        hi = unturned + size / 2
        f, t = bb.cube_from_extent(lo, hi, base)

        return {'from': kept_vector(f, base['from'], POSITION_TOLERANCE), 'to': kept_vector(t, base['to'], POSITION_TOLERANCE),
                'origin': kept_vector(pivot, base.get('origin'), POSITION_TOLERANCE), 'rotation': rotation}

    def cube_faces(self, obj, mesh, uv_layer, base, polygons, corners):
        """Each side's texture, UV rectangle and turn, read from the cube's polygons; None when a side's UVs are no rectangle"""
        by_corner = {i: n for n, i in corners.items()}
        sides = {frozenset(c): side for side, c in bb.SIDE_CORNERS.items()}
        base_faces = base.get('faces') or {}
        out = {}

        for polygon in polygons:
            ids = [by_corner[v] for v in polygon.vertices]
            side = sides.get(frozenset(ids))

            if side is None or len(ids) != 4 or side in out:
                return None

            tex = self.face_texture(obj, mesh, polygon)
            w, h = self.uv_size_of(tex)
            uv_at = {}

            for li in polygon.loop_indices:
                corner = by_corner[mesh.loops[li].vertex_index]
                u, v = uv_layer.uv[li].vector if uv_layer is not None else (0.0, 0.0)
                uv_at[corner] = (u * w, (1.0 - v) * h)

            uvs = [uv_at[c] for c in bb.SIDE_CORNERS[side]]
            base_face = base_faces.get(side) or {}
            prefer = int(base_face.get('rotation') or 0)
            found = bb.rect_from_corner_uvs(uvs, prefer, UV_TOLERANCE * max(w, h) / 16)

            if found is None:
                return None

            rect, rotation = found
            base_rect = bb.face_rect(base, side) if base_face else None
            out[side] = {'uv': kept_vector(rect, base_rect, UV_TOLERANCE), 'texture': tex, 'rotation': rotation}

        for side in bb.SIDES:
            if side not in out:
                # a side Blender has no polygon for is drawn by nothing
                out[side] = {'texture': None}

        return out

    def mesh_from(self, obj, mesh, uv_layer, base, vertex_indices, polygons, points, uuid, origin=None):
        """A Blockbench mesh of some of the cube object's geometry, in the cube's place, keeping its name and colour"""
        origin = Vector(origin if origin is not None else base.get('origin') or (0, 0, 0))
        taken = set()
        keys = {}
        vertices = {}

        for i in vertex_indices:
            keys[i] = new_key(taken, 4)
            vertices[keys[i]] = bb.tidy_list(points[i] - origin)

        faces = {}
        ftaken = set()

        for polygon in polygons:
            tex = self.face_texture(obj, mesh, polygon)
            w, h = self.uv_size_of(tex)
            loops = list(polygon.loop_indices)
            pieces = [list(range(len(loops)))] if len(loops) <= 4 else [[0, i, i + 1] for i in range(1, len(loops) - 1)]

            for piece in pieces:
                order = [keys[mesh.loops[loops[i]].vertex_index] for i in piece]

                if len(set(order)) != len(order):
                    continue

                uv = {}

                for i in piece:
                    u, v = uv_layer.uv[loops[i]].vector if uv_layer is not None else (0.0, 0.0)
                    uv[keys[mesh.loops[loops[i]].vertex_index]] = bb.tidy_list((u * w, (1.0 - v) * h))

                faces[new_key(ftaken)] = {'uv': uv, 'vertices': order, 'texture': tex}

        self.out.structural = True

        return {'name': base.get('name') or 'mesh', 'color': base.get('color', 0), 'origin': bb.tidy_list(origin), 'rotation': [0, 0, 0],
                'export': True, 'visibility': True, 'locked': False, 'render_order': 'default', 'allow_mirror_modeling': True,
                'vertices': vertices, 'faces': faces, 'type': 'mesh', 'uuid': uuid, 'shading': 'flat'}


def depth(obj):
    n = 0

    while obj.parent is not None:
        obj = obj.parent
        n += 1

    return n


def face_order(keys, base_face, base_vertices):
    """
    A face's corners in the order to save them: as Blockbench saved them when the face is the same polygon (so an unchanged face is written as it
    was), else Blender's walk round it, which Blockbench keeps (its sorting leaves a convex polygon's walk as it is)
    """
    if base_face:
        old = list(base_face.get('vertices') or [])

        if sorted(old) == sorted(keys) and all(k in base_vertices for k in old):
            walk = bb.sorted_face_vertices(old, base_vertices)
            n = len(walk)

            if n == len(keys):
                start = walk.index(keys[0])

                if all(walk[(start + i) % n] == keys[i] for i in range(n)):
                    return old

    return list(keys)


def texture_uuid(value, doc):
    textures = doc.get('textures') or []
    i = texture_index(value, textures)

    return textures[i].get('uuid') if i is not None else None


def faces_match_box(base, faces):
    try:
        rects = bb.box_uv_rects(base)
    except (KeyError, TypeError):
        return False

    for side, face in faces.items():
        if face.get('texture') is None:
            continue

        if not bb.close(face.get('uv'), rects[side], UV_TOLERANCE) or face.get('rotation'):
            return False

    return True


def merge_cube_faces(base_faces, faces):
    out = {}

    for side in bb.SIDES:
        face = dict(base_faces.get(side) or {'uv': [0, 0, 0, 0]})
        derived = faces.get(side) or {}

        for k, v in derived.items():
            face[k] = v

        if not face.get('rotation'):
            face.pop('rotation', None)

        out[side] = face

    return out


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------------------------------------------------------------------------

def image_state(image):
    """The image as a PNG file and its hash; an image painted in Blender is packed first, which is what writes the paint into it"""
    try:
        if image.is_dirty or image.packed_file is None:
            image.pack()
    except RuntimeError:
        return image, None, image.get(HASH, '')

    data = bytes(image.packed_file.data) if image.packed_file is not None else None

    if data is None:
        return image, None, image.get(HASH, '')

    return image, data, hashlib.sha1(data).hexdigest()


def data_uri(data):
    return 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')


# ---------------------------------------------------------------------------------------------------------------------------------------------
# The merge
# ---------------------------------------------------------------------------------------------------------------------------------------------

def normalise_faces(faces, doc):
    """Faces with their textures as uuids, so faces of two versions of the file compare whatever the textures' order"""
    out = {}

    for k, face in (faces or {}).items():
        face = dict(face)
        face['texture'] = texture_uuid(face.get('texture'), doc)
        out[k] = face

    return out


def same(a, b, tolerance=POSITION_TOLERANCE):
    return bb.close(a, b, tolerance)


def merge(base, disk, derived, report):
    """disk, patched with what Blender changed against base; returns the new document"""
    base_tree = Tree(base)
    disk_tree = Tree(disk)
    doc = json.loads(json.dumps(disk))
    tree = Tree(doc)
    textures = doc.setdefault('textures', [])

    # textures: changed images are written in, new ones added; none is ever removed
    for tex, (image, data, digest) in derived.images.items():
        current = next((t for t in textures if t.get('uuid') == tex), None)
        base_tex = next((t for t in base.get('textures') or [] if t.get('uuid') == tex), None)

        if data is None:
            continue

        if current is None:
            if tex in derived.new_textures:
                res = doc.get('resolution') or {}
                current = {'name': plain_name(image.name), 'width': image.size[0], 'height': image.size[1],
                           'uv_width': res.get('width', 16), 'uv_height': res.get('height', 16), 'uuid': tex, 'source': data_uri(data),
                           'render_mode': 'default', 'render_sides': 'auto', 'internal': True, 'saved': True}
                textures.append(current)
                report.count('textures added')

            continue

        if base_tex is not None and base_tex.get('strut_source_hash') == digest:
            continue

        current['source'] = data_uri(data)
        current['width'], current['height'] = image.size[0], image.size[1]
        current['internal'] = True
        current['saved'] = True
        report.count('textures repainted')

    index_of = {t.get('uuid'): i for i, t in enumerate(textures)}

    def to_index(face):
        face = dict(face)

        if 'texture' in face:
            face['texture'] = index_of.get(face['texture']) if face['texture'] is not None else None

        return face

    changed = 0
    final_parent = {}
    added = []
    removed = set()

    # what Blender deleted is deleted
    for uuid in base_tree.nodes:
        if uuid not in derived.nodes and uuid in tree.nodes:
            removed.add(uuid)

    for uuid in derived.converted:
        removed.add(uuid)

    for uuid, node in derived.nodes.items():
        kind = node['kind']

        if uuid not in base_tree.nodes:
            if node['new'] is not None:
                data = json.loads(json.dumps(node['new']))

                if 'faces' in data:
                    data['faces'] = {k: to_index(f) for k, f in data['faces'].items()}

                added.append((uuid, kind, data, node['parent'], node['order']))

            continue

        if uuid not in tree.nodes:
            # deleted in Blockbench since: it stays deleted
            report.warn(f"\"{base_tree.data(uuid).get('name')}\" was deleted in Blockbench, so Blender's changes to it were not sent")
            continue

        data = tree.data(uuid)
        b = base_tree.data(uuid)
        touched = False

        for field, value in node['fields'].items():
            if field == 'faces' and kind == 'cube':
                base_faces = normalise_faces(b.get('faces'), base)
                disk_faces = data.setdefault('faces', {})

                for side, face in value.items():
                    bf = base_faces.get(side) or {}
                    df = disk_faces.setdefault(side, {'uv': [0, 0, 0, 0]})

                    for k in ('texture', 'uv', 'rotation'):
                        if k not in face:
                            continue

                        new = face[k]
                        old = bf.get(k, 0 if k == 'rotation' else None)

                        if k == 'rotation':
                            new = int(new or 0)
                            old = int(old or 0)

                        if not same(new, old, UV_TOLERANCE):
                            if k == 'texture':
                                df['texture'] = index_of.get(new) if new is not None else None
                            elif k == 'rotation':
                                if new:
                                    df['rotation'] = new
                                else:
                                    df.pop('rotation', None)
                            else:
                                df[k] = new

                            touched = True

                continue

            if field == 'faces':
                if not same(value, normalise_faces(b.get('faces'), base), UV_TOLERANCE):
                    data['faces'] = {k: to_index(f) for k, f in value.items()}
                    touched = True

                continue

            if field in ('origin', 'from', 'to') and isinstance(value, list) and isinstance(b.get(field), list) and isinstance(data.get(field), list)                     and len(value) == len(b[field]) == len(data[field]):
                # a position is merged axis by axis: moving a group here moves its children along one axis, which must not undo what
                # Blockbench did to them along another
                merged = [v if not same(v, o) else d for v, o, d in zip(value, b[field], data[field])]

                if merged != data[field]:
                    data[field] = merged
                    touched = True

                continue

            if not same(value, b.get(field)):
                data[field] = value
                touched = True

        if touched:
            changed += 1

        final_parent[uuid] = node['parent'] if node['parent'] != base_tree.parent(uuid) else tree.parent(uuid)

    # weights: per bone, per mesh, what Blender says of the meshes it has (the weights of meshes Blender does not have are kept)
    for uuid in list(derived.nodes):
        if derived.nodes[uuid]['kind'] != 'armature_bone':
            continue

        node_data = tree.data(uuid) if uuid in tree.nodes else next((d for u, _, d, _, _ in added if u == uuid), None)

        if node_data is None:
            continue

        mine = derived.weights.get(uuid, {})
        base_w = (base_tree.data(uuid) or {}).get('vertex_weights') or {} if uuid in base_tree.nodes else {}
        disk_w = node_data.get('vertex_weights') or {}
        out = dict(disk_w)
        touched = False

        for prefix in derived.weighed_meshes:
            new = mine.get(prefix, {})
            old = {k: v for k, v in base_w.items() if k.startswith(prefix + ':')}

            if same(new, old, 1e-3):
                continue

            for k in [k for k in out if k.startswith(prefix + ':')]:
                del out[k]

            out.update(new)
            touched = True

        if touched:
            node_data['vertex_weights'] = out
            changed += 1
            report.count('bones reweighted')

    if changed:
        report.count('parts changed', changed)

    rebuild(doc, tree, disk_tree, final_parent, added, removed, derived.converted, report, derived.order)

    return doc


def rebuild(doc, tree, disk_tree, final_parent, added, removed, converted, report, artist_order=None):
    """The document's elements, groups and outliner from each node's final parent, the disk's order kept where it can be"""
    kinds = {u: tree.kind(u) for u in tree.nodes}
    data = {u: tree.data(u) for u in tree.nodes}
    parent = {u: tree.parent(u) for u in tree.nodes}
    open_state = {}

    def note(entries):
        for e in entries or []:
            if isinstance(e, dict) and 'uuid' in e:
                open_state[e['uuid']] = e.get('isOpen', False)
                note(e.get('children'))

    note(doc.get('outliner'))
    parent.update(final_parent)

    for uuid, kind, d, p, order in added:
        kinds[uuid] = kind
        data[uuid] = d
        parent[uuid] = p

    # what was removed takes nothing with it: what is still in it moves up to where it was
    def up(p):
        while p is not None and p in removed:
            p = parent.get(p)

        return p if p in kinds else None

    for u in list(kinds):
        if u in removed:
            continue

        parent[u] = up(parent.get(u))

    alive = [u for u in tree.order if u not in removed] + [u for u, *_ in added]
    children = {}
    replaced = {old: new for old, new in converted.items()}
    after = {u: order for u, _, _, _, order in added if order}

    for u in alive:
        children.setdefault(parent[u], [])

    # the disk's order first, then what moved in or was added, each added copy beside what it was copied from
    for p in [None] + alive:
        if p in removed:
            continue

        ordered = []

        # the order the artist put them in, in Blender, first
        for u in (artist_order or {}).get(p or '', []):
            u = replaced.get(u, u)

            if u in kinds and u not in removed and parent.get(u) == p and u not in ordered:
                ordered.append(u)

        for u in disk_tree.children.get(p, []):
            u = replaced.get(u, u)

            if u in kinds and u not in removed and parent.get(u) == p and u not in ordered:
                ordered.append(u)

        for u in alive:
            if parent.get(u) == p and u not in ordered:
                anchor = after.get(u)

                if anchor in ordered:
                    ordered.insert(ordered.index(anchor) + 1, u)
                else:
                    ordered.append(u)

        if ordered:
            children[p] = ordered

    has_groups = 'groups' in doc
    holders = {'armature', 'armature_bone'}

    def entry(u):
        kind = kinds[u]
        kids = children.get(u, [])

        if kind == 'group':
            if has_groups:
                return {'uuid': u, 'isOpen': open_state.get(u, False), 'children': [entry(c) for c in kids]}

            node = dict(data[u])
            node['children'] = [entry(c) for c in kids]

            return node

        if kind in holders:
            data[u]['children'] = list(kids)

            return {'uuid': u, 'isOpen': open_state.get(u, True), 'children': [entry(c) for c in kids]}

        return u

    doc['outliner'] = [entry(u) for u in children.get(None, [])]
    elements = []
    seen = set()

    for e in doc.get('elements') or []:
        u = e.get('uuid')

        if u in removed or u in seen:
            continue

        seen.add(u)
        elements.append(data.get(u, e))

    for u, kind, d, _, _ in added:
        if kind != 'group':
            elements.append(d)

    doc['elements'] = elements

    if has_groups:
        groups = [g for g in doc.get('groups') or [] if g.get('uuid') not in removed]

        for u, kind, d, _, _ in added:
            if kind == 'group':
                groups.append(d)

        doc['groups'] = groups

    if removed:
        report.count('parts deleted', len(removed) - len(converted))


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------------------------------------------------------------------------

def owned(doc):
    """What of a document Blender shows, to tell whether Blockbench changed any of it since it was read"""
    return {'elements': doc.get('elements'), 'groups': doc.get('groups'), 'outliner': doc.get('outliner'),
            'textures': [{k: v for k, v in t.items() if k not in ('source', 'strut_source_hash', 'saved')} for t in doc.get('textures') or []]}


def texture_hashes(doc):
    out = {}

    for t in doc.get('textures') or []:
        source = t.get('source') or ''

        if source.startswith('data:') and ',' in source:
            try:
                out[t.get('uuid')] = hashlib.sha1(base64.b64decode(source.split(',', 1)[1])).hexdigest()
            except ValueError:
                pass
        elif 'strut_source_hash' in t:
            out[t.get('uuid')] = t['strut_source_hash']

    return out


def write_document(path, doc):
    """Writes the model as Blockbench does (compact JSON), keeping the file before as a .bak beside it"""
    if os.path.isfile(path):
        shutil.copy2(path, path + '.bak')

    text = json.dumps(doc, separators=(',', ':'), ensure_ascii=False)
    tmp = path + '.strut-tmp'

    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(text)

    os.replace(tmp, path)


def send(context, root, dry_run=False):
    """
    Sends the model under root into its .bbmodel

    :return: (report, needs_reload): whether Blender must read the file again to be in step (new parts it must tag, or Blockbench's own changes
        merged in)
    """
    report = Report()

    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')

    # world matrices are only brought up to date by an update of the scene
    context.view_layer.update()

    path = root.get(PATH)

    if not path or not os.path.isfile(path):
        raise FileNotFoundError(f"The model's file is gone: {path}")

    snapshot = load_snapshot(root.get(SNAPSHOT))

    if snapshot is None:
        raise ValueError("This model's snapshot is missing; open the model again from its file")

    disk = read_document(path)
    derived = Deriver(context, root, snapshot, report).run()
    base = snapshot['doc']
    doc = merge(base, disk, derived, report)
    base_hashes = texture_hashes(base)
    disk_hashes = texture_hashes(disk)
    blockbench_changed = not same(owned(disk), owned(base), 1e-6) or base_hashes != disk_hashes
    changed = not same(owned(doc), owned(disk), 1e-9) or texture_hashes(doc) != disk_hashes

    if dry_run:
        return report, doc

    if changed:
        write_document(path, doc)
        # the file's time right after this write: Blockbench tells Blender's saves from its own by it
        root['strut_sent_mtime'] = os.path.getmtime(path)

    new_snapshot = snapshot_of(doc, snapshot['cubes'])
    store_snapshot(None, new_snapshot, bpy.data.texts[root[SNAPSHOT]])

    for tex, (image, data, digest) in derived.images.items():
        if data is not None:
            image[HASH] = digest
            image[TEXTURE] = tex

    root['strut_sent_at'] = time.time()

    # the order is in the file now
    if OUTLINER_ORDER in root:
        del root[OUTLINER_ORDER]

    return report, (changed and (derived.structural or bool(derived.converted))) or blockbench_changed
