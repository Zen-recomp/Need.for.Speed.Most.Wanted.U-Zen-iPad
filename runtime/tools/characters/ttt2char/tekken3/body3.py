"""A Tekken 3 fighter's model (one costume: Gon's c1, or c2 for the 2P look and the chooser's second outfit) -> the
added fighter's TTT2 model (.nud) and textures (.nut), bound to the pack skeleton (skeleton3.py, the contract).

1. Mesh: the model is posed into the pack's T-pose (skeleton3.tpose: the same slot rotations and root for every
   costume, so every costume fits the one skeleton) and built with the game's exact skin sources (model3: each
   corner rigid on one slot or 0.5 / 0.5 of two); triangles are oriented by their normals (model3.Mesh; TTT2's front
   faces are counter-clockwise about the normal), positions and normals turned into TTT2's axes. A corner without
   a normal (a flat-shaded primitive without colour entries) takes its triangle's. Skin weights:
   skeleton3.weights (each slot's share to its bone, the tail's spread along the tail bones).
2. Textures: the PlayStation's texture pages, CLUT-decoded (model3.Vram), with colour 0 transparent. Each page's
   used texels are cut into charts (triangles whose texel boxes, GUTTER texels round them, overlap) and the charts
   packed into atlases BIN texels wide (shelves, tallest first), then each atlas is upscaled UPSCALE times with
   nearest neighbour so that TTT2's filtering keeps the PlayStation's texels crisp. Triangles that sample colour 0
   anywhere (cut-outs) get their own atlases and an alpha-tested material; the colours under transparent texels are
   filled from their neighbours (no black seams under filtering and mips). Atlases are BC1 (opaque) or BC3 (cut-outs),
   at most 3 mip levels (convert/model.py's MIPS), none under MIN_SIDE texels.
3. Materials: a copy of the donor's skin material (the definition's TEMPLATES, convert/model.py's load_templates: the
   'skin' template; 'skin_alpha' gives the alpha test of the cut-out material when present) with the atlas in slot 0,
   a flat normal map in a normal-map slot, and flat textures of the template's own average colour in the others
   (convert/model.py's rule). The PlayStation has no specular; lighting comes from TTT2 on the decoded normals.
One mesh (MESH_NAME, bound as a whole to the hips' bone) holds the whole body; one polygon per atlas.
Texture ids from `first` up (convert/model.py: GIDX_BASE + SLOT_GIDX x the fighter's place); a second costume of the
same fighter takes ids of its own (COSTUME_GIDX) so both can be in one fight (a mirror match).

Written for this project (no third-party code).
"""
import collections
import copy

import numpy as np

from ..convert import model as cmodel, strips
from ..ttt2 import nud, nut
from . import model3, skeleton3

AXES = model3.AXES
PAGE = model3.PAGE
GUTTER = 2                          # texels of the page kept round each chart (filtering and mips read past edges)
BIN = 256                           # an atlas's width in PlayStation texels (x UPSCALE = 1024)
UPSCALE = 4                         # nearest-neighbour upscale of the atlases
MIN_SIDE = 32                       # an atlas side in PlayStation texels at least (its smallest mip >= 32 texels)
COSTUME_GIDX = 0x800                # texture ids of a fighter's second costume: after the first's
MESH_NAME = '%s_body'
OPAQUE, CUTOUT = 0, 1


def bind_polys(model, tp):
    """The model's polygons (model3.Polygon, skin information on) posed into the T-pose tp (skeleton3.tpose of the
    pack skeleton's model: the same slot rotations and root)."""
    return model.build(model.fk(tp.local, root=tp.base), skin_info=True)


# ------------------------------------------------------------------------------------------------ texels
def covered_texels(uv):
    """The texels (u, v) a triangle with texel UVs `uv` (3, 2) samples: centres inside it, and its corners'."""
    uv = np.asarray(uv, np.float64)
    u0, v0 = np.floor(uv.min(0)).astype(int)
    u1, v1 = np.ceil(uv.max(0)).astype(int)
    gx, gy = np.meshgrid(np.arange(u0, u1 + 1) + 0.5, np.arange(v0, v1 + 1) + 0.5)
    a, b, c = uv
    den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
    pts = set()
    if abs(den) > 1e-9:
        w0 = ((b[1] - c[1]) * (gx - c[0]) + (c[0] - b[0]) * (gy - c[1])) / den
        w1 = ((c[1] - a[1]) * (gx - c[0]) + (a[0] - c[0]) * (gy - c[1])) / den
        w2 = 1 - w0 - w1
        m = (w0 >= -0.02) & (w1 >= -0.02) & (w2 >= -0.02)
        pts = set(zip(np.floor(gx[m]).astype(int).tolist(), np.floor(gy[m]).astype(int).tolist()))
    for p in uv:
        pts.add((min(int(p[0]), PAGE - 1), min(int(p[1]), PAGE - 1)))
    return {(u, v) for u, v in pts if 0 <= u < PAGE and 0 <= v < PAGE}


