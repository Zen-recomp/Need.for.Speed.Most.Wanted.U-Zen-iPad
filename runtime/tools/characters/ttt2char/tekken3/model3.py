"""Tekken 3 fighter models ('3DMK': the A file of a costume slot) and their textures (the TIMs of its C file's part 0)
-> the polygons of a posed model with the game's exact skin sources, triangles oriented by their normals, and an RGBA
atlas of the texture pages they use.

3DMK: u32 records, u32 scale percent (the root motion's: anim3's root x this / 100; the mesh is not scaled),
'3DMK', u32 0, then the records, 0x38 bytes each from +0x10 (pointers are file offsets):
    +0x00 u32       vertex block (0: an empty record)
    +0x04 u32       alternate shapes: ALTERNATES u32 offsets of other vertex blocks of the same topology (0: none);
                    the entries after the real ones repeat the first (head shapes: the mouth opening, the eyes
                    shut; hand shapes). Which one the game shows when is not known.
    +0x08 u32       normal block
    +0x0C u32       primitive lists
    +0x10 u32       UV block
    +0x14 3 x s32   offset from the parent: the local translation is (x, y, -z)
    +0x20 s32       link: the parent's DRAW INDEX (-1: the root / none)
    +0x24 3 x s32   a procedural slot's rest Euler angles x, y, z (low 16 bits; anim3.euler)
    +0x30 u32       1 = present; +0x34 u32 0
Draw index k -> record and matrix slot (Constants.draw: the program's tables); some draw indices also draw the next
record with the same matrix (a second head mesh). World = parent world x local (R = Rp Rl, T = Rp Tl + Tp).
Slots: 0 root, 1 torso, 2 head, 3-6 right clavicle / upper arm / forearm / hand, 7-10 the left ones, 11 pelvis, 12-14
right thigh / shin / foot, 15-17 the left ones, from Constants.procedural on the procedural ones the game drives
itself (a tail: simulated in the game, here held at its rest angles). Slot 0 is the root.

Small integers are packed into u32 words, LSB first, n bits each; a new word is read only when what is left of the
current one is 0 (Reader). The draw keeps two buffers of vertices (a scratch the parts take turns in, and a
persistent one); an item b names entry b / 2 - 1 of a buffer, a 9-bit item has the 'halve' flag at bit 8.
Vertex block:
    u32 save_base                       the first scratch entry the lists below work on: save_base / 2 - 1
    2 x {u32 n; n x 8-bit}              borrowed vertices, appended first: from the scratch, then the persistent
    u32 n; n x {s16 x, y, z, pad}       own vertices, in the part's frame
    u32 n; n x 9-bit                    s1: pers[b] += cur[pos] (halved first if flagged); cur[pos] = pers[b]
    2 x {u32 n; n x 9-bit}              s2: cur[pos] = src[b] + cur[pos] (halved first); src = pers, then cur
    2 x {u32 n; n x 9-bit}              s3: dst[b] = cur[pos] (halved first, and written back); dst = pers, then cur
    u32 n; n x 2-bit                    s4: code != 1 -> cur[pos] halved
`pos` runs on from save_base through s1..s4. So every corner is either rigid (one source) or 0.5 / 0.5 of two
bones' positions; the game averages them on screen, we in 3D (each corner carries its sources).
Normal block: u32 save_base; 2 x {u32 n; n x 8-bit} borrowed (scratch, persistent); u32 n; n x {s16 x, y, z, pad}
(4.12, turned by the part's matrix); 2 x {u32 n; n x 8-bit} saved from scratch entry save_base / 4 - 1 on (to the
persistent buffer, then to the scratch).
Primitive lists: four lists, each u32 n + entries (vertex indices 0-based into the scratch, colour indices 1-based):
    A  flat textured triangle    8 B: w0 = i0, i1, i2 (7 bits at bits 2, 9, 16), bit 24 double-sided, bits 25-31
                                      s7 depth bias; w1 = colour index << 2
    B  flat textured quad        8 B: w0 = i0, i1, i2 and i3 at bits 25-31; w1 = colour (bits 2-8), bit 24
                                      double-sided, bits 25-31 bias
    C  Gouraud textured triangle 8 B: w0 as A; w1 = c0 (bits 2-8), c1 (bits 9-15), c2 (w1 >> 18)
    D  Gouraud textured quad    12 B: w0 as B; w1 = c0, double-sided, bias; w2 = c1, c2 (bits 9-15), c3 (>> 18)
Quads are corners 0, 1, 2, 3 in the PlayStation's strip order: triangles (0, 1, 2) and (1, 3, 2).
UV block: u16 length + attributes (u16: high byte = texture page offset, low byte = CLUT offset); u16 length + UVs
(u16: u | v << 8); then per list A..D: u8 count + count x (u8 attribute index, u8 UV index per corner).

Textures: a texture page = tpage_base + the high byte: x = 64 (tp & 15), y = 256 ((tp >> 4) & 1), depth (tp >> 7) & 3
(0 4-bit, 1 8-bit, 2 15-bit); a CLUT id = clut_base + the low byte: x = 16 (id & 63), y = id >> 6. The fighter's TIMs
go to VRAM with their images at x + tim_x and their CLUTs at y + clut_y (player 1's; the program's numbers). A texel
of colour 0 is transparent. Semi-transparency is not decoded.

Most triangles have the PlayStation's corner order opposite to their decoded normals: Mesh orients
each triangle by them (the game's cull sign and the rest are open).

Axes: game space has y DOWN, the fighter faces -z, his left is +x, 1 unit = 1 mm; AXES (= diag(1, -1, -1)) turns
it into TTT2's (Y up, facing +Z, left +X): points p -> AXES p, rotations R -> AXES R AXES.

Every number of the program this needs (D1: read from the player's hash-pinned program, never stored) comes through
Constants.from_exe(exe).

Written for this project from the files themselves (no third-party code).
"""
import collections
import struct

