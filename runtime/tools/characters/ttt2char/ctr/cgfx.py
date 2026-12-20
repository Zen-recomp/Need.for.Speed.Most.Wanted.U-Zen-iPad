"""NintendoWare CTR graphics files (CGFX): models, skeletons, textures, read in place from bytes.

The file:
    header      'CGFX', u16 0xFEFF (little-endian), u16 header size (0x14), u32 revision, u32 file size, u32 blocks
    DATA        'DATA', u32 size, then 16 sections {u32 count, s32 offset to a DICT (self-relative)}: models,
                textures, look-up tables, materials, shaders, cameras, lights, fogs, environments, skeletal
                animations, texture animations, visibility animations, camera, light and fog animations, emitters
    IMAG        the raw data the objects point into (vertex and index streams, texture pixels)
Every pointer is an s32 offset from the pointer's own position (0 = none); strings end in a 0 byte.

    DICT        'DICT', u32 size, u32 count, then count + 1 nodes of 16 bytes {u32 reference bit, u16 left, u16 right,
                s32 name, s32 data} (a Patricia tree; the first node is the root and holds nothing): entries in order.
    model       u32 kind (0x40000092 with a skeleton: bit 0x80; 0x40000112 without), 'CMDL', u32 revision, name +0x0C, user data +0x10/+0x14, node
                {flags +0x18, branch visibility +0x1C, children +0x20/+0x24, animation groups +0x28/+0x2C, scale
                +0x30, rotation +0x3C, translation +0x48, local 3x4 +0x54, world 3x4 +0x84}, meshes {count +0xB4,
                list +0xB8}, materials {count +0xBC, DICT +0xC0}, shapes {count +0xC4, list +0xC8}, mesh node
                visibilities {count +0xCC, DICT +0xD0}, flags +0xD4, face culling +0xD8, layer +0xDC, skeleton +0xE0
                (skeletal models only). A list = count pointers.
    mesh        0x01000000, 'SOBJ', name +0x0C, shape index +0x18, material index +0x1C, owner +0x20, u8 visible
                +0x24, u8 render priority +0x25, u16 mesh node visibility index +0x26, mesh node name +0x70
    skeleton    0x02000000, 'SOBJ', name +0x0C, bones {count +0x18, DICT +0x1C}, root bone +0x20, scaling rule +0x24,
                flags +0x28
    bone        0xE0 bytes: name +0x00, flags +0x04, s32 index +0x08, s32 parent index +0x0C (-1 = none), parent,
                child, previous and next sibling pointers +0x10..+0x1C, scale +0x20, rotation (radians, X then Y
                then Z: R = Rz Ry Rx) +0x2C, translation +0x38, local 3x4 +0x44, world 3x4 +0x74 (may be left zero:
                filled at run time), inverse bind ('inverse base') 3x4 +0xA4, billboard mode +0xD4, user data +0xD8.
                3x4 matrices are 3 rows of 4 floats (rotation | translation).
    shape       0x10000001, 'SOBJ', name +0x0C, flags +0x18, bounding box +0x1C, position offset +0x20,
                primitive sets {count +0x2C, list +0x30}, base address +0x34, vertex buffers {count +0x38, list
                +0x3C}, blend shape +0x40
    primitive set   {bones count +0x00, list +0x04 (u32 bone indices)}, skinning +0x08 (0 none, 1 rigid: one bone
                a vertex, positions in that bone's space; 2 smooth: positions in the model's bind space, weighted),
                primitives {count +0x0C, list +0x10}. Bone index attributes index the set's bone list.
    primitive   index streams {count +0x00, list +0x04}, buffer objects {count +0x08, list +0x0C}
    index stream    u32 format +0x00 (0x1401 u8, 0x1403 u16), u8 mode +0x04 (0 triangles, 1 strip, 2 fan),
                u8 visible +0x05, u32 size +0x08, data +0x0C
    vertex buffer   u32 kind +0x00: 0x40000002 interleaved {usage +0x04, size +0x14, data +0x18, stride +0x24,
                attributes {count +0x28, list +0x2C}}; 0x40000001 one stream (as an attribute, with its own data);
                0x80000000 a fixed value for every vertex {usage +0x04, format +0x0C, components +0x10, scale +0x14,
                values {count +0x18, list +0x1C: floats}}
    attribute   0x40000001, usage +0x04, size +0x14, data +0x18, format +0x24 (0x1400 s8, 0x1401 u8, 0x1402 s16,
                0x1406 float), components +0x28, f32 scale +0x2C, offset in the vertex +0x30
                usage: 0 position, 1 normal, 2 tangent, 3 colour, 4-6 texture coordinates 0-2, 7 bone indices,
                8 bone weights
    material    0x08000000, 'MTOB', name +0x0C, flags +0x18, texture coordinate config +0x1C, translucency kind
                +0x20 (0 opaque, 1 translucent, 2 subtractive, 3 additive), 11 colours as 4 floats +0x24 (emission,
                ambient, diffuse, specular 0, specular 1, constant 0-5) and as 4 bytes +0xD4, texture coordinators
                {count +0x168, 3 x 0x58 bytes +0x16C: source +0x00, mapping +0x04, camera +0x08, matrix mode
                +0x0C, scale +0x10, rotation +0x18, translation +0x1C, 3x4 matrix +0x28}, texture mappers 4
                pointers +0x274, shader +0x284, fragment shader +0x288
    texture mapper  0x80000000, texture +0x08 (a texture or a reference), sampler +0x0C, GPU commands +0x10 (14
                words: {value, header} pairs; register 0x83 holds the wrap modes: S in bits 12-14, T in bits 8-10:
                0 clamp to edge, 1 border, 2 repeat, 3 mirror)
    texture     0x20000011 an image: 'TXOB', name +0x0C, height +0x18, width +0x1C, mip levels +0x28, format
                +0x34 (texture.py), size +0x44, data +0x48; 0x20000004 a reference: name of the texture used +0x18

Written for this project from the files' structure (no third-party code). Uses numpy for vertex arrays.
"""
import struct

