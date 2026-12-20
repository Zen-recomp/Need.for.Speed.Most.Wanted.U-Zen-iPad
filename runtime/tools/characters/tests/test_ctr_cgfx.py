"""NintendoWare CTR graphics (ctr/cgfx.py) on a tiny made-up CGFX file built here: a skeletal model with two bones,
a smooth-skinned shape (interleaved floats + a fixed bone index attribute), a rigid shape (bytes and shorts with
scales, bone indices per vertex), materials with texture mappers (a reference and wrap modes), an RGBA8 texture.

    python3 -m unittest discover tools/characters/tests -p 'test_ctr_cgfx.py'
"""
import math
import os
import struct
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

from ttt2char.ctr import cgfx, texture             # noqa: E402


class Builder:
    """Objects at labels; pointer fields are patched self-relative at the end."""

    def __init__(self):
        self.buf = bytearray()
        self.labels = {}
        self.pointers = []          # (position, label)

    def obj(self, label, size, fields=(), align=4):
        self.buf += bytes(-len(self.buf) % align)
        base = len(self.buf)
        if label:
            self.labels[label] = base
        self.buf += bytes(size)
        for off, kind, value in fields:
            p = base + off
            if kind == 'u32':
                struct.pack_into('<I', self.buf, p, value)
            elif kind == 's32':
                struct.pack_into('<i', self.buf, p, value)
            elif kind == 'u8':
                self.buf[p] = value
            elif kind == 'u16':
                struct.pack_into('<H', self.buf, p, value)
            elif kind == 'f':
                struct.pack_into('<%df' % len(value), self.buf, p, *value)
            elif kind == 'raw':
                self.buf[p:p + len(value)] = value
            elif kind == 'ptr':
                self.pointers.append((p, value))
        return base

    def string(self, text):
        label = 'str:' + text
        if label not in self.labels:
            raw = text.encode() + b'\0'
            self.obj(label, len(raw), [(0, 'raw', raw)], align=1)
        return label

    def blob(self, label, data, align=16):
        return self.obj(label, len(data), [(0, 'raw', data)], align=align)

    def plist(self, label, targets):
        return self.obj(label, 4 * len(targets), [(4 * i, 'ptr', t) for i, t in enumerate(targets)])

    def dict(self, label, entries):
        """entries: [(name, data label)]"""
        n = len(entries)
        fields = [(0, 'raw', b'DICT'), (4, 'u32', 12 + 16 * (n + 1)), (8, 'u32', n), (12, 'u32', 0xFFFFFFFF)]
        for i, (name, target) in enumerate(entries, 1):
            q = 12 + 16 * i
            fields += [(q, 'u32', i), (q + 4, 'u16', 0), (q + 6, 'u16', i), (q + 8, 'ptr', self.string(name)),
                       (q + 12, 'ptr', target)]
        return self.obj(label, 12 + 16 * (n + 1), fields)

    def finish(self):
        for p, label in self.pointers:
            struct.pack_into('<i', self.buf, p, self.labels[label] - p)
        return bytes(self.buf)


def matrix34(m):
    return [float(v) for v in np.asarray(m)[:3, :].ravel()]


def bone(b, label, name, index, parent, translation, rotation=(0, 0, 0)):
    local = np.eye(4)
    local[:3, :3] = cgfx.euler_matrix(rotation)
    local[:3, 3] = translation
    return local, dict(label=label, name=name, index=index, parent=parent, t=translation, r=rotation)