import numpy as np

from . import anim3

MAGIC = b'3DMK'
HEADER = 0x10
RECORD = 0x38
ALTERNATES = 41                     # entries of an alternate-shape table
TIM_MAGIC = 0x10
VRAM_SIZE = (512, 1024)             # rows, 16-bit columns
PAGE = 256                          # a texture page (and an atlas band) is 256 x 256 texels
AXES = np.diag([1.0, -1.0, -1.0])   # game space -> TTT2's

# where the program (SCES_012.37) keeps them (RAM addresses): the draw loop 0x80035CC0 -> per draw index 0x800358E0
# -> per part 0x80035168 (packets), the TIM upload 0x8003571C
DRAW_COUNT = 0x80035D24             # slti: draw indices
DRAW_RECORDS = 0x8001A05C           # u8 per draw index: its record
DRAW_SLOTS = 0x8001A074             # u8 per draw index: its matrix slot
DRAW_SECOND = 0x8001A044            # u8 per draw index: 1 = the next record is drawn with the same matrix too
PROCEDURAL = 0x800359DC             # slti: draw indices from this one on are procedural
TIM_X = 0x800357DC                  # addiu: added to a TIM image's x
CLUT_Y = 0x800357D8                 # addiu: added to a TIM CLUT's y
CLUT_BASE = 0x800351A4              # lui: player 1's CLUT id base (packet word high half)
TPAGE_BASE = 0x800351AC             # lui: player 1's texture page base


class Constants:
    """The program's numbers the models need; from_exe reads them from the player's program, tests make their own.
        draw            per draw index: (record, slot, second) - second: the next record is drawn with its matrix
        procedural      draw indices from this one on are procedural (the game drives them; rest angles here)
        tim_x, clut_y   where the fighter's TIMs go in VRAM (added to the image's x, the CLUT's y)
        tpage_base, clut_base   added to a polygon's texture page / CLUT offsets"""

    def __init__(self, draw, procedural, tim_x, clut_y, tpage_base, clut_base):
        self.draw = tuple((int(r), int(s), bool(two)) for r, s, two in draw)
        self.procedural = procedural
        self.tim_x, self.clut_y = tim_x, clut_y
        self.tpage_base, self.clut_base = tpage_base, clut_base

    @classmethod
    def from_exe(cls, exe):
        """The numbers from the player's program (an exe.Exe): ValueError when an instruction is not where the pinned
        program has it."""
        n = anim3.immediate(exe, DRAW_COUNT, anim3.OP_SLTI)
        draw = zip(exe.array('B', DRAW_RECORDS, n), exe.array('B', DRAW_SLOTS, n), exe.array('B', DRAW_SECOND, n))
        return cls(draw, anim3.immediate(exe, PROCEDURAL, anim3.OP_SLTI),
                   anim3.immediate(exe, TIM_X, anim3.OP_ADDIU), anim3.immediate(exe, CLUT_Y, anim3.OP_ADDIU),
                   anim3.immediate(exe, TPAGE_BASE, anim3.OP_LUI), anim3.immediate(exe, CLUT_BASE, anim3.OP_LUI))