import numpy as np

from .. import InputError
from . import texture as texture_

SECTIONS = ('models', 'textures', 'luts', 'materials', 'shaders', 'cameras', 'lights', 'fogs', 'environments',
            'skeletal_animations', 'texture_animations', 'visibility_animations', 'camera_animations',
            'light_animations', 'fog_animations', 'emitters')
POSITION, NORMAL, TANGENT, COLOR, TEXCOORD0, TEXCOORD1, TEXCOORD2, BONE_INDEX, BONE_WEIGHT = range(9)
FORMATS = {0x1400: ('b', 1), 0x1401: ('B', 1), 0x1402: ('h', 2), 0x1406: ('f', 4)}
INDEX_FORMATS = {0x1401: np.uint8, 0x1403: np.uint16}
TRIANGLES, STRIP, FAN = 0, 1, 2
SKIN_NONE, SKIN_RIGID, SKIN_SMOOTH = 0, 1, 2
WRAP = ('clamp', 'border', 'repeat', 'mirror')
IMAGE_TEXTURE, REFERENCE_TEXTURE = 0x20000011, 0x20000004
SKELETAL = 0x80                         # a model's kind bit: it has a skeleton (+0xE0); 0x100 = a plain model
INTERLEAVED, STREAM, FIXED = 0x40000002, 0x40000001, 0x80000000


class CgfxError(InputError):
    pass


