"""
What a Blockbench model means, in Blockbench's own terms: where each node sits, how a cube's corners and faces are laid out, how its UVs are read,
and how a mesh face's corners are put in order. Everything here mirrors Blockbench 5's own code (its preview controllers), so a model is placed in
Blender exactly where Blockbench draws it, and what Blender hands back is read the same way.

Units and axes: one Blockbench unit (a pixel) is 1/16 of a Blender metre, so a block is a metre. Blockbench is Y up with its models facing -Z;
the model's root object turns that to Blender's Z up, facing -Y. Inside the root everything is in Blockbench's axes, so the numbers an artist sees
on a node are Blockbench's own, scaled.
"""

import math

from mathutils import Euler, Matrix, Vector

UNIT = 1.0 / 16.0

# Blockbench (Y up, facing -Z) to Blender (Z up, facing -Y): a quarter turn about X, then a half turn about Z
ROOT_MATRIX = Matrix.Rotation(math.pi, 4, 'Z') @ Matrix.Rotation(math.pi / 2, 4, 'X')

# The node types whose children keep absolute positions (Blockbench's "use_absolute_position"): a child of one of these is placed at its
# origin minus the parent's origin; a child of anything else (an armature, a bone) is placed at its origin as it is
ABSOLUTE_PARENTS = {'group'}

# Node types Blockbench places by their origin and turns by their rotation; an armature is neither
FIXED_TYPES = {'armature'}

EPSILON = 1e-4


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Rotations: Blockbench turns groups, cubes and bones with three.js Euler order "ZYX", which is R = Rz * Ry * Rx: Blender's Euler order "XYZ".
# A mesh is the exception: Blockbench leaves its three.js object on the default order "XYZ", R = Rx * Ry * Rz, Blender's "ZYX" (turning a
# cube into a mesh, Blockbench reorders the cube's rotation to it). The two agree on a turn about one axis, and differ on any other
# ---------------------------------------------------------------------------------------------------------------------------------------------

def euler_order(kind=None):
    """The Blender Euler order of the way Blockbench turns a node of this kind"""
    return 'ZYX' if kind == 'mesh' else 'XYZ'


def rotation_matrix(degrees, kind=None):
    return Euler((math.radians(degrees[0]), math.radians(degrees[1]), math.radians(degrees[2])), euler_order(kind)).to_matrix()


def euler_degrees(matrix3, near=None, kind=None):
    """The Blockbench rotation (degrees) of a rotation matrix, the one closest to {@code near} when given, so an unturned node keeps its numbers"""
    order = euler_order(kind)

    if near is not None:
        compat = Euler((math.radians(near[0]), math.radians(near[1]), math.radians(near[2])), order)
        e = matrix3.to_euler(order, compat)
    else:
        e = matrix3.to_euler(order)

    return [math.degrees(e.x), math.degrees(e.y), math.degrees(e.z)]


def node_position(node, kind):
    if kind in FIXED_TYPES:
        return Vector((0.0, 0.0, 0.0))

    return Vector(node.get('origin') or (0.0, 0.0, 0.0))


def node_rotation(node, kind):
    if kind in FIXED_TYPES:
        return [0.0, 0.0, 0.0]

    r = node.get('rotation')

    return list(r) if isinstance(r, (list, tuple)) and len(r) == 3 else [0.0, 0.0, 0.0]


def local_matrix(node, kind, parent, parent_kind):
    """Where a node sits in its parent, as Blockbench's preview places it, in Blender units"""
    if kind in FIXED_TYPES:
        # an armature is put in its parent as it is: no origin, no turn, and not moved back by a group's origin
        return Matrix.Identity(4)

    position = node_position(node, kind)

    if parent is not None and parent_kind in ABSOLUTE_PARENTS:
        position = position - Vector(parent.get('origin') or (0.0, 0.0, 0.0))

    return Matrix.Translation(position * UNIT) @ rotation_matrix(node_rotation(node, kind), kind).to_4x4()