# ------------------------------------------------------------------------------------------------ 3DMK blocks
def _u16(d, o):
    return struct.unpack_from('<H', d, o)[0]


def _u32(d, o):
    return struct.unpack_from('<I', d, o)[0]


class Reader:
    """Reads the packed lists: words, and items of n bits (a new word only when what is left of the current is 0)."""

    def __init__(self, data, at):
        self.data, self.at = data, at

    def word(self):
        v = _u32(self.data, self.at)
        self.at += 4
        return v

    def items(self, n, bits):
        out, cur, mask = [], 0, (1 << bits) - 1
        for _ in range(n):
            if cur == 0:
                cur = self.word()
            out.append(cur & mask)
            cur >>= bits
        return out

    def counted(self, bits):
        return self.items(self.word(), bits)

    def vectors(self):
        """u32 n; n x {s16 x, y, z, pad} -> (n x 3 int32 array, pads)"""
        n = self.word()
        rows = [struct.unpack_from('<4h', self.data, self.at + 8 * i) for i in range(n)]
        self.at += 8 * n
        return np.array([r[:3] for r in rows], np.int32).reshape(-1, 3), [r[3] & 0xFFFF for r in rows]


VertexBlock = collections.namedtuple('VertexBlock', 'save_base borrow verts pads s1 s2 s3 s4 end')
NormalBlock = collections.namedtuple('NormalBlock', 'save_base borrow normals save end')
# a primitive: kind 'A'..'D', v (vertex indices), c (1-based colour indices: one for the flat kinds), ds (double
# sided), bias (depth bias)
Prim = collections.namedtuple('Prim', 'kind v c ds bias')


def vertex_block(data, at):
    r = Reader(data, at)
    save_base = r.word()
    borrow = [r.counted(8), r.counted(8)]
    verts, pads = r.vectors()
    s1 = r.counted(9)
    s2 = [r.counted(9), r.counted(9)]
    s3 = [r.counted(9), r.counted(9)]
    s4 = r.counted(2)
    return VertexBlock(save_base, borrow, verts, pads, s1, s2, s3, s4, r.at)


def normal_block(data, at):
    r = Reader(data, at)
    save_base = r.word()
    borrow = [r.counted(8), r.counted(8)]
    normals, _ = r.vectors()
    save = [r.counted(8), r.counted(8)]
    return NormalBlock(save_base, borrow, normals, save, r.at)


def _index(w, bit):
    return (w >> bit) & 0x7F


def _bias(w):
    return ((w >> 25) ^ 64) - 64


def primitives(data, at):
    """The four primitive lists -> ([[Prim] x 4], end)."""
    lists = []
    for kind in 'ABCD':
        n = _u32(data, at)
        at += 4
        out = []
        for _ in range(n):
            w0, w1 = struct.unpack_from('<II', data, at)
            v = [_index(w0, 2), _index(w0, 9), _index(w0, 16)]
            if kind in 'BD':
                if (w0 >> 23) & 3:
                    raise ValueError('a quad with bits 23-24 set (0x%08X at 0x%X)' % (w0, at))
                v.append(w0 >> 25)
                ds, bias = bool(w1 & 0x01000000), _bias(w1)
            else:
                ds, bias = bool(w0 & 0x01000000), _bias(w0)
            if kind == 'A':
                if w1 & 3:
                    raise ValueError('a flat triangle colour 0x%08X at 0x%X' % (w1, at))
                c = [w1 >> 2]
            elif kind == 'B':
                c = [_index(w1, 2)]
            elif kind == 'C':
                c = [_index(w1, 2), _index(w1, 9), w1 >> 18]
            else:
                w2 = _u32(data, at + 8)
                c = [_index(w1, 2), _index(w2, 2), _index(w2, 9), w2 >> 18]
            at += 12 if kind == 'D' else 8
            out.append(Prim(kind, v, c, ds, bias))
        lists.append(out)
    return lists, at