def cutout(uv, page):
    """Whether a triangle samples a transparent texel (alpha 0) of its page (RGBA, PAGE x PAGE)."""
    return any(page[v, u, 3] == 0 for u, v in covered_texels(uv))


Chart = collections.namedtuple('Chart', 'kind page box tris')        # box: (u0, v0, u1, v1) inclusive texels


def charts(triangles, kinds, gutter=GUTTER):
    """triangles [(page, uv (3, 2))], kinds [OPAQUE / CUTOUT] -> [Chart]: per (kind, page), the triangles whose texel
    boxes, `gutter` round them, overlap, merged; each chart's box `gutter` round its texels, inside the page."""
    groups = collections.defaultdict(list)
    for i, ((page, uv), kind) in enumerate(zip(triangles, kinds)):
        uv = np.asarray(uv, np.float64)
        u0, v0 = np.floor(uv.min(0)).astype(int)
        u1, v1 = np.minimum(np.ceil(uv.max(0)).astype(int), PAGE - 1)
        groups[(kind, page)].append([i, (max(u0 - gutter, 0), max(v0 - gutter, 0),
                                         min(u1 + gutter, PAGE - 1), min(v1 + gutter, PAGE - 1))])
    out = []
    for (kind, page), items in sorted(groups.items()):
        boxes = [list(b) for _, b in items]
        members = [[i] for i, _ in items]
        merged = True
        while merged:
            merged = False
            for a in range(len(boxes)):
                for b in range(a + 1, len(boxes)):
                    A, B = boxes[a], boxes[b]
                    if A[0] <= B[2] and B[0] <= A[2] and A[1] <= B[3] and B[1] <= A[3]:
                        boxes[a] = [min(A[0], B[0]), min(A[1], B[1]), max(A[2], B[2]), max(A[3], B[3])]
                        members[a] += members[b]
                        del boxes[b], members[b]
                        merged = True
                        break
                if merged:
                    break
        for box, m in zip(boxes, members):
            out.append(Chart(kind, page, tuple(box), sorted(m)))
    return out


def pack(boxes, width=BIN):
    """Shelf packing of boxes [(u0, v0, u1, v1)] (inclusive) into atlases at most `width` texels wide -> ([(atlas, x,
    y)] per box, [(width, height)] per atlas: sides powers of two, MIN_SIDE or more)."""
    order = sorted(range(len(boxes)), key=lambda i: (-(boxes[i][3] - boxes[i][1]), -(boxes[i][2] - boxes[i][0]), i))
    place = [None] * len(boxes)
    atlases = []                      # [shelves: [y, height, x used]]
    for i in order:
        w, h = boxes[i][2] - boxes[i][0] + 1, boxes[i][3] - boxes[i][1] + 1
        if w > width or h > PAGE:
            raise ValueError('a chart of %d x %d texels is larger than an atlas' % (w, h))
        done = False
        for a, shelves in enumerate(atlases):
            for s in shelves:
                if s[1] >= h and s[2] + w <= width:
                    place[i] = (a, s[2], s[0])
                    s[2] += w
                    done = True
                    break
            if not done:
                top = shelves[-1][0] + shelves[-1][1]
                if top + h <= PAGE:
                    shelves.append([top, h, w])
                    place[i] = (a, 0, top)
                    done = True
            if done:
                break
        if not done:
            atlases.append([[0, h, w]])
            place[i] = (len(atlases) - 1, 0, 0)
    sizes = []
    for shelves in atlases:
        used = shelves[-1][0] + shelves[-1][1]
        h = MIN_SIDE
        while h < used:
            h *= 2
        w = MIN_SIDE                                    # narrower when the charts leave columns empty
        while w < max(s[2] for s in shelves):
            w *= 2
        sizes.append((min(w, width), h))
    return place, sizes