def split_matrix(matrix):
    """A matrix as its translation, its rotation (orthonormal) and what is left (scale and shear): matrix = T * R * rest"""
    translation = matrix.to_translation()
    m3 = matrix.to_3x3()
    rotation = m3.normalized()

    # Gram-Schmidt on the columns, so a sheared matrix still gives a proper rotation
    x = Vector(m3.col[0]).normalized()
    y = Vector(m3.col[1])
    y = (y - x * x.dot(y)).normalized()
    z = x.cross(y)

    if Vector(m3.col[2]).dot(z) < 0:
        z = -z

    rotation = Matrix((x, y, z)).transposed()

    if rotation.determinant() < 0:
        rotation = rotation @ Matrix.Diagonal((1, 1, -1))

    rest = rotation.transposed() @ m3

    return translation, rotation, rest


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Cubes
# ---------------------------------------------------------------------------------------------------------------------------------------------

SIDES = ('east', 'west', 'up', 'down', 'south', 'north')

# A corner's id is x + 2y + 4z, each 0 at the cube's "from" side and 1 at its "to" side. Each side's four corners in Blockbench's order
# (top left, top right, bottom left, bottom right, as three.js's BoxGeometry lays them and Blockbench's setShape fills them)
SIDE_CORNERS = {
    'east': (7, 3, 5, 1),
    'west': (2, 6, 0, 4),
    'up': (2, 3, 6, 7),
    'down': (4, 5, 0, 1),
    'south': (6, 7, 4, 5),
    'north': (3, 2, 1, 0),
}

# A side's polygon, counter-clockwise seen from outside, as positions in SIDE_CORNERS: top left, bottom left, bottom right, top right
SIDE_LOOP = (0, 2, 3, 1)

SIDE_NORMALS = {
    'east': Vector((1, 0, 0)), 'west': Vector((-1, 0, 0)),
    'up': Vector((0, 1, 0)), 'down': Vector((0, -1, 0)),
    'south': Vector((0, 0, 1)), 'north': Vector((0, 0, -1)),
}


def corner_bits(corner):
    return corner & 1, (corner >> 1) & 1, (corner >> 2) & 1


def cube_extent(cube):
    """The cube's drawn corners (from and to with its inflate and stretch), Blockbench's own adjustment"""
    f = Vector(cube['from'])
    t = Vector(cube['to'])
    inflate = float(cube.get('inflate') or 0.0)
    stretch = Vector(cube.get('stretch') or (1.0, 1.0, 1.0))
    half = (t - f) / 2
    center = f + half

    # Blockbench adds inflate to the half size as it is (a cube's from is below its to); keep that, sign and all
    grown = Vector(((half.x + inflate) * stretch.x, (half.y + inflate) * stretch.y, (half.z + inflate) * stretch.z))

    return center - grown, center + grown


def cube_from_extent(lo, hi, cube):
    """from and to of a cube whose drawn corners are lo and hi, its inflate and stretch kept"""
    inflate = float(cube.get('inflate') or 0.0)
    stretch = Vector(cube.get('stretch') or (1.0, 1.0, 1.0))
    center = (lo + hi) / 2
    half = (hi - lo) / 2
    base = Vector((half.x / (stretch.x or 1.0) - inflate, half.y / (stretch.y or 1.0) - inflate, half.z / (stretch.z or 1.0) - inflate))

    return center - base, center + base


def cube_corners(cube):
    """The eight corners in the cube's own frame (relative to its origin, unturned), by corner id"""
    lo, hi = cube_extent(cube)
    origin = Vector(cube.get('origin') or (0, 0, 0))
    lo = lo - origin
    hi = hi - origin
    out = []

    for c in range(8):
        bx, by, bz = corner_bits(c)
        out.append(Vector((hi.x if bx else lo.x, hi.y if by else lo.y, hi.z if bz else lo.z)))

    return out


def box_uv_rects(cube):
    """The face rectangles of a box UV cube, laid out from its uv_offset as Blockbench lays them"""
    size = [math.floor(abs(cube['to'][i] - cube['from'][i]) + 1e-7) for i in range(3)]
    a0, a1, a2 = size
    rects = {
        'east': [[0, a2], [a2, a1]],
        'west': [[a2 + a0, a2], [a2, a1]],
        'up': [[a2 + a0, a2], [-a0, -a2]],
        'down': [[a2 + a0 * 2, 0], [-a0, a2]],
        'south': [[a2 * 2 + a0, a2], [a0, a1]],
        'north': [[a2, a2], [a0, a1]],
    }

    if cube.get('mirror_uv'):
        for r in rects.values():
            r[0][0] += r[1][0]
            r[1][0] *= -1

        rects['east'], rects['west'] = rects['west'], rects['east']

    off = cube.get('uv_offset') or [0, 0]
    out = {}

    for side, (start, extent) in rects.items():
        out[side] = [start[0] + off[0], start[1] + off[1], start[0] + extent[0] + off[0], start[1] + extent[1] + off[1]]

    return out