class _Reader:
    def __init__(self, data):
        self.data = bytes(data) if not isinstance(data, bytes) else data

    def u32(self, p):
        self._check(p, 4)
        return struct.unpack_from('<I', self.data, p)[0]

    def s32(self, p):
        self._check(p, 4)
        return struct.unpack_from('<i', self.data, p)[0]

    def floats(self, p, n):
        self._check(p, 4 * n)
        return struct.unpack_from('<%df' % n, self.data, p)

    def ptr(self, p):
        """The object a self-relative pointer at p points to, or None."""
        v = self.s32(p)
        if not v:
            return None
        t = p + v
        if not 0 <= t < len(self.data):
            raise CgfxError('CGFX pointer at %#x leads outside the file (%#x)' % (p, t))
        return t

    def string(self, p):
        t = self.ptr(p)
        if t is None:
            return ''
        end = self.data.find(b'\0', t)
        if end < 0:
            raise CgfxError('CGFX string at %#x has no end' % t)
        return self.data[t:end].decode('ascii', 'replace')

    def plist(self, count_at, list_at):
        """A counted list of pointers -> object positions."""
        n = self.u32(count_at)
        base = self.ptr(list_at)
        if n and base is None:
            raise CgfxError('CGFX list at %#x has %d entries and no data' % (list_at, n))
        return [self.ptr(base + 4 * i) for i in range(n)]

    def matrix(self, p):
        m = np.eye(4)
        m[:3, :] = np.array(self.floats(p, 12)).reshape(3, 4)
        return m

    def blob(self, p, size):
        self._check(p, size)
        return self.data[p:p + size]

    def _check(self, p, size):
        if p is None or p < 0 or p + size > len(self.data):
            raise CgfxError('CGFX read past the end (%r + %d > %d)' % (p, size, len(self.data)))


def read_dict(r, p):
    """DICT at p -> [(name, data position)] in order."""
    if r.blob(p, 4) != b'DICT':
        raise CgfxError('no DICT at %#x' % p)
    count = r.u32(p + 8)
    out = []
    for i in range(1, count + 1):
        node = p + 12 + 16 * i
        out.append((r.string(node + 8), r.ptr(node + 12)))
    return out


def _counted_dict(r, count_at):
    if not r.u32(count_at):
        return []
    return read_dict(r, r.ptr(count_at + 4))


def euler_matrix(rotation):
    """Rotation (radians, X then Y then Z) -> 3x3 (R = Rz Ry Rx)."""
    x, y, z = rotation
    cx, sx, cy, sy, cz, sz = np.cos(x), np.sin(x), np.cos(y), np.sin(y), np.cos(z), np.sin(z)
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return rz @ ry @ rx


class Bone:
    __slots__ = ('name', 'index', 'parent', 'flags', 'scale', 'rotation', 'translation', 'local', 'inverse_bind',
                 'billboard')

    def __init__(self, r, p):
        self.name = r.string(p)
        self.flags = r.u32(p + 0x04)
        self.index = r.s32(p + 0x08)
        self.parent = r.s32(p + 0x0C)
        self.scale = r.floats(p + 0x20, 3)
        self.rotation = r.floats(p + 0x2C, 3)
        self.translation = r.floats(p + 0x38, 3)
        self.local = r.matrix(p + 0x44)
        self.inverse_bind = r.matrix(p + 0xA4)
        self.billboard = r.u32(p + 0xD4)

    def transform(self):
        """4x4 local transform from scale, rotation and translation."""
        m = np.eye(4)
        m[:3, :3] = euler_matrix(self.rotation) @ np.diag(self.scale)
        m[:3, 3] = self.translation
        return m