def fill_under(rgba):
    """The colours of transparent texels (alpha 0) filled from their nearest opaque neighbours (grown a texel at a
    time; alpha kept)."""
    img = np.asarray(rgba, np.uint8).copy()
    known = img[..., 3] > 0
    if known.all() or not known.any():
        return img
    rgb = img[..., :3].astype(np.float64)
    while not known.all():
        acc = np.zeros(rgb.shape)
        cnt = np.zeros(known.shape)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
            k = np.roll(np.roll(known, dy, 0), dx, 1)
            c = np.roll(np.roll(rgb, dy, 0), dx, 1)
            # no wrap round the image's edges
            if dy == -1:
                k[-1, :] = False
            if dy == 1:
                k[0, :] = False
            if dx == -1:
                k[:, -1] = False
            if dx == 1:
                k[:, 0] = False
            acc += c * k[..., None]
            cnt += k
        new = (~known) & (cnt > 0)
        if not new.any():
            break
        rgb[new] = acc[new] / cnt[new][:, None]
        known = known | new
    img[..., :3] = np.clip(rgb + 0.5, 0, 255).astype(np.uint8)
    return img


def upscale(rgba, k=UPSCALE):
    return np.repeat(np.repeat(np.asarray(rgba, np.uint8), k, 0), k, 1)


class Atlas:
    """The model's texels packed: images [RGBA (h, w, 4), not upscaled], kinds [OPAQUE / CUTOUT] per image, and
    per triangle (image, uv (3, 2) in 0..1, v down)."""

    def __init__(self, triangles, kinds, page_images):
        """triangles [(page index, texel uv (3, 2))], kinds per triangle, page_images [RGBA PAGE x PAGE]."""
        cs = charts(triangles, kinds)
        self.images, self.kinds, self.tri = [], [], [None] * len(triangles)
        for kind in (OPAQUE, CUTOUT):
            mine = [c for c in cs if c.kind == kind]
            if not mine:
                continue
            place, sizes = pack([c.box for c in mine])
            first = len(self.images)
            for w, h in sizes:
                self.images.append(np.zeros((h, w, 4), np.uint8))
                self.kinds.append(kind)
            for c, (a, x, y) in zip(mine, place):
                u0, v0, u1, v1 = c.box
                self.images[first + a][y:y + v1 - v0 + 1, x:x + u1 - u0 + 1] = page_images[c.page][v0:v1 + 1, u0:u1 + 1]
                for t in c.tris:
                    uv = np.asarray(triangles[t][1], np.float64)
                    h, w = self.images[first + a].shape[:2]
                    self.tri[t] = (first + a, np.stack([(uv[:, 0] - u0 + x) / w, (uv[:, 1] - v0 + y) / h], 1))
        for i, kind in enumerate(self.kinds):
            img = fill_under(self.images[i])
            if kind == OPAQUE:
                img[..., 3] = 255
            self.images[i] = img


# ------------------------------------------------------------------------------------------------ the model
def _tangents(pos, nrm, uv, tris):
    """Per-vertex tangent (+dP/du) and bitangent (-dP/dv) as convert/model.py makes them."""
    n = len(pos)
    a, b, c = tris.T
    e1, e2 = pos[b] - pos[a], pos[c] - pos[a]
    du1, dv1 = uv[b, 0] - uv[a, 0], uv[b, 1] - uv[a, 1]
    du2, dv2 = uv[c, 0] - uv[a, 0], uv[c, 1] - uv[a, 1]
    det = du1 * dv2 - du2 * dv1
    ok = np.abs(det) > 1e-12
    dPdu = (e1 * dv2[:, None] - e2 * dv1[:, None]) / np.where(ok, det, 1)[:, None]
    dPdv = (e2 * du1[:, None] - e1 * du2[:, None]) / np.where(ok, det, 1)[:, None]
    tu, tv = np.zeros((n, 3)), np.zeros((n, 3))
    for col in (a, b, c):
        np.add.at(tu, col[ok], dPdu[ok])
        np.add.at(tv, col[ok], dPdv[ok])
    tan = tu - nrm * (tu * nrm).sum(1, keepdims=True)
    bad = np.linalg.norm(tan, axis=1) < 1e-9
    if bad.any():                                    # any direction square to the normal
        alt = np.where(np.abs(nrm[bad, 0:1]) < 0.9, [[1.0, 0, 0]], [[0, 1.0, 0]])
        tan[bad] = alt - nrm[bad] * (alt * nrm[bad]).sum(1, keepdims=True)
    tan /= np.maximum(np.linalg.norm(tan, axis=1, keepdims=True), 1e-9)
    bit = np.cross(nrm, tan)
    bit *= np.where((bit * -tv).sum(1) >= 0, 1.0, -1.0)[:, None]
    return tan, bit