def face_rect(cube, side):
    if cube.get('box_uv'):
        return box_uv_rects(cube)[side]

    return list(cube['faces'][side]['uv'])


def rect_corner_uvs(rect, rotation):
    """The UV (Blockbench pixels) at each of a side's four corners (in SIDE_CORNERS order) for a rect and a face rotation, as Blockbench maps them"""
    u1, v1, u2, v2 = rect
    m = [(u1, v1), (u2, v1), (u1, v2), (u2, v2)]
    r = int(rotation or 0)

    while r > 0:
        m = [m[2], m[0], m[3], m[1]]
        r -= 90

    return m


def rect_from_corner_uvs(uvs, prefer=0, tolerance=1e-3):
    """
    The rect and rotation that map to these four corner UVs (in SIDE_CORNERS order), or None when no rect does (the UVs are not an
    axis-aligned rectangle laid on the side the way a cube's faces can be). The given rotation is tried first, so an unturned face keeps its own
    """
    for rotation in [prefer] + [r for r in (0, 90, 180, 270) if r != prefer]:
        # where (u1, v1) and (u2, v2) land for this rotation
        probe = rect_corner_uvs((0, 1, 2, 3), rotation)
        # probe[i] says which of (u1|u2, v1|v2) corner i shows: index the u slot by 0/2 and the v slot by 1/3
        u1 = u2 = v1 = v2 = None
        ok = True

        for i in range(4):
            su, sv = probe[i]
            u, v = uvs[i]

            if su == 0:
                u1 = u if u1 is None else u1
                ok = ok and abs(u1 - u) <= tolerance
            else:
                u2 = u if u2 is None else u2
                ok = ok and abs(u2 - u) <= tolerance

            if sv == 1:
                v1 = v if v1 is None else v1
                ok = ok and abs(v1 - v) <= tolerance
            else:
                v2 = v if v2 is None else v2
                ok = ok and abs(v2 - v) <= tolerance

        if ok:
            return [u1, v1, u2, v2], rotation

    return None


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Mesh faces
# ---------------------------------------------------------------------------------------------------------------------------------------------

def _far_side(n, o, r, s):
    """Blockbench's test in getSortedVertices: whether s is on the other side of the line n-o from r"""
    n, o, r, s = Vector(n), Vector(o), Vector(r), Vector(s)
    d = o - n
    length = d.length_squared

    if length == 0:
        return False

    closest = n + d * ((r - n).dot(d) / length)
    normal = closest - r

    return normal.dot(s - o) > 0


def sorted_face_vertices(keys, vertices):
    """A face's corners in the order Blockbench walks them (its getSortedVertices): around the face, which is the order a polygon needs"""
    if len(keys) < 4:
        return list(keys)

    a = list(keys)

    if _far_side(vertices[a[1]], vertices[a[2]], vertices[a[0]], vertices[a[3]]):
        return [a[2], a[0], a[1], a[3]] + a[4:]

    if _far_side(vertices[a[0]], vertices[a[1]], vertices[a[2]], vertices[a[3]]):
        return [a[0], a[2], a[1], a[3]] + a[4:]

    return a


# ---------------------------------------------------------------------------------------------------------------------------------------------
# Numbers as Blockbench writes them
# ---------------------------------------------------------------------------------------------------------------------------------------------

def tidy(value, digits=5):
    """A number rounded as Blockbench keeps its values, an integral one written without a fraction, and never -0"""
    v = round(float(value), digits)

    if v == 0:
        return 0

    if v.is_integer() and abs(v) < 1e15:
        return int(v)

    return v


def tidy_list(values, digits=5):
    return [tidy(v, digits) for v in values]


def close(a, b, tolerance=EPSILON):
    """Whether two JSON values are the same, numbers within tolerance"""
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b

    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= tolerance

    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(close(x, y, tolerance) for x, y in zip(a, b))

    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(close(a[k], b[k], tolerance) for k in a)

    return a == b