class Skeleton:
    def __init__(self, r, p):
        if r.blob(p + 4, 4) != b'SOBJ':
            raise CgfxError('no skeleton at %#x' % p)
        self.name = r.string(p + 0x0C)
        self.scaling_rule = r.u32(p + 0x24)
        self.flags = r.u32(p + 0x28)
        bones = [Bone(r, q) for _, q in _counted_dict(r, p + 0x18)]
        bones.sort(key=lambda b: b.index)
        if [b.index for b in bones] != list(range(len(bones))):
            raise CgfxError('skeleton bone indices are not 0..%d' % (len(bones) - 1))
        for b in bones:
            if not -1 <= b.parent < len(bones) or b.parent == b.index:
                raise CgfxError('bone %d has parent %d' % (b.index, b.parent))
        self.bones = bones

    def parents(self):
        return [b.parent for b in self.bones]

    def world(self, local=None):
        """World 4x4 of every bone from local 4x4s (default: each bone's scale/rotation/translation = bind pose)."""
        local = [b.transform() for b in self.bones] if local is None else local
        out = [None] * len(self.bones)

        def solve(i):
            if out[i] is None:
                p = self.bones[i].parent
                out[i] = local[i] if p < 0 else solve(p) @ local[i]
            return out[i]

        for i in range(len(self.bones)):
            solve(i)
        return out

    def bind(self):
        """World 4x4 of every bone in the bind pose, from the stored inverse bind matrices."""
        return [np.linalg.inv(b.inverse_bind) for b in self.bones]


class IndexStream:
    def __init__(self, r, p):
        self.format = r.u32(p)
        self.mode = r.data[p + 4]
        self.visible = r.data[p + 5]
        size = r.u32(p + 8)
        if self.format not in INDEX_FORMATS:
            raise CgfxError('index stream format %#x' % self.format)
        self.indices = np.frombuffer(r.blob(r.ptr(p + 0x0C), size), INDEX_FORMATS[self.format]).astype(np.int64)

    def triangles(self):
        """(n, 3) vertex indices, in the stream's winding."""
        i = self.indices
        if self.mode == TRIANGLES:
            return i[:len(i) // 3 * 3].reshape(-1, 3)
        if self.mode == STRIP:
            tris = [(i[k], i[k + 1], i[k + 2]) if k % 2 == 0 else (i[k + 1], i[k], i[k + 2])
                    for k in range(len(i) - 2)]
        elif self.mode == FAN:
            tris = [(i[0], i[k + 1], i[k + 2]) for k in range(len(i) - 2)]
        else:
            raise CgfxError('primitive mode %d' % self.mode)
        tris = np.array(tris, np.int64).reshape(-1, 3)
        keep = (tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])
        return tris[keep]


class PrimitiveSet:
    def __init__(self, r, p):
        n = r.u32(p)
        base = r.ptr(p + 4)
        self.bones = [r.u32(base + 4 * i) for i in range(n)] if n else []
        self.skinning = r.u32(p + 8)
        self.streams = []
        for q in r.plist(p + 0x0C, p + 0x10):
            self.streams += [IndexStream(r, s) for s in r.plist(q, q + 4)]

    def triangles(self):
        tris = [s.triangles() for s in self.streams]
        return np.concatenate(tris) if tris else np.zeros((0, 3), np.int64)


class Attribute:
    """One vertex attribute: usage, (n, components) float values (scale applied), or a fixed value."""

    def __init__(self, usage, values, fixed=False, format=0x1406, scale=1.0):
        self.usage, self.values, self.fixed, self.format, self.scale = usage, values, fixed, format, scale


def _stream_values(r, data, count, stride, offset, fmt, components, scale):
    if fmt not in FORMATS:
        raise CgfxError('vertex attribute format %#x' % fmt)
    code, size = FORMATS[fmt]
    width = size * components
    if not count:
        return np.zeros((0, components))
    if offset + width > stride or count * stride > len(data):
        raise CgfxError('vertex stream too short')
    rows = np.frombuffer(data, np.uint8, count * stride).reshape(count, stride)[:, offset:offset + width]
    values = np.ascontiguousarray(rows).view('<' + code).reshape(count, components)
    return values.astype(np.float64) * scale