def make_file(index_mode=0, bad_mesh=False):
    b = Builder()
    sections = {'models': [('robot', 'model')], 'textures': [('skin', 'tex'), ('ref', 'texref_top')],
                'luts': [('ramp', 'nothing')]}
    head = 0x14
    b.obj('header', head, [(0, 'raw', b'CGFX'), (4, 'raw', b'\xff\xfe'), (6, 'u16', head), (8, 'u32', 0x05000000),
                           (16, 'u32', 2)])
    data_fields = [(0, 'raw', b'DATA')]
    for i, name in enumerate(cgfx.SECTIONS):
        if name in sections:
            data_fields += [(8 + 8 * i, 'u32', len(sections[name])), (12 + 8 * i, 'ptr', 'dict:' + name)]
    b.obj('data', 8 + 16 * 8, data_fields)
    for name, entries in sections.items():
        b.dict('dict:' + name, entries)
    b.obj('nothing', 4)

    # skeleton: root at the origin, 'arm' at (0, 1, 0) turned 90 degrees about z in the bind
    rot = (0.0, 0.0, math.pi / 2)
    l0 = np.eye(4)
    l1 = np.eye(4)
    l1[:3, :3] = cgfx.euler_matrix(rot)
    l1[:3, 3] = (0, 1, 0)
    worlds = [l0, l0 @ l1]
    bones = [('root', -1, (0, 0, 0), (0, 0, 0)), ('arm', 0, (0, 1, 0), rot)]
    for i, (name, parent, t, r) in enumerate(bones):
        b.obj('bone%d' % i, 0xE0, [(0, 'ptr', b.string(name)), (4, 'u32', 0x39c), (8, 's32', i), (12, 's32', parent),
                                   (0x20, 'f', [1.0, 1.0, 1.0]), (0x2C, 'f', list(r)), (0x38, 'f', list(t)),
                                   (0x44, 'f', matrix34(worlds[i] if i == 0 else l1)),
                                   (0xA4, 'f', matrix34(np.linalg.inv(worlds[i])))])
    b.dict('bones', [('root', 'bone0'), ('arm', 'bone1')])
    b.obj('skeleton', 0x2C, [(0, 'u32', 0x02000000), (4, 'raw', b'SOBJ'), (0x18, 'u32', 2), (0x1C, 'ptr', 'bones'),
                             (0x20, 'ptr', 'bone0'), (0x24, 'u32', 2)])

    # shape 0: smooth, interleaved float position (3) + texcoord (2) + weights (2); fixed bone indices (0, 1)
    verts = [((0, 0, 0), (0, 0), (1, 0)), ((0, 2, 0), (1, 0), (0, 1)), ((1, 1, 0), (1, 1), (0.5, 0.5)),
             ((0, 1, 1), (0, 1), (0.25, 0.75))]
    inter = b''.join(struct.pack('<3f2f2f', *p, *uv, *w) for p, uv, w in verts)
    b.blob('vdata0', inter)
    for k, (usage, fmt, comps, off) in enumerate(((cgfx.POSITION, 0x1406, 3, 0), (cgfx.TEXCOORD0, 0x1406, 2, 12),
                                                   (cgfx.BONE_WEIGHT, 0x1406, 2, 20))):
        b.obj('attr0_%d' % k, 0x34, [(0, 'u32', 0x40000001), (4, 'u32', usage), (0x24, 'u32', fmt),
                                     (0x28, 'u32', comps), (0x2C, 'f', [1.0]), (0x30, 'u32', off)])
    b.plist('attrs0', ['attr0_0', 'attr0_1', 'attr0_2'])
    b.obj('vb0', 0x30, [(0, 'u32', 0x40000002), (4, 'u32', 21), (0x14, 'u32', len(inter)), (0x18, 'ptr', 'vdata0'),
                        (0x24, 'u32', 28), (0x28, 'u32', 3), (0x2C, 'ptr', 'attrs0')])
    b.obj('fixvals', 8, [(0, 'f', [0.0, 1.0])])
    b.obj('vb0f', 0x20, [(0, 'u32', 0x80000000), (4, 'u32', cgfx.BONE_INDEX), (0xC, 'u32', 0x1406),
                         (0x10, 'u32', 2), (0x18, 'u32', 2), (0x1C, 'ptr', 'fixvals')])
    b.plist('vbs0', ['vb0', 'vb0f'])
    if index_mode == 0:
        idx = struct.pack('<6H', 0, 1, 2, 0, 2, 3)
    else:
        idx = struct.pack('<4H', 0, 1, 2, 3)
    b.blob('idata0', idx)
    b.obj('istream0', 0x2C, [(0, 'u32', 0x1403), (4, 'u8', index_mode), (5, 'u8', 1), (8, 'u32', len(idx)),
                             (0xC, 'ptr', 'idata0')])
    b.plist('istreams0', ['istream0'])
    b.obj('prim0', 0x18, [(0, 'u32', 1), (4, 'ptr', 'istreams0')])
    b.plist('prims0', ['prim0'])
    b.obj('bonelist0', 8, [(0, 'u32', 0), (4, 'u32', 1)])
    b.obj('pset0', 0x14, [(0, 'u32', 2), (4, 'ptr', 'bonelist0'), (8, 'u32', 2), (0xC, 'u32', 1),
                          (0x10, 'ptr', 'prims0')])
    b.plist('psets0', ['pset0'])
    b.obj('shape0', 0x44, [(0, 'u32', 0x10000001), (4, 'raw', b'SOBJ'), (0x2C, 'u32', 1), (0x30, 'ptr', 'psets0'),
                           (0x38, 'u32', 2), (0x3C, 'ptr', 'vbs0')])

    # shape 1: rigid, positions as shorts x 0.5 in a stream of their own, bone index bytes in another
    pos = struct.pack('<9h', 0, 2, 0, 2, 2, 0, 0, 4, 0)            # (0,1,0) (1,1,0) (0,2,0) after x 0.5
    b.blob('vdata1', pos)
    b.blob('vdata1i', bytes([1, 1, 0]) + b'\0')
    b.obj('vb1', 0x34, [(0, 'u32', 0x40000001), (4, 'u32', cgfx.POSITION), (0x14, 'u32', len(pos)),
                        (0x18, 'ptr', 'vdata1'), (0x24, 'u32', 0x1402), (0x28, 'u32', 3), (0x2C, 'f', [0.5])])
    b.obj('vb1i', 0x34, [(0, 'u32', 0x40000001), (4, 'u32', cgfx.BONE_INDEX), (0x14, 'u32', 3),
                         (0x18, 'ptr', 'vdata1i'), (0x24, 'u32', 0x1401), (0x28, 'u32', 1), (0x2C, 'f', [1.0])])
    b.plist('vbs1', ['vb1', 'vb1i'])
    b.blob('idata1', bytes([0, 1, 2]) + b'\0')
    b.obj('istream1', 0x2C, [(0, 'u32', 0x1401), (5, 'u8', 1), (8, 'u32', 3), (0xC, 'ptr', 'idata1')])
    b.plist('istreams1', ['istream1'])
    b.obj('prim1', 0x18, [(0, 'u32', 1), (4, 'ptr', 'istreams1')])
    b.plist('prims1', ['prim1'])
    b.obj('bonelist1', 8, [(0, 'u32', 0), (4, 'u32', 1)])
    b.obj('pset1', 0x14, [(0, 'u32', 2), (4, 'ptr', 'bonelist1'), (8, 'u32', 1), (0xC, 'u32', 1),
                          (0x10, 'ptr', 'prims1')])
    b.plist('psets1', ['pset1'])
    b.obj('shape1', 0x44, [(0, 'u32', 0x10000001), (4, 'raw', b'SOBJ'), (0x20, 'f', [0.0, 0.0, 0.0]),
                           (0x2C, 'u32', 1), (0x30, 'ptr', 'psets1'), (0x38, 'u32', 2), (0x3C, 'ptr', 'vbs1')])

    # textures: an 8x8 RGBA8 image and a reference to it; materials: 'body' maps the image (repeat / mirror),
    # 'eye' maps through the reference, with a coordinator scale and translation
    pic = np.zeros((8, 8, 4), np.uint8)
    pic[..., 0] = np.arange(8)[:, None] * 30          # red grows downwards (row 0 = the top, v = 1)
    pic[..., 3] = 255
    b.blob('pixels', texture.encode_plain(texture.RGBA8, pic))
    b.obj('tex', 0x5C, [(0, 'u32', 0x20000011), (4, 'raw', b'TXOB'), (0xC, 'ptr', b.string('skin')),
                        (0x18, 'u32', 8), (0x1C, 'u32', 8), (0x28, 'u32', 1), (0x34, 'u32', texture.RGBA8),
                        (0x44, 'u32', 256), (0x48, 'ptr', 'pixels')])
    b.obj('texref_top', 0x20, [(0, 'u32', 0x20000004), (4, 'raw', b'TXOB'), (0x18, 'ptr', b.string('skin'))])
    b.obj('texref', 0x20, [(0, 'u32', 0x20000004), (4, 'raw', b'TXOB'), (0x18, 'ptr', b.string('skin'))])
    # GPU commands: reg 0x8e = 0 (one value), then 0x81.. 0x8a sequential (10 values; 0x83 = the parameters)
    param = (2 << 12) | (3 << 8) | 6
    commands = [0, 0x0001008E, 0xFF000000, 0x809F0081, 0, param] + [0] * 8
    for label, target in (('mapper0', 'tex'), ('mapper1', 'texref')):
        b.obj(label, 0x4C, [(0, 'u32', 0x80000000), (8, 'ptr', target)] +
              [(0x10 + 4 * i, 'u32', v) for i, v in enumerate(commands)])
    for label, name, mapper, scale, trans in (('mat0', 'body', 'mapper0', (1.0, 1.0), (0.0, 0.0)),
                                              ('mat1', 'eye', 'mapper1', (0.5, 0.5), (0.25, 0.0))):
        colours = [0.0] * 4 + [1.0] * 8 + [0.0] * 32
        b.obj(label, 0x2D8, [(0, 'u32', 0x08000000), (4, 'raw', b'MTOB'), (0xC, 'ptr', b.string(name)),
                             (0x18, 'u32', 1), (0x24, 'f', colours), (0x168, 'u32', 1),
                             (0x16C + 0x10, 'f', list(scale)), (0x16C + 0x1C, 'f', list(trans)),
                             (0x16C + 0x28, 'f', matrix34(np.eye(4))), (0x274, 'ptr', mapper)])
    b.dict('materials', [('body', 'mat0'), ('eye', 'mat1')])

    b.obj('mesh0', 0x88, [(0, 'u32', 0x01000000), (4, 'raw', b'SOBJ'), (0x18, 'u32', 0), (0x1C, 'u32', 0),
                          (0x20, 'ptr', 'model'), (0x24, 'u8', 1), (0x26, 'u16', 0xFFFF),
                          (0x70, 'ptr', b.string('node_body'))])
    b.obj('mesh1', 0x88, [(0, 'u32', 0x01000000), (4, 'raw', b'SOBJ'), (0x18, 'u32', 1),
                          (0x1C, 'u32', 5 if bad_mesh else 1), (0x20, 'ptr', 'model'), (0x24, 'u8', 0)])
    b.plist('meshes', ['mesh0', 'mesh1'])
    b.plist('shapes', ['shape0', 'shape1'])
    b.obj('model', 0xE4, [(0, 'u32', 0x40000092), (4, 'raw', b'CMDL'), (0xC, 'ptr', b.string('robot')),
                          (0x30, 'f', [1.0, 1.0, 1.0]), (0xB4, 'u32', 2), (0xB8, 'ptr', 'meshes'),
                          (0xBC, 'u32', 2), (0xC0, 'ptr', 'materials'), (0xC4, 'u32', 2), (0xC8, 'ptr', 'shapes'),
                          (0xE0, 'ptr', 'skeleton')])
    out = bytearray(b.finish())
    struct.pack_into('<I', out, 12, len(out))
    return bytes(out)