def uv_block(data, at, counts):
    """-> (attributes, uvs, per list [(attribute index, [uv index per corner])], end); counts = the primitive lists'
    lengths, which the block must repeat."""
    n = _u16(data, at)
    attrs = [_u16(data, at + 2 + 2 * i) for i in range((n - 2) // 2)]
    at += n
    n = _u16(data, at)
    uvs = [_u16(data, at + 2 + 2 * i) for i in range((n - 2) // 2)]
    at += n
    lists = []
    for corners in (3, 4, 3, 4):
        n = data[at]
        at += 1
        out = []
        for _ in range(n):
            out.append((data[at], list(data[at + 1:at + 1 + corners])))
            at += 1 + corners
        lists.append(out)
    if [len(x) for x in lists] != list(counts):
        raise ValueError('UV lists of %s entries for primitive lists of %s' % ([len(x) for x in lists], list(counts)))
    return attrs, uvs, lists, at


class Part:
    """One record: record, pointers (5), offset (x, y, z as stored), link (parent draw index), rest (3 s32),
    present; when present: vertices (VertexBlock), normals (NormalBlock), prims ([[Prim] x 4]), attrs, uvs, uv_lists,
    alternates (ALTERNATES offsets, or None)."""

    def __init__(self, data, record):
        o = HEADER + record * RECORD
        self.record = record
        self.pointers = struct.unpack_from('<5I', data, o)
        self.offset = struct.unpack_from('<3i', data, o + 0x14)
        self.link = struct.unpack_from('<i', data, o + 0x20)[0]
        self.rest = struct.unpack_from('<3i', data, o + 0x24)
        self.flag = _u32(data, o + 0x30)
        self.present = self.pointers[0] != 0
        self.alternates = None
        if self.present:
            self.vertices = vertex_block(data, self.pointers[0])
            self.normals = normal_block(data, self.pointers[2])
            self.prims, _ = primitives(data, self.pointers[3])
            self.attrs, self.uvs, self.uv_lists, _ = uv_block(data, self.pointers[4], [len(x) for x in self.prims])
            if self.pointers[1]:
                self.alternates = struct.unpack_from('<%dI' % ALTERNATES, data, self.pointers[1])

    def shapes(self):
        """How many alternate shapes the part has (1: none; the table repeats its first entry after the last)."""
        if not self.alternates:
            return 1
        n = 1
        while n < ALTERNATES and self.alternates[n] != self.alternates[0]:
            n += 1
        return n


# the skeleton: per matrix slot, its draw index, record, parent slot (None: on the model's base) and local translation
Joint = collections.namedtuple('Joint', 'draw record parent offset')


class Polygon:
    """A posed primitive: part (record), slot, kind ('A'..'D'), ds, bias, pos (n x 3 world), nrm (n x 3; zero where
    the game has no colour entry), uv (n x 2 texels), tpage, clut (the program's numbers), vidx (vertex indices),
    and with skin information src: per corner [(slot, local xyz, weight)] (rigid: one source; else 0.5 / 0.5)."""
    __slots__ = ('part', 'slot', 'kind', 'ds', 'bias', 'pos', 'nrm', 'uv', 'tpage', 'clut', 'vidx', 'src')


class Model:
    """A 3DMK model: scale_percent, parts [Part], joints {slot: Joint}."""

    def __init__(self, data, constants):
        if len(data) < HEADER or data[8:12] != MAGIC:
            raise ValueError('not a Tekken 3 model (no 3DMK header)')
        self.data, self.constants = bytes(data), constants
        count, self.scale_percent = struct.unpack_from('<II', data, 0)
        if HEADER + count * RECORD > len(data):
            raise ValueError('a 3DMK model of %d records in %d bytes' % (count, len(data)))
        self.parts = [Part(self.data, r) for r in range(count)]
        self.joints = {}
        for k, (r, m, _) in enumerate(constants.draw):
            if r >= count:
                raise ValueError('draw index %d names record %d of %d' % (k, r, count))
            p = self.parts[r]
            if not p.present and p.link < 0 and k >= constants.procedural:
                continue
            parent = None if p.link < 0 else constants.draw[p.link][1]
            self.joints[m] = Joint(k, r, parent, np.array([p.offset[0], p.offset[1], -p.offset[2]], float))

    def slots(self):
        return sorted(self.joints)

    def rest_rotations(self):
        """The procedural slots' rest rotations {slot: 3x3} (what the game starts their simulation from)."""
        out = {}
        for m, j in self.joints.items():
            if j.draw >= self.constants.procedural:
                angles = [((v & 0xFFFF) ^ 0x8000) - 0x8000 for v in self.parts[j.record].rest]
                out[m] = anim3.euler(*angles)
        return out

    def set_shape(self, record, i):
        """Draws part `record` with its alternate shape i (0: the first; Part.shapes() tells how many)."""
        p = self.parts[record]
        p.vertices = vertex_block(self.data, p.alternates[i])

    def fk(self, local=None, root=None):
        """local: {slot: 3x3} (missing: identity); root: (R, T) of the model's base (default: identity). -> world
        {slot: (R, T)}, parents first."""
        local = local or {}
        base = root or (np.eye(3), np.zeros(3))
        world = {}
        for _, m, _ in self.constants.draw:
            if m not in self.joints:
                continue
            j = self.joints[m]
            rp, tp = world[j.parent] if j.parent is not None else base
            world[m] = (rp @ local.get(m, np.eye(3)), rp @ j.offset + tp)
        return world

    def draw_order(self):
        """[(draw index, record, slot)] as the game draws them."""
        out = []
        for k, (r, m, second) in enumerate(self.constants.draw):
            out.append((k, r, m))
            if second:
                out.append((k, r + 1, m))
        return out

    def build(self, world, skin_info=False):
        """The game's draw of every part in 3D: world = {slot: (R, T)} (fk) -> [Polygon]."""
        cur_v, pers_v = [None] * 256, [None] * 256           # entries: (position, [(slot, local, weight)])
        cur_c, pers_c = [None] * 256, [None] * 256
        polys = []

        def half(e):
            return (e[0] / 2.0, [(s, lc, w / 2.0) for (s, lc, w) in e[1]])

        def add(a, b):
            return (a[0] + b[0], a[1] + b[1])

        for _, r, m in self.draw_order():
            p = self.parts[r]
            if not p.present or m not in world:
                continue
            R, T = world[m]
            vb, out = p.vertices, 0
            for ps in range(2):
                src = cur_v if ps == 0 else pers_v
                for b in vb.borrow[ps]:
                    cur_v[out] = src[b // 2 - 1]
                    out += 1
            for v in vb.verts:
                cur_v[out] = (R @ v + T, [(m, v.astype(float), 1.0)])
                out += 1
            pos = vb.save_base // 2 - 1
            for it in vb.s1:
                b, c = it & 0xFF, cur_v[pos]
                if it & 0x100:
                    c = half(c)
                acc = add(pers_v[b // 2 - 1], c) if pers_v[b // 2 - 1] is not None else c
                pers_v[b // 2 - 1] = cur_v[pos] = acc
                pos += 1
            for ps in range(2):
                src = pers_v if ps == 0 else cur_v
                for it in vb.s2[ps]:
                    b, c = it & 0xFF, cur_v[pos]
                    if it & 0x100:
                        c = half(c)
                    cur_v[pos] = add(src[b // 2 - 1], c)
                    pos += 1
            for ps in range(2):
                dst = pers_v if ps == 0 else cur_v
                for it in vb.s3[ps]:
                    b, c = it & 0xFF, cur_v[pos]
                    if it & 0x100:
                        c = half(c)
                        cur_v[pos] = c
                    dst[b // 2 - 1] = c
                    pos += 1
            for code in vb.s4:
                if code != 1:
                    cur_v[pos] = half(cur_v[pos])
                pos += 1
            nb, out = p.normals, 0
            for ps in range(2):
                src = cur_c if ps == 0 else pers_c
                for b in nb.borrow[ps]:
                    cur_c[out] = src[b // 2 - 1]
                    out += 1
            for n in nb.normals:
                cur_c[out] = R @ (n / 4096.0)
                out += 1
            q = nb.save_base // 4 - 1
            for ps in range(2):
                dst = pers_c if ps == 0 else cur_c
                for b in nb.save[ps]:
                    dst[b // 2 - 1] = cur_c[q]
                    q += 1
            for prims, uv_list in zip(p.prims, p.uv_lists):
                for prim, (ai, uvi) in zip(prims, uv_list):
                    attr = p.attrs[ai]
                    corners = [cur_v[i] for i in prim.v]
                    cols = [cur_c[c - 1] for c in prim.c]
                    if len(cols) == 1:
                        cols = cols * len(corners)
                    t = Polygon()
                    t.part, t.slot, t.kind, t.ds, t.bias = r, m, prim.kind, prim.ds, prim.bias
                    t.pos = np.array([c[0] for c in corners])
                    t.nrm = np.array([c if c is not None else np.zeros(3) for c in cols])
                    t.uv = np.array([(p.uvs[i] & 0xFF, p.uvs[i] >> 8) for i in uvi], float)
                    t.tpage = (self.constants.tpage_base + (attr >> 8)) & 0xFFFF
                    t.clut = (self.constants.clut_base + (attr & 0xFF)) & 0xFFFF
                    t.vidx = prim.v
                    t.src = [c[1] for c in corners] if skin_info else None
                    polys.append(t)
        return polys


# ------------------------------------------------------------------------------------------------ triangles
def corners(poly):
    """A polygon's triangles as corner-index triples in the PlayStation's order: (0, 1, 2) and, for a quad,
    (1, 3, 2)."""
    return [(0, 1, 2)] if len(poly.pos) == 3 else [(0, 1, 2), (1, 3, 2)]


def oriented(poly, tri):
    """Triangle `tri` (corner indices) of `poly` in the order whose face normal agrees with its corners' normals
    (the sum of them), and whether that flipped the PlayStation's order."""
    a, b, c = tri
    p = poly.pos[[a, b, c]]
    face = np.cross(p[1] - p[0], p[2] - p[0])
    flip = float(face @ poly.nrm[[a, b, c]].sum(0)) < 0
    return ((a, c, b) if flip else (a, b, c)), flip


def merge_sources(src):
    """A corner's sources with those of one slot merged: [(slot, local xyz, weight)] (in the game's models the
    weights sum to 1: one rigid source, or two halves)."""
    acc = {}
    for s, lc, w in src:
        if s not in acc:
            acc[s] = [lc * 0, 0.0]
        acc[s][0] = acc[s][0] + lc * w
        acc[s][1] += w
    return [(s, lw / w, w) for s, (lw, w) in acc.items()]


Corner = collections.namedtuple('Corner', 'pos nrm uv sources vidx', defaults=(None,))
Triangle = collections.namedtuple('Triangle', 'part slot ds page corners')


class Mesh:
    """Oriented triangles of a posed model (Model.build with skin information): pages [(tpage, clut)] (sorted: the
    atlas bands), triangles [Triangle(part, slot, ds, page index, (Corner x 3))] with each corner's position, normal,
    UV (texels in its page), merged skin sources and vertex index (in its part); flips {double-sided: [kept,
    flipped]}."""

    def __init__(self, polys):
        self.pages = sorted({(t.tpage, t.clut) for t in polys})
        page = {k: i for i, k in enumerate(self.pages)}
        self.triangles = []
        self.flips = {False: [0, 0], True: [0, 0]}
        for t in polys:
            for tri in corners(t):
                order, flip = oriented(t, tri)
                self.flips[t.ds][int(flip)] += 1
                cs = tuple(Corner(t.pos[i], t.nrm[i], t.uv[i], merge_sources(t.src[i]) if t.src else None,
                                  t.vidx[i]) for i in order)
                self.triangles.append(Triangle(t.part, t.slot, t.ds, page[(t.tpage, t.clut)], cs))

    def atlas_uv(self, page, uv):
        """A corner's texel UV in band `page` -> atlas UV (0..1; v down the bands)."""
        n = len(self.pages)
        return uv[0] / float(PAGE), (PAGE * page + uv[1]) / (PAGE * float(n))


# ------------------------------------------------------------------------------------------------ textures
Tim = collections.namedtuple('Tim', 'bpp clut_rect clut rect image end')


def tims(blob):
    """The TIMs one after another in `blob` (the C file's part 0) -> [Tim]: bpp (4, 8, 16, 24), clut_rect
    (x, y, w, h) and clut (h x w uint16) or None, rect and image (h x w uint16 VRAM words)."""
    out, at = [], 0
    while at + 8 <= len(blob) and _u32(blob, at) == TIM_MAGIC:
        flags = _u32(blob, at + 4)
        q = at + 8
        clut_rect = clut = None
        if flags & 8:
            size = _u32(blob, q)
            clut_rect = struct.unpack_from('<4H', blob, q + 4)
            w, h = clut_rect[2:]
            clut = np.frombuffer(blob, '<u2', w * h, q + 12).reshape(h, w)
            q += size
        size = _u32(blob, q)
        rect = struct.unpack_from('<4H', blob, q + 4)
        w, h = rect[2:]
        image = np.frombuffer(blob, '<u2', w * h, q + 12).reshape(h, w)
        out.append(Tim((4, 8, 16, 24)[flags & 3], clut_rect, clut, rect, image, q + size))
        at = q + size
    return out


class Vram:
    """The PlayStation's 1024 x 512 16-bit VRAM with a fighter's TIMs (tims()) placed as the game places player 1's
    (Constants.tim_x / clut_y)."""

    def __init__(self, tim_list, constants):
        self.words = np.zeros(VRAM_SIZE, np.uint16)
        self.bare_palettes = []         # CLUTs (the program's numbers) of TIMs with a palette and no image
        for t in tim_list:
            if t.clut is not None:
                x, y, w, h = t.clut_rect
                self.words[y + constants.clut_y:y + constants.clut_y + h, x:x + w] = t.clut
                if not (t.rect[2] and t.rect[3]):
                    self.bare_palettes.append(((y + constants.clut_y) << 6) | (x // 16))
            x, y, w, h = t.rect
            if w and h:
                self.words[y:y + h, x + constants.tim_x:x + constants.tim_x + w] = t.image

    def texel(self, tpage, clut, u, v):
        """15-bit colours (uint16 array) of texels (u, v) (integer arrays) of texture page `tpage` with CLUT `clut`."""
        px, py, depth = (tpage & 15) * 64, ((tpage >> 4) & 1) * 256, (tpage >> 7) & 3
        cx, cy = (clut & 63) * 16, clut >> 6
        u = np.asarray(u, int) & 255
        v = np.asarray(v, int) & 255
        if depth == 0:
            w = self.words[py + v, (px + u // 4) & 1023]
            return self.words[cy, cx + ((w >> (4 * (u % 4))) & 15)]
        if depth == 1:
            w = self.words[py + v, (px + u // 2) & 1023]
            return self.words[cy, (cx + ((w >> (8 * (u % 2))) & 255)) & 1023]
        return self.words[py + v, (px + u) & 1023]

    def page(self, tpage, clut):
        """One 256 x 256 page as RGBA (uint8): 5-bit channels widened, colour 0 transparent."""
        uu, vv = np.meshgrid(np.arange(PAGE), np.arange(PAGE))
        col = self.texel(tpage, clut, uu.ravel(), vv.ravel()).reshape(PAGE, PAGE).astype(np.int32)
        img = np.zeros((PAGE, PAGE, 4), np.uint8)
        for ch, shift in enumerate((0, 5, 10)):
            c5 = (col >> shift) & 31
            img[..., ch] = (c5 << 3) | (c5 >> 2)
        img[..., 3] = np.where(col == 0, 0, 255)
        return img

    def atlas(self, pages):
        """The pages [(tpage, clut)] stacked into one RGBA image (256 x 256 bands, top to bottom)."""
        return np.concatenate([self.page(tp, cl) for tp, cl in pages]) if pages else np.zeros((0, PAGE, 4), np.uint8)