class Shape:
    def __init__(self, r, p):
        if r.blob(p + 4, 4) != b'SOBJ':
            raise CgfxError('no shape at %#x' % p)
        self.name = r.string(p + 0x0C)
        self.flags = r.u32(p + 0x18)
        self.position_offset = r.floats(p + 0x20, 3)
        self.sets = [PrimitiveSet(r, q) for q in r.plist(p + 0x2C, p + 0x30)]
        self.attributes = {}
        self.count = None
        fixed = []
        for q in r.plist(p + 0x38, p + 0x3C):
            kind = r.u32(q)
            if kind == INTERLEAVED:
                size, data, stride = r.u32(q + 0x14), r.ptr(q + 0x18), r.u32(q + 0x24)
                blob = r.blob(data, size)
                count = size // stride if stride else 0
                self._count(count)
                for a in r.plist(q + 0x28, q + 0x2C):
                    usage, fmt, comps = r.u32(a + 4), r.u32(a + 0x24), r.u32(a + 0x28)
                    scale, offset = r.floats(a + 0x2C, 1)[0], r.u32(a + 0x30)
                    self.attributes[usage] = Attribute(
                        usage, _stream_values(r, blob, count, stride, offset, fmt, comps, scale), False, fmt, scale)
            elif kind == STREAM:
                usage, size, data = r.u32(q + 4), r.u32(q + 0x14), r.ptr(q + 0x18)
                fmt, comps, scale = r.u32(q + 0x24), r.u32(q + 0x28), r.floats(q + 0x2C, 1)[0]
                if fmt not in FORMATS:
                    raise CgfxError('vertex attribute format %#x' % fmt)
                stride = FORMATS[fmt][1] * comps
                count = size // stride
                self._count(count)
                self.attributes[usage] = Attribute(
                    usage, _stream_values(r, r.blob(data, size), count, stride, 0, fmt, comps, scale), False, fmt,
                    scale)
            elif kind == FIXED:
                usage, fmt, comps = r.u32(q + 4), r.u32(q + 0x0C), r.u32(q + 0x10)
                scale, n = r.floats(q + 0x14, 1)[0], r.u32(q + 0x18)
                values = np.array(r.floats(r.ptr(q + 0x1C), n) if n else (), np.float64)
                fixed.append(Attribute(usage, values, True, fmt, scale))
            else:
                raise CgfxError('vertex buffer kind %#x' % kind)
        for a in fixed:
            if a.usage not in self.attributes:
                n = self.count or 0
                a.values = np.tile(a.values[None, :], (n, 1))
                self.attributes[a.usage] = a
        if self.count is None:
            self.count = 0

    def _count(self, n):
        if self.count is not None and self.count != n:
            raise CgfxError('vertex streams of one shape have %d and %d vertices' % (self.count, n))
        self.count = n

    def values(self, usage):
        a = self.attributes.get(usage)
        return None if a is None else a.values


class Mesh:
    def __init__(self, r, p):
        self.name = r.string(p + 0x0C)
        self.shape = r.u32(p + 0x18)
        self.material = r.u32(p + 0x1C)
        self.visible = bool(r.data[p + 0x24])
        self.priority = r.data[p + 0x25]
        self.node_name = r.string(p + 0x70)


class Coordinator:
    __slots__ = ('source', 'mapping', 'camera', 'matrix_mode', 'scale', 'rotation', 'translation', 'matrix')

    def __init__(self, r, p):
        self.source, self.mapping, self.camera, self.matrix_mode = struct.unpack_from('<4I', r.data, p)
        self.scale = r.floats(p + 0x10, 2)
        self.rotation = r.floats(p + 0x18, 1)[0]
        self.translation = r.floats(p + 0x1C, 2)
        self.matrix = r.matrix(p + 0x28)


class Mapper:
    __slots__ = ('texture', 'wrap_s', 'wrap_t', 'registers')

    def __init__(self, r, p):
        t = r.ptr(p + 0x08)
        self.texture = None
        if t is not None:
            kind = r.u32(t)
            self.texture = r.string(t + 0x18) if kind == REFERENCE_TEXTURE else r.string(t + 0x0C)
        self.registers = _commands([r.u32(p + 0x10 + 4 * i) for i in range(14)])
        param = self.registers.get(0x83, 0)
        self.wrap_s, self.wrap_t = WRAP[(param >> 12) & 3], WRAP[(param >> 8) & 3]