class CgfxTest(unittest.TestCase):
    def setUp(self):
        self.c = cgfx.Cgfx(make_file())
        self.m = self.c.models[0]

    def test_sections(self):
        self.assertEqual(self.c.names['models'], ['robot'])
        self.assertEqual(self.c.names['textures'], ['skin', 'ref'])
        self.assertEqual(self.c.names['luts'], ['ramp'])
        self.assertEqual(self.c.names['skeletal_animations'], [])

    def test_model(self):
        m = self.m
        self.assertEqual(m.name, 'robot')
        self.assertEqual([(x.shape, x.material, x.visible, x.node_name) for x in m.meshes],
                         [(0, 0, True, 'node_body'), (1, 1, False, '')])
        self.assertEqual([x.name for x in m.materials], ['body', 'eye'])
        self.assertEqual(m.materials[0].mappers[0].texture, 'skin')
        self.assertEqual(m.materials[1].mappers[0].texture, 'skin')        # through the reference
        self.assertEqual((m.materials[0].mappers[0].wrap_s, m.materials[0].mappers[0].wrap_t), ('repeat', 'mirror'))
        self.assertEqual(m.materials[0].mappers[1:], [None, None, None])
        self.assertEqual(m.materials[1].coordinators[0].scale, (0.5, 0.5))
        self.assertEqual(m.materials[1].coordinators[0].translation, (0.25, 0.0))
        self.assertEqual(m.materials[0].colours['diffuse'], (1.0, 1.0, 1.0, 1.0))

    def test_skeleton(self):
        sk = self.m.skeleton
        self.assertEqual([(x.name, x.index, x.parent) for x in sk.bones], [('root', 0, -1), ('arm', 1, 0)])
        for a, b in zip(sk.world(), sk.bind()):
            np.testing.assert_allclose(a, b, atol=1e-6)
        np.testing.assert_allclose(sk.bind()[1][:3, 0], (0, 1, 0), atol=1e-6)   # x turned onto y

    def test_shapes(self):
        s0, s1 = self.m.shapes
        self.assertEqual(s0.count, 4)
        np.testing.assert_allclose(s0.values(cgfx.POSITION)[2], (1, 1, 0))
        np.testing.assert_allclose(s0.values(cgfx.BONE_INDEX), [[0, 1]] * 4)    # the fixed value, every vertex
        self.assertTrue(s0.attributes[cgfx.BONE_INDEX].fixed)
        self.assertEqual(s0.sets[0].bones, [0, 1])
        self.assertEqual(s0.sets[0].skinning, cgfx.SKIN_SMOOTH)
        np.testing.assert_array_equal(s0.sets[0].triangles(), [[0, 1, 2], [0, 2, 3]])
        np.testing.assert_allclose(s1.values(cgfx.POSITION), [[0, 1, 0], [1, 1, 0], [0, 2, 0]])  # shorts x 0.5
        np.testing.assert_array_equal(s1.values(cgfx.BONE_INDEX)[:, 0], [1, 1, 0])

    def test_strip_and_fan(self):
        strip = cgfx.Cgfx(make_file(index_mode=cgfx.STRIP)).models[0].shapes[0].sets[0].triangles()
        np.testing.assert_array_equal(strip, [[0, 1, 2], [2, 1, 3]])
        fan = cgfx.Cgfx(make_file(index_mode=cgfx.FAN)).models[0].shapes[0].sets[0].triangles()
        np.testing.assert_array_equal(fan, [[0, 1, 2], [0, 2, 3]])

    def test_bind_pose(self):
        posed = cgfx.pose(self.m, self.m.skeleton.bind())
        p0 = posed[0][0]
        np.testing.assert_allclose(p0, self.m.shapes[0].values(cgfx.POSITION), atol=1e-6)   # smooth: as stored
        # rigid: in the bone's space -> (0,1,0) on bone 1 = (0,1,0) + Rz90 (0,1,0) = (-1, 1, 0)
        np.testing.assert_allclose(posed[1][0], [[-1, 1, 0], [-1, 2, 0], [0, 2, 0]], atol=1e-6)

    def test_posed(self):
        sk = self.m.skeleton
        local = [x.transform() for x in sk.bones]
        turn = np.eye(4)
        turn[:3, :3] = cgfx.euler_matrix((0, 0, math.pi / 2))     # the arm a further 90 degrees about z
        local[1] = local[1] @ turn
        posed = cgfx.pose(self.m, sk.world(local))[0][0]
        # vertex 1 (0,2,0) fully on the arm: (0,1,0) above its joint -> turned 90 about z -> (-1,1,0)
        np.testing.assert_allclose(posed[0], (0, 0, 0), atol=1e-6)
        np.testing.assert_allclose(posed[1], (-1, 1, 0), atol=1e-6)
        # vertex 2 (1,1,0) half / half: the root keeps (1,1,0), the arm takes it to (0,2,0) -> (0.5, 1.5, 0)
        np.testing.assert_allclose(posed[2], (0.5, 1.5, 0), atol=1e-6)

    def test_texture(self):
        t = self.c.textures['skin']
        self.assertEqual((t.width, t.height, t.format, t.mipmaps), (8, 8, texture.RGBA8, 1))
        rgba = t.rgba()
        self.assertEqual(rgba.shape, (8, 8, 4))
        np.testing.assert_array_equal(rgba[:, 3, 0], np.arange(8) * 30)
        self.assertEqual(self.c.textures['ref'].kind, cgfx.REFERENCE_TEXTURE)
        with self.assertRaises(cgfx.CgfxError):
            self.c.textures['ref'].rgba()

    def test_plain_model(self):
        data = bytearray(make_file())
        at = data.index(b'CMDL') - 4
        struct.pack_into('<I', data, at, 0x40000112)                # a model without a skeleton
        m = cgfx.Cgfx(bytes(data)).models[0]
        self.assertIsNone(m.skeleton)
        self.assertEqual(len(m.meshes), 2)
        with self.assertRaises(cgfx.CgfxError):
            cgfx.pose(m, [])

    def test_errors(self):
        with self.assertRaises(cgfx.CgfxError):
            cgfx.Cgfx(b'CGFX\xfe\xff' + bytes(64))
        with self.assertRaises(cgfx.CgfxError):
            cgfx.Cgfx(make_file(bad_mesh=True)).models
        data = bytearray(make_file())
        data[0x14:0x18] = b'XXXX'
        with self.assertRaises(cgfx.CgfxError):
            cgfx.Cgfx(bytes(data))
        with self.assertRaises(cgfx.CgfxError):
            cgfx.Cgfx(make_file()[:200]).models


if __name__ == '__main__':
    unittest.main()