def _material(template, ids, bank, alpha_from=None):
    mat, vtype, slots = template
    mat = copy.deepcopy(mat)
    if alpha_from is not None:
        for key in ('alpha_test', 'alpha_func', 'ref'):
            mat[key] = alpha_from[key]
    out = []
    for i, slot in enumerate(slots):
        if i == 0:
            out.append(ids)
        elif cmodel.normal_slot(slot):
            out.append(bank.constant((0, 128, 0, 128), 2))
        else:
            mean = slot['mean'] if slot['mean'] is not None else np.array([128, 128, 128, 255])
            out.append(bank.constant(tuple(int(x) for x in mean), slot['fmt']))
    for t, gid in zip(mat['textures'], out):
        t['id'] = gid
    return mat, vtype


def convert(model, vram, bon, tp, templates, code='gon', first=cmodel.GIDX_BASE, log=print, face_weights=None,
            face_layer=None):
    """(.nud bytes, .nut bytes, info) of a Tekken 3 model (model3.Model) and its textures (model3.Vram) bound to the
    pack skeleton `bon` (skeleton3.build's) in its T-pose tp; templates: convert/model.py load_templates' result
    with a 'skin' template (and optionally 'skin_alpha'); first: the first texture id; face_weights:
    {(part, vertex index): {face joint name: share}} (face3.tekken3_rig's weights of this model): those corners' head
    weight shared with the face joints; face_layer: the rig's closed-eye layer of this model (face3.eye_layers),
    drawn as polygons of its own atlases after the body's (whose atlases, texture ids and polygons it leaves as they
    are)."""
    polys = bind_polys(model, tp)
    mesh = model3.Mesh(polys)
    page_images = [vram.page(*p) for p in mesh.pages]
    tris = [(t.page, np.array([c.uv for c in t.corners], np.float64)) for t in mesh.triangles]
    kinds = [CUTOUT if cutout(uv, page_images[p]) else OPAQUE for p, uv in tris]
    atlas = Atlas(tris, kinds, page_images)
    slot_bones, tail_bones = skeleton3.skin_bones(bon)
    tail_slots = skeleton3.tail_slots(model)
    bone_index = skeleton3.names(bon)
    bank = cmodel.TextureBank(first)
    template = templates['skin']
    alpha_from = templates['skin_alpha'][0] if 'skin_alpha' in templates else None
    if alpha_from is None and CUTOUT in atlas.kinds:
        log('  no cut-out template (skin_alpha): the cut-out triangles are drawn solid')
    images = []
    for img, kind in zip(atlas.images, atlas.kinds):
        images.append(bank.add(('atlas', len(images)), upscale(img), 2 if kind == CUTOUT else 0))
    vt = template[1] if (template[1] & 0xF0) == 0x10 else 0x13
    groups = [(mesh, atlas, images)]
    if face_layer:
        from . import face3
        lmesh = model3.Mesh(face3.eye_layer_polys(polys, face_layer))
        lpages = [vram.page(*p) for p in lmesh.pages]
        ltris = [(t.page, np.array([c.uv for c in t.corners], np.float64)) for t in lmesh.triangles]
        if ltris:
            latlas = Atlas(ltris, [CUTOUT if cutout(uv, lpages[p]) else OPAQUE for p, uv in ltris], lpages)
            groups.append((lmesh, latlas, []))
    work = []
    for g in groups:
        per_image = collections.defaultdict(list)
        for k, t in enumerate(g[0].triangles):
            per_image[g[1].tri[k][0]].append(k)
        work += [(g, a, per_image[a]) for a in sorted(per_image)]
    polys_out, allpos = [], []
    for (g_mesh, g_atlas, g_images), a, ks in work:
        if not g_images:                # (the layer's textures: after every one of the body's)
            g_images.extend(bank.add(('eye layer', i), upscale(img), 2 if kind == CUTOUT else 0)
                            for i, (img, kind) in enumerate(zip(g_atlas.images, g_atlas.kinds)))
        keys, verts_of = {}, []
        tri_idx = []
        for k in ks:
            t = g_mesh.triangles[k]
            pos = np.array([AXES @ c.pos for c in t.corners])
            face = np.cross(pos[1] - pos[0], pos[2] - pos[0])
            face = face / max(np.linalg.norm(face), 1e-12)
            row = []
            for j, c in enumerate(t.corners):
                n = AXES @ np.asarray(c.nrm, np.float64)
                n = n / np.linalg.norm(n) if np.linalg.norm(n) > 1e-9 else face
                w = skeleton3.weights(c.sources, pos[j], slot_bones, tail_bones, tp.tail, tail_slots)
                if face_weights:
                    from . import face3
                    w = face3.reweigh_corner(w, face_weights, (t.part, c.vidx), slot_bones[skeleton3.HEAD],
                                             bone_index)
                top = sorted(w.items(), key=lambda x: (-x[1], x[0]))[:4]
                s = sum(x for _, x in top)
                bones = [b for b, _ in top] + [top[0][0]] * (4 - len(top))
                wts = [x / s for _, x in top] + [0.0] * (4 - len(top))
                uv = g_atlas.tri[k][1][j]
                key = (tuple(np.round(pos[j], 3)), tuple(np.round(n, 4)), tuple(np.round(uv, 6)), tuple(bones),
                       tuple(np.round(wts, 4)))
                if key not in keys:
                    keys[key] = len(verts_of)
                    verts_of.append((pos[j], n, uv, bones, wts))
                row.append(keys[key])
            if len(set(row)) == 3:
                tri_idx.append(row)
        tri_idx = np.array(tri_idx, np.int64)
        pos = np.array([v[0] for v in verts_of])
        nrm = np.array([v[1] for v in verts_of])
        uv = np.array([v[2] for v in verts_of])
        tan, bit = _tangents(pos, nrm, uv, tri_idx)
        verts = np.zeros(len(verts_of), nud.vertex_dtype(vt, 0x10))
        verts['pos'] = pos
        if 'pw' in verts.dtype.names:
            verts['pw'] = 100.0
        verts['nrm'][:, :3] = nrm
        verts['nrm'][:, 3] = 1.0
        if 'tan' in verts.dtype.names:
            verts['tan'][:, :3] = tan
            verts['tan'][:, 3] = 1.0
            verts['bitan'][:, :3] = bit
            verts['bitan'][:, 3] = 1.0
        verts['bones'] = np.array([v[3] for v in verts_of])
        verts['w'] = np.array([v[4] for v in verts_of])
        verts['uv'][:, 0, :] = uv
        strip = strips.stripify(tri_idx)
        if not strips.check(tri_idx, strip) or len(strip) >= 0x10000:
            raise ValueError('could not make triangle strips for atlas %d' % a)
        mat, _ = _material(template, g_images[a], bank, alpha_from if g_atlas.kinds[a] == CUTOUT else None)
        polys_out.append(dict(vtype=vt, uvtype=0x10, pflag=4, tail=bytes(12), indices=np.array(strip, np.uint16),
                              verts=verts, materials=[mat]))
        allpos.append(pos)
    allp = np.concatenate(allpos)
    sph = nud.bounding_sphere(allp)
    hips = skeleton3.names(bon)['KOSHI_jnt']
    meshes = [dict(name=MESH_NAME % code, sphere=sph, center=sph[:3], sort_bias=0.0, zero=0, boneflag=0x2c,
                   singlebind=hips, polys=polys_out)]
    nmodel = dict(version=0x0201, sphere=sph, bone_first=None, meshes=meshes)
    info = dict(triangles=len(mesh.triangles), vertices=len(allp), atlases=[img.shape[:2] for img in atlas.images],
                kinds=list(atlas.kinds), cutout_triangles=kinds.count(CUTOUT), pages=len(mesh.pages),
                texture_bytes=sum(len(m) for t in bank.textures for m in t['mips']))
    log('  model: %d triangles, %d vertices, %d atlases %s, %d cut-out triangles, %d KB of textures' % (
        info['triangles'], info['vertices'], len(atlas.images),
        ', '.join('%dx%d' % (w * UPSCALE, h * UPSCALE) for h, w in info['atlases']), info['cutout_triangles'],
        info['texture_bytes'] // 1024))
    return nud.write(nmodel), nut.write(bank.textures), info