def _commands(words):
    """GPU command words ({value, header} pairs, header = register | mask << 16 | extra << 20 | sequential << 31,
    the extra values following) -> {register: value}."""
    out, i = {}, 0
    while i + 1 < len(words):
        value, head = words[i], words[i + 1]
        reg, extra, sequential = head & 0xFFFF, (head >> 20) & 0xFF, head >> 31
        if not head:
            break
        values = [value] + words[i + 2:i + 2 + extra]
        for k, v in enumerate(values):
            out[reg + k if sequential else reg] = v
        i += 2 + extra
        i += i & 1
    return out


class Material:
    COLOURS = ('emission', 'ambient', 'diffuse', 'specular0', 'specular1', 'constant0', 'constant1', 'constant2',
               'constant3', 'constant4', 'constant5')

    def __init__(self, r, p):
        if r.blob(p + 4, 4) != b'MTOB':
            raise CgfxError('no material at %#x' % p)
        self.name = r.string(p + 0x0C)
        self.flags = r.u32(p + 0x18)
        self.translucency = r.u32(p + 0x20)
        self.colours = {n: r.floats(p + 0x24 + 16 * i, 4) for i, n in enumerate(self.COLOURS)}
        n = min(r.u32(p + 0x168), 3)
        self.coordinators = [Coordinator(r, p + 0x16C + 0x58 * i) for i in range(n)]
        self.mappers = []
        for i in range(4):
            q = r.ptr(p + 0x274 + 4 * i)
            self.mappers.append(Mapper(r, q) if q is not None else None)


class Texture:
    def __init__(self, r, p, name):
        self.name = name
        self.kind = r.u32(p)
        if self.kind != IMAGE_TEXTURE:
            self.width = self.height = self.format = self.mipmaps = 0
            self.data = b''
            return
        self.height, self.width = r.u32(p + 0x18), r.u32(p + 0x1C)
        self.mipmaps = r.u32(p + 0x28)
        self.format = r.u32(p + 0x34)
        size = r.u32(p + 0x44)
        self.data = r.blob(r.ptr(p + 0x48), size)

    def rgba(self, level=0):
        """RGBA8 picture of one mip level (texture.decode: row 0 = v = 1)."""
        if self.kind != IMAGE_TEXTURE:
            raise CgfxError('texture %d is not an image' % self.kind)
        out = texture_.levels(self.format, self.data, self.width, self.height, level + 1)
        if len(out) <= level:
            raise CgfxError('texture has no mip level %d' % level)
        return out[level]


class Model:
    def __init__(self, r, p, name):
        if r.blob(p + 4, 4) != b'CMDL':
            raise CgfxError('no model at %#x' % p)
        self.name = name
        self.kind = r.u32(p)
        self.scale = r.floats(p + 0x30, 3)
        self.rotation = r.floats(p + 0x3C, 3)
        self.translation = r.floats(p + 0x48, 3)
        self.meshes = [Mesh(r, q) for q in r.plist(p + 0xB4, p + 0xB8)]
        self.materials = [Material(r, q) for _, q in _counted_dict(r, p + 0xBC)]
        self.shapes = [Shape(r, q) for q in r.plist(p + 0xC4, p + 0xC8)]
        self.skeleton = None
        if self.kind & SKELETAL:
            q = r.ptr(p + 0xE0)
            if q is not None:
                self.skeleton = Skeleton(r, q)
        for m in self.meshes:
            if m.shape >= len(self.shapes) or m.material >= len(self.materials):
                raise CgfxError('mesh points at shape %d / material %d of %d / %d'
                                % (m.shape, m.material, len(self.shapes), len(self.materials)))


class Cgfx:
    """A CGFX file: .names[section] = [names], .models, .textures ({name: Texture})."""

    def __init__(self, data):
        r = self._r = _Reader(data)
        if r.blob(0, 4) != b'CGFX' or r.blob(4, 2) != b'\xff\xfe':
            raise CgfxError('not a little-endian CGFX file')
        head = struct.unpack_from('<H', r.data, 6)[0]
        if r.blob(head, 4) != b'DATA':
            raise CgfxError('CGFX without a DATA block')
        self.revision = r.u32(8)
        self.sections = {}
        for i, name in enumerate(SECTIONS):
            self.sections[name] = _counted_dict(r, head + 8 + 8 * i)
        self.names = {k: [n for n, _ in v] for k, v in self.sections.items()}
        self._models = None
        self._textures = None

    @property
    def models(self):
        if self._models is None:
            self._models = [Model(self._r, p, n) for n, p in self.sections['models']]
        return self._models

    @property
    def textures(self):
        if self._textures is None:
            self._textures = {n: Texture(self._r, p, n) for n, p in self.sections['textures']}
        return self._textures


def pose(model, world):
    """The model's meshes posed by bone world 4x4s (index = bone index): {mesh number: (positions (n, 3),
    normals (n, 3) or None, triangles (m, 3))}, every shape's vertices in model space. world = the skeleton's bind
    gives the bind pose."""
    skel = model.skeleton
    if skel is None:
        raise CgfxError('the model has no skeleton')
    inv = [b.inverse_bind for b in skel.bones]
    out = {}
    for k, mesh in enumerate(model.meshes):
        shape = model.shapes[mesh.shape]
        pos = shape.values(POSITION)[:, :3] + np.array(shape.position_offset)
        nrm = shape.values(NORMAL)
        nrm = None if nrm is None else nrm[:, :3]
        idx = shape.values(BONE_INDEX)
        wts = shape.values(BONE_WEIGHT)
        posed = np.zeros_like(pos)
        normals = None if nrm is None else np.zeros_like(nrm)
        tris = []
        for s in shape.sets:
            t = s.triangles()
            tris.append(t)
            used = np.unique(t)
            if not s.bones:
                posed[used] = pos[used]
                if nrm is not None:
                    normals[used] = nrm[used]
                continue
            if s.skinning == SKIN_SMOOTH:
                mats = np.stack([world[b] @ inv[b] for b in s.bones])
                ii = idx[used].astype(int)
                ww = wts[used] if wts is not None else np.ones((len(used), 1))
                comps = min(ii.shape[1], ww.shape[1])
                acc = np.zeros((len(used), 3))
                accn = np.zeros((len(used), 3))
                for c in range(comps):
                    m = mats[ii[:, c]]
                    w = ww[:, c:c + 1]
                    acc += w * (np.einsum('nij,nj->ni', m[:, :3, :3], pos[used]) + m[:, :3, 3])
                    if nrm is not None:
                        accn += w * np.einsum('nij,nj->ni', m[:, :3, :3], nrm[used])
                posed[used] = acc
                if nrm is not None:
                    normals[used] = accn
            else:
                which = idx[used, 0].astype(int) if (s.skinning == SKIN_RIGID and idx is not None) \
                    else np.zeros(len(used), int)
                mats = np.stack([world[b] for b in s.bones])[which]
                posed[used] = np.einsum('nij,nj->ni', mats[:, :3, :3], pos[used]) + mats[:, :3, 3]
                if nrm is not None:
                    normals[used] = np.einsum('nij,nj->ni', mats[:, :3, :3], nrm[used])
        if normals is not None:
            length = np.linalg.norm(normals, axis=1, keepdims=True)
            normals = normals / np.where(length > 0, length, 1)
        out[k] = (posed, normals, np.concatenate(tris) if tris else np.zeros((0, 3), np.int64))
    return out
