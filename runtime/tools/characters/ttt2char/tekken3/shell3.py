"""A shell on the back of a Tekken 3 fighter drawn in his 3DS look (look3ds.py), for the costume whose Tekken 3 model
wears one where the 3DS game has none (Gon's second costume). The shell is a TTT2 fighter's own (the definition's
LOOK_3DS['shell']: a TTT2 fighter code), read from the player's TTT2 at import time, made the size of the Tekken 3
costume's shell, wrapped onto the look's back and skinned as the back under it.
Only the 3DS look gets it: the Tekken 3 look keeps the second costume of its own model.

Which polygons (find()). Every item model of the fighter's item database (any costume or item); of its polygons, those
every vertex of which is skinned only to the spine (the bone of the torso slot, skeleton3.SLOT_BONE, and its ancestors
below the root slot's bone) with at least BEHIND of their vertices behind the chest joint (the torso slot's bone): a
thing worn on the back. The shell is the model with the most vertices in such polygons. Its textures are found by
their ids in the fighter's texture pack (convert/wardrobe.py finds the packs by structure) or its own texture file.

The Tekken 3 shell (t3_shell()). The second costume's triangles (the fighter's T-pose, TTT2 space) farther than FAR on
average from the first costume's surface: what the second costume wears over the first's body; the shell is those on
the slot that carries most of them, and of them the part behind the body (the box of their points behind the middle of
the first costume's body, z < 0).

Size and place (put_on(), fit_outline(), conform(), hug()). The shell's box is mapped onto the Tekken 3 shell's box
axis by axis: across and up onto it, its depth in proportion (the geometric mean of the other two scales).
Seen from behind it is then brought in to the look's back (fit_outline()): per angle round the shell's middle (BINS
of them) its outline is brought in to the convex hull of the look's body and legs seen from behind, OUTLINE_ROOM mm
out (never widened): a factor on the distance from the middle, whole at the outline, faded in from the middle (a
smooth step of the distance over the outline's there), smoothed round the outline: a shell made for a broad back
narrows over his narrow chest without a pinch; a small piece (a spike: a welded part with less than PIECE of its
polygon's triangles) moves whole, by its middle's move; the normals turn with the map.
Then it is wrapped onto the look's back (the body, head and legs: the trunk the shell rests on), seen from behind on
a grid of CELL mm: per cell the shell is moved along z by the distance from its side nearest the body (its front
plate) to the trunk's back-most surface facing backward (at least FACING: not his sides, nor his front seen through
the opening the tail leaves by) less SKIN (cells off that back take their nearest's); of the distances the largest
field under them whose slope is at most SLOPE (no triangle of the shell turns over where his back steps, as at his
narrow chest), smoothed (BLUR passes, never more forward than that): the flat shell of a broad back follows his round
one, neither floating off it nor sinking in; the normals turn with the bend; a piece moves whole, by the distance at
its middle.
Last its edge is laid on his body (hug()): per angle round its middle, of the shell's points out to EDGE of the
outline the one nearest the body (his body and legs, their surface facing sideways or back: normal's share along z at
most SIDE; not his head, which turns, nor his arms) is moved onto the body's surface plus SKIN along its normal; the
moves smoothed round the outline (EDGE_BLUR passes), their part across (x, y) at most BAND / FOLD; every point moves
by its angle's move times a weight, 1 at the outline and down to 0 BAND mm inside it (a smooth step): the rim lies on
his shoulders, sides and hips, curled forward onto them, the dome inside keeps its shape, nothing folds over; pieces
move whole.

The tail's way out (way_out()). The look's tail leaves the body where the shell is: its points behind the shell's
front seen from behind (where the tail is in or behind the shell); their convex hull seen from behind, carried down
past the shell's bottom edge and widened by ROOM mm, is cut out of the shell: a triangle across its edge is cut along
it (new corners on its cut sides: positions, normals and uv between their ends), the triangles inside left out; the
pieces go in groups (pieces whose boxes overlap: a spike and the ring it stands in), a group left out whole when its
middle is in the way, else kept whole (no spike without its ring, no ring's place bare): a smooth U round the tail, as
wide and as high as the tail where it leaves him.

Skin (back_skin(), skin_of()). The look's body bends at the back (Tekken 3 turns his torso against his hips and his
head against his torso far, in his stance alone), so a shell rigid on one slot would float off his back or sink into
it: the shell takes the skin of the back under it, seen from behind (the trunk's back-most triangle over each cell,
its corners' slots by their barycentric weights; cells off the trunk take their nearest's; BLUR passes), every slot
carried by its spine slot (SPINE: the torso or the hips; the head and the arms hang from the torso, the legs and the
tail from the hips: the shell bends as his back does, the limbs and tail move out of and under it), smoothed over the
shell (SMOOTH_STEPS steps over its points within SMOOTH_REACH of its height); each piece on its points' mean (a spike
stays whole).

Colour: the shell keeps its own textures and material (its colour palette off, as the skin template has it:
gloves3.material).

Written for this project (no third-party code).
"""
import copy

import numpy as np

from ..convert import itemdb, wardrobe
from ..ttt2 import bone, bxml, nud
from ..ttt2.archive import key_of, member_key
from . import gloves3, look3ds, model3, skeleton3

AXES = model3.AXES
BEHIND = 0.9                        # a polygon worn on the back: at least this share of its vertices behind the chest
FAR = 10.0                          # mm: a second costume's triangle this far from the first's surface is worn over it
SAMPLES = 3                         # t3_shell(): points per triangle side (a barycentric grid) for the distances
SKIN = 4.0                          # mm the shell's front plate is kept off the look's back (conform())
CELL = 8.0                          # mm: conform()'s grid seen from behind
FACING = 0.5                        # conform(): the back = the trunk's triangles facing backward at least this much
                                    # (their normal's share along -z): not his sides, not his front seen through an
                                    # opening (where the tail leaves the body)
BLUR = 6                            # conform(): smoothing passes over the offsets
SLOPE = 2.0                         # conform(): the offsets' steepest slope (mm per mm across)
BINS = 72                           # fit_outline(), hug(): angles round the shell's middle seen from behind
OUTLINE_ROOM = 10.0                 # mm: fit_outline(): the outline kept this far out of the hull of his body and legs
EDGE = 0.9                          # hug(): the edge = the points at least this share of the outline's distance out
SIDE = 0.2                          # hug(): the body's surface the edge rests on faces sideways or back (normal z <=)
EDGE_BLUR = 3                       # hug(): smoothing passes of the edge's moves round the outline
BAND = 100.0                        # mm: hug(): the edge's move fades out this far inside the outline
FOLD = 1.6                          # hug(): the edge's move across at most BAND / FOLD (the fade's steepest slope is
                                    # 1.5 / BAND: the band never folds over)
ROOM = 20.0                         # mm: way_out(): the tail's way out this much wider than the tail
PIECE = 0.2                         # a welded part of a shell polygon with fewer triangles than this share is a piece
SMOOTH_STEPS = 3                    # skin_of(): smoothing steps over the shell
SMOOTH_REACH = 0.06                 # ... over its points within this share of its height
NAME = 'shell'                      # the shell's meshes in the look: texture names (NAME, polygon number)


class Shell:
    """A TTT2 fighter's shell: parts [gloves3.Part] (its polygons, the fighter's bind, TTT2 space), chest (its chest
    joint, the torso slot's bone, (3,))."""

    def __init__(self, parts, chest):
        self.parts, self.chest = parts, np.asarray(chest, np.float64)


# ------------------------------------------------------------------------------------------------ the donor's shell
def spine_bones(bon):
    """The spine of a TTT2 skeleton: the torso slot's bone and its ancestors below the root slot's bone -> (bones,
    the torso slot's bone)."""
    idx = skeleton3.names(bon)
    parents = list(bon['parent'])
    top, root = idx[skeleton3.SLOT_BONE[skeleton3.TORSO]], idx[skeleton3.SLOT_BONE[skeleton3.ROOT_SLOT]]
    out, b = set(), top
    while b >= 0 and b != root:
        out.add(b)
        b = parents[b]
    return out, top


def back_polys(model, spine, chest_z):
    """The polygons of a NUD model (nud.read) worn on the back (the rule above): every vertex skinned only to bones in
    `spine`, at least BEHIND of them behind chest_z."""
    out = []
    for mesh in model['meshes']:
        for poly in mesh['polys']:
            v = poly['verts']
            if not len(v) or 'bones' not in v.dtype.names or not poly['materials']:
                continue
            b = np.asarray(v['bones'], np.int64)
            w = np.asarray(v['w'], np.float64)
            used = set(np.unique(b[w > 0]).tolist())
            if not used or not used <= spine:
                continue
            z = np.asarray(v['pos'], np.float64).reshape(-1, 3)[:, 2]
            if (z < chest_z).mean() >= BEHIND:
                out.append(poly)
    return out


def find(archives, code, log=print):
    """The shell of TTT2 fighter `code` (the rule above) -> Shell, or None (said in one line)."""
    if not code:
        return None
    try:
        db = bxml.parse(archives.read_name(code + '.xml'))[0]
        bon = bone.read(archives.read_name(code + '.bon'))
    except (KeyError, ValueError, AssertionError) as error:
        log('%s: no shell (%s\'s files cannot be read: %s)' % (look3ds.LOG_PREFIX, code, error))
        return None
    model_pack, texture_pack = wardrobe.source_packs(archives, db, bon)[:2]
    if model_pack is None:
        log('%s: no shell (%s\'s part models were not found in the game)' % (look3ds.LOG_PREFIX, code))
        return None
    spine, top = spine_bones(bon)
    W = bone.world_matrices(bon)
    chest = W[top][:3, 3].astype(np.float64)
    best, seen = [], set()
    for inst in db['children']:
        for g in itemdb.groups(inst):
            a = dict(g['attrs'])
            if 'mi' not in a or int(a['mi']) in seen:
                continue
            seen.add(int(a['mi']))
            try:
                polys = back_polys(nud.read(archives.read(member_key(model_pack, int(a['mi'])))), spine, chest[2])
            except (KeyError, ValueError, AssertionError):
                continue
            if sum(len(p['verts']) for p in polys) > sum(len(p['verts']) for p in best):
                best = polys
    if not best:
        log('%s: no shell (%s has nothing worn on the back)' % (look3ds.LOG_PREFIX, code))
        return None

    def sources():
        if archives.has(key_of(code + '.nut')):
            yield archives.read_name(code + '.nut')
        if texture_pack is not None:
            for i in range(gloves3.MEMBERS):
                key = member_key(texture_pack, i)
                if not archives.has(key):
                    break
                yield archives.read(key)
    ids = [t['id'] for p in best for t in p['materials'][0]['textures']]
    found = gloves3._textures(archives, ids, sources())
    parts = []
    for p in best:
        mat = p['materials'][0]
        if any(t['id'] not in found for t in mat['textures']):
            log('%s: a shell polygon of %s left out (its textures are not in the game)' % (look3ds.LOG_PREFIX, code))
            continue
        v = p['verts']
        part = gloves3.Part()
        part.pos = np.asarray(v['pos'], np.float64).reshape(-1, 3)
        part.nrm = np.asarray(v['nrm'], np.float64)[:, :3] if 'nrm' in v.dtype.names else np.zeros_like(part.pos)
        part.uv = np.asarray(v['uv'], np.float64)[:, 0, :] if 'uv' in v.dtype.names else np.zeros((len(v), 2))
        part.tris = np.array(nud.strip_to_tris(p['indices']), np.int64).reshape(-1, 3)
        part.material = copy.deepcopy(mat)
        part.textures = [found[t['id']] for t in mat['textures']]
        props = dict(mat['props'])
        part.palette = len(props.get(gloves3.PALETTE, ())) >= 4 and props[gloves3.PALETTE][3] > 0
        parts.append(part)
    if not parts:
        return None
    return Shell(parts, chest)


# ------------------------------------------------------------------------------------------------ the Tekken 3 shell
def triangles(model, tp):
    """A Tekken 3 model's triangles posed in the T-pose tp (TTT2 space) -> ((m, 3, 3), (m,) slots)."""
    from . import body3
    out, slots = [], []
    for p in body3.bind_polys(model, tp):
        pts = [AXES @ np.asarray(q, np.float64) for q in p.pos]
        for k in range(1, len(pts) - 1):
            out.append((pts[0], pts[k], pts[k + 1]))
            slots.append(p.slot)
    return np.array(out, np.float64).reshape(-1, 3, 3), np.array(slots, np.int64)


def grid_points(tris, n=SAMPLES):
    """Points of each triangle (m, 3, 3) on a barycentric grid of n steps a side -> (m, k, 3)."""
    g = [(i / n, j / n) for i in range(n + 1) for j in range(n + 1 - i)]
    w = np.array([(1 - a - b, a, b) for a, b in g])
    return np.einsum('kc,mcx->mkx', w, np.asarray(tris, np.float64).reshape(-1, 3, 3))


def nearest(points, cloud, chunk=2048):
    """The distance of each point (n, 3) to its nearest point of `cloud` (k, 3)."""
    points = np.asarray(points, np.float64).reshape(-1, 3)
    cloud = np.asarray(cloud, np.float64).reshape(-1, 3)
    out = np.empty(len(points))
    for a in range(0, len(points), chunk):
        d = ((points[a:a + chunk, None, :] - cloud[None, :, :]) ** 2).sum(2)
        out[a:a + chunk] = np.sqrt(d.min(1))
    return out


def t3_shell(first, other, tp):
    """The shell the Tekken 3 model `other` wears over `first` (the rule above), in the T-pose tp: (lo, hi) of its
    box behind the middle (TTT2 space), the slot carrying it -> ((lo, hi), slot), or None (it wears none)."""
    t1, _ = triangles(first, tp)
    t2, s2 = triangles(other, tp)
    if not len(t1) or not len(t2):
        return None
    g2 = grid_points(t2)
    far = nearest(g2.reshape(-1, 3), grid_points(t1).reshape(-1, 3)).reshape(len(t2), -1).mean(1) > FAR
    if not far.any():
        return None
    slot = int(np.bincount(s2[far]).argmax())
    pts = t2[far & (s2 == slot)].reshape(-1, 3)
    pts = pts[pts[:, 2] < np.asarray(tp.joints[slot], np.float64)[2]]
    if len(pts) < 3:
        return None
    return (pts.min(0), pts.max(0)), slot


# ------------------------------------------------------------------------------------------------ on the look
class Grid:
    """A grid seen from behind (TTT2 x, y): cells `cell` mm from lo, shape (nx, ny)."""

    def __init__(self, lo, hi, cell=CELL):
        self.lo, self.cell = np.asarray(lo, np.float64)[:2], float(cell)
        self.shape = tuple(int(np.ceil(v)) + 2 for v in (np.asarray(hi, np.float64)[:2] - self.lo) / self.cell)

    def index(self, pts):
        """Per point (n, >= 2) its cell (ix, iy) and whether it is on the grid."""
        pts = np.asarray(pts, np.float64).reshape(-1, np.shape(pts)[-1])
        ix = np.floor((pts[:, 0] - self.lo[0]) / self.cell).astype(np.int64)
        iy = np.floor((pts[:, 1] - self.lo[1]) / self.cell).astype(np.int64)
        return ix, iy, (ix >= 0) & (iy >= 0) & (ix < self.shape[0]) & (iy < self.shape[1])

    def sample(self, field, pts):
        """field (nx, ny) at points (n, >= 2), bilinear between cell centres (edges clamped)."""
        pts = np.asarray(pts, np.float64)
        fx = np.clip((pts[:, 0] - self.lo[0]) / self.cell - 0.5, 0, self.shape[0] - 1.001)
        fy = np.clip((pts[:, 1] - self.lo[1]) / self.cell - 0.5, 0, self.shape[1] - 1.001)
        x0, y0 = np.floor(fx).astype(np.int64), np.floor(fy).astype(np.int64)
        tx, ty = fx - x0, fy - y0
        return ((1 - tx) * (1 - ty) * field[x0, y0] + tx * (1 - ty) * field[x0 + 1, y0]
                + (1 - tx) * ty * field[x0, y0 + 1] + tx * ty * field[x0 + 1, y0 + 1])


def zmap(tris, grid, front=True):
    """The triangles (m, 3, 3) seen from behind on the grid: per cell the largest z over its centre (front: the side
    nearest a body in front) or the smallest (the back), nan where none."""
    out = np.full(grid.shape, -np.inf if front else np.inf)
    pick = np.maximum if front else np.minimum
    for t in np.asarray(tris, np.float64).reshape(-1, 3, 3):
        x, y = (t[:, 0] - grid.lo[0]) / grid.cell, (t[:, 1] - grid.lo[1]) / grid.cell
        x0, x1 = max(int(np.floor(x.min())), 0), min(int(np.ceil(x.max())), grid.shape[0] - 1)
        y0, y1 = max(int(np.floor(y.min())), 0), min(int(np.ceil(y.max())), grid.shape[1] - 1)
        if x0 > x1 or y0 > y1:
            continue
        den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5, indexing='ij')
        w0 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
        w1 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
        w2 = 1.0 - w0 - w1
        m = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not m.any():
            continue
        z = w0 * t[0, 2] + w1 * t[1, 2] + w2 * t[2, 2]
        sub = out[x0:x1 + 1, y0:y1 + 1]
        sub[m] = pick(sub[m], z[m])
    out[~np.isfinite(out)] = np.nan
    return out


def surface(tris, pos, grid):
    """The triangles (m, 3: vertex indices into pos (n, 3)) seen from behind on the grid: per cell the back-most
    triangle over its centre (-1: none) and the barycentric weights (nx, ny, 3) of its corners there."""
    pos = np.asarray(pos, np.float64)
    best = np.full(grid.shape, np.inf)
    which = np.full(grid.shape, -1, np.int64)
    bary = np.zeros(grid.shape + (3,))
    for k, tri in enumerate(np.asarray(tris, np.int64).reshape(-1, 3)):
        t = pos[tri]
        x, y = (t[:, 0] - grid.lo[0]) / grid.cell, (t[:, 1] - grid.lo[1]) / grid.cell
        x0, x1 = max(int(np.floor(x.min())), 0), min(int(np.ceil(x.max())), grid.shape[0] - 1)
        y0, y1 = max(int(np.floor(y.min())), 0), min(int(np.ceil(y.max())), grid.shape[1] - 1)
        if x0 > x1 or y0 > y1:
            continue
        den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5, indexing='ij')
        w0 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
        w1 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
        w2 = 1.0 - w0 - w1
        m = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        z = w0 * t[0, 2] + w1 * t[1, 2] + w2 * t[2, 2]
        sub = best[x0:x1 + 1, y0:y1 + 1]
        m &= z < sub
        if not m.any():
            continue
        sub[m] = z[m]
        which[x0:x1 + 1, y0:y1 + 1][m] = k
        bary[x0:x1 + 1, y0:y1 + 1][m] = np.stack([w0[m], w1[m], w2[m]], 1)
    return which, bary


def fill(field):
    """A field (nx, ny) with its nan cells given their nearest set cell's value (grid steps)."""
    field = np.array(field, np.float64)
    known = ~np.isnan(field)
    if not known.any():
        return np.zeros_like(field)
    ki = np.argwhere(known)
    ui = np.argwhere(~known)
    for a in range(0, len(ui), 4096):
        d = ((ui[a:a + 4096, None, :] - ki[None, :, :]) ** 2).sum(2)
        near = ki[d.argmin(1)]
        field[ui[a:a + 4096, 0], ui[a:a + 4096, 1]] = field[near[:, 0], near[:, 1]]
    return field


def blur(field, steps=BLUR):
    """A field (nx, ny) smoothed by `steps` passes of a 3 x 3 mean (edges repeated)."""
    f = np.array(field, np.float64)
    for _ in range(steps):
        p = np.pad(f, 1, mode='edge')
        f = sum(p[i:i + f.shape[0], j:j + f.shape[1]] for i in range(3) for j in range(3)) / 9.0
    return f


def pieces(tris, pos):
    """Per triangle (m, 3) of one polygon the number of its welded part (corners at the same place joined), and
    per part its triangle count."""
    group = look3ds.welds(np.asarray(pos, np.float64))
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    parent = list(range(int(group.max()) + 1))

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for t in group[tris]:
        a = root(int(t[0]))
        for b in t[1:]:
            b = root(int(b))
            if a != b:
                parent[b] = a
    part = np.array([root(int(group[t[0]])) for t in tris], np.int64)
    _, numbers, counts = np.unique(part, return_inverse=True, return_counts=True)
    return numbers, counts


def small_pieces(pos, tris):
    """[vertex indices] of each small welded part (a piece: fewer than PIECE of the polygon's triangles)."""
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    if not len(tris):
        return []
    numbers, counts = pieces(tris, pos)
    return [np.unique(tris[numbers == k]) for k in range(len(counts)) if counts[k] < PIECE * len(tris)]


def backward(tris):
    """Of the triangles (m, 3, 3) of a closed-ish body: per triangle its unit normal turned outward (the winding's
    sign chosen so the normals point away from the body's middle on the whole)."""
    t = np.asarray(tris, np.float64).reshape(-1, 3, 3)
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    c = t.mean(1)
    if (n * (c - c.mean(0))).sum() < 0:
        n = -n
    return n


def envelope(field, cell, slope):
    """The largest field under `field` (nx, ny; cells `cell` mm apart) whose slope is at most `slope` (mm per mm):
    per cell the least, over all cells, of their value plus slope times their distance."""
    f = np.asarray(field, np.float64)
    idx = np.argwhere(np.ones(f.shape, bool)).astype(np.float64)
    vals = f.reshape(-1)
    out = np.empty(len(vals))
    for a in range(0, len(idx), 1024):
        d = np.sqrt(((idx[a:a + 1024, None, :] - idx[None, :, :]) ** 2).sum(2)) * cell
        out[a:a + 1024] = (vals[None, :] + slope * d).min(1)
    return out.reshape(f.shape)


def conform(placed, trunk, skin=SKIN, cell=CELL, facing=FACING):
    """The shell wrapped onto the body's back (the rule above): placed [(positions (n, 3), normals (n, 3), triangles
    (m, 3))] per polygon, trunk (k, 3, 3) the body's triangles -> ([(positions, normals)] per polygon, the grid, the
    offsets field, the front plate's z field after)."""
    allp = np.concatenate([q for q, _, _ in placed])
    grid = Grid(allp.min(0) - 2 * cell, allp.max(0) + 2 * cell, cell)
    plate = zmap(np.concatenate([q[t] for q, _, t in placed]), grid, front=True)
    trunk = np.asarray(trunk, np.float64).reshape(-1, 3, 3)
    back = zmap(trunk[backward(trunk)[:, 2] <= -facing], grid, front=False)
    raw = back - skin - plate
    raw = fill(np.where(np.isnan(plate), np.nan, raw))
    lim = envelope(raw, cell, SLOPE)
    off = np.minimum(blur(lim), lim)
    gx = np.gradient(off, cell, axis=0)
    gy = np.gradient(off, cell, axis=1)
    out = []
    for q, n, t in placed:
        q, n = np.array(q, np.float64), np.array(n, np.float64)
        d = grid.sample(off, q)
        dx, dy = grid.sample(gx, q), grid.sample(gy, q)
        moved = q.copy()
        moved[:, 2] += d
        nn = np.stack([n[:, 0] - dx * n[:, 2], n[:, 1] - dy * n[:, 2], n[:, 2]], 1)
        for piece in small_pieces(q, t):             # (a spike moves whole, at its middle)
            c = q[piece].mean(0, keepdims=True)
            moved[piece] = q[piece] + np.array([0.0, 0.0, float(grid.sample(off, c)[0])])
            nn[piece] = n[piece]
        nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-9)
        out.append((moved, nn))
    after = zmap(np.concatenate([m[t] for (m, _), (_, _, t) in zip(out, placed)]), grid, front=True)
    return out, grid, off, after


# ------------------------------------------------------------------------------------------------ seen from behind
def outline(points, centre, bins=BINS):
    """Seen from behind: per angle bin round centre (x, y) the outline's distance from it (the farthest point in the
    bin; empty bins from their neighbours), smoothed -> (bins,)."""
    d = np.asarray(points, np.float64)[:, :2] - np.asarray(centre, np.float64)[:2]
    k = np.floor((np.arctan2(d[:, 1], d[:, 0]) + np.pi) / (2 * np.pi) * bins).astype(np.int64) % bins
    rad = np.hypot(d[:, 0], d[:, 1])
    out = np.full(bins, np.nan)
    for b in range(bins):
        if (k == b).any():
            out[b] = rad[k == b].max()
    known = np.flatnonzero(~np.isnan(out))
    if not len(known):
        return np.ones(bins)
    out = np.interp(np.arange(bins), known, out[known], period=bins)
    return circular_blur(out, 2)


def circular_blur(values, steps):
    """A per-bin array (bins, ...) smoothed `steps` times over neighbouring bins (round the circle)."""
    v = np.array(values, np.float64)
    for _ in range(steps):
        v = (np.roll(v, 1, 0) + 2 * v + np.roll(v, -1, 0)) / 4.0
    return v


def polar(points, centre, rim, bins=BINS):
    """Per point (n, >= 2) its place among the angle bins (float, 0..bins) and its distance from centre over the
    outline's there (rim: outline()'s; 1 = on the outline)."""
    d = np.asarray(points, np.float64)[:, :2] - np.asarray(centre, np.float64)[:2]
    at = ((np.arctan2(d[:, 1], d[:, 0]) + np.pi) / (2 * np.pi) * bins - 0.5) % bins
    r = np.interp(at, np.arange(bins), rim, period=bins)
    return at, np.hypot(d[:, 0], d[:, 1]) / np.maximum(r, 1e-6)


def smoothstep(t):
    """0 at t <= 0, 1 at t >= 1, smooth between."""
    t = np.clip(np.asarray(t, np.float64), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def hull2d(points):
    """The convex hull of points (n, >= 2) seen from behind (x, y), counter-clockwise -> (k, 2)."""
    p = np.unique(np.asarray(points, np.float64)[:, :2], axis=0)
    if len(p) < 3:
        return p

    def half(pts):
        out = []
        for q in pts:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (q[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (q[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(q)
        return out
    lower, upper = half(p), half(p[::-1])
    return np.array(lower[:-1] + upper[:-1])


def ray_radius(poly, centre, angles):
    """Per angle (radians) the distance from centre along it to the edge of the convex polygon poly (k, 2) (inf when
    the ray misses it)."""
    c = np.asarray(centre, np.float64)[:2]
    a = np.asarray(poly, np.float64)
    e = np.roll(a, -1, 0) - a
    w = a - c
    out = np.full(len(angles), np.inf)
    for i, t in enumerate(angles):
        d = np.array([np.cos(t), np.sin(t)])
        den = d[0] * e[:, 1] - d[1] * e[:, 0]
        ok = np.abs(den) > 1e-12
        safe = np.where(ok, den, 1.0)
        s = (w[:, 0] * e[:, 1] - w[:, 1] * e[:, 0]) / safe
        u = (w[:, 0] * d[1] - w[:, 1] * d[0]) / safe
        hit = ok & (s > 0) & (u >= -1e-9) & (u <= 1 + 1e-9)
        if hit.any():
            out[i] = s[hit].min()
    return out


def poly_distance(poly, x, y):
    """Signed distance of points (x, y) to the convex polygon poly (k, 2), counter-clockwise: < 0 inside."""
    pts = np.stack([np.asarray(x, np.float64), np.asarray(y, np.float64)], 1)
    a = np.asarray(poly, np.float64)
    e = np.roll(a, -1, 0) - a
    out = np.empty(len(pts))
    for s in range(0, len(pts), 2048):
        ap = pts[s:s + 2048, None, :] - a[None]
        t = np.clip((ap * e[None]).sum(2) / np.maximum((e * e).sum(1), 1e-12)[None], 0, 1)
        d = np.sqrt(((ap - t[..., None] * e[None]) ** 2).sum(2)).min(1)
        inside = (e[None, :, 0] * ap[..., 1] - e[None, :, 1] * ap[..., 0] >= 0).all(1)
        out[s:s + 2048] = np.where(inside, -d, d)
    return out


def main_points(placed):
    """Of polygons [(positions (n, 3), ..., triangles (m, 3))] the points not in a small piece (all polygons in a row)
    and per polygon its small pieces [vertex indices]."""
    main, smalls = [], []
    for item in placed:
        q, t = np.asarray(item[0], np.float64), item[-1]
        sp = small_pieces(q, t)
        keep = np.ones(len(q), bool)
        for piece in sp:
            keep[piece] = False
        main.append(q[keep])
        smalls.append(sp)
    return np.concatenate(main), smalls


def mapped(q, n, pieces_, move):
    """Points q (n, 3) and normals moved by move(points) -> (n, 3) (a field over x, y): the normals through the map's
    Jacobian (its inverse transposed), each small piece moved whole by its middle's move with its normals kept."""
    q, n = np.asarray(q, np.float64), np.asarray(n, np.float64)
    m = q + move(q)
    h = 1.0
    J = np.repeat(np.eye(3)[None], len(q), 0)
    J[:, :, 0] += (move(q + [h, 0, 0]) - move(q - [h, 0, 0])) / (2 * h)
    J[:, :, 1] += (move(q + [0, h, 0]) - move(q - [0, h, 0])) / (2 * h)
    nn = np.einsum('vji,vj->vi', np.linalg.inv(J), n)
    for piece in pieces_:
        c = q[piece].mean(0, keepdims=True)
        m[piece] = q[piece] + move(c)
        nn[piece] = n[piece]
    nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-9)
    return m, nn


def fit_outline(placed, body, room=OUTLINE_ROOM, bins=BINS):
    """The shell brought in to the body seen from behind (the rule above): placed [(positions (n, 3), normals (n, 3),
    triangles (m, 3))] per polygon, body (k, >= 2) the points of his body and legs -> the same list moved, and per
    bin the factor on the distance from the middle (bins,)."""
    allm, smalls = main_points(placed)
    centre = (allm.min(0) + allm.max(0)) / 2
    rim = outline(allm, centre, bins)
    hull = hull2d(body)
    if len(hull) < 3:
        return list(placed), np.ones(bins)
    ang = (np.arange(bins) + 0.5) / bins * 2 * np.pi - np.pi
    k = circular_blur(np.minimum(1.0, (ray_radius(hull, centre, ang) + room) / np.maximum(rim, 1e-6)), 2)

    def move(pts):
        a, rho = polar(pts, centre, rim, bins)
        f = (np.interp(a, np.arange(bins), k, period=bins) - 1) * smoothstep(rho)
        out = np.zeros_like(pts)
        out[:, :2] = (pts[:, :2] - centre[:2]) * f[:, None]
        return out
    out = []
    for (q, n, t), sp in zip(placed, smalls):
        m, nn = mapped(q, n, sp, move)
        out.append((m, nn, t))
    return out, k


def closest(points, tris, chunk=256):
    """Per point (n, 3) the nearest point of the triangles (m, 3, 3) -> (points (n, 3), triangle index (n,),
    distance (n,))."""
    p = np.asarray(points, np.float64).reshape(-1, 3)
    t = np.asarray(tris, np.float64).reshape(-1, 3, 3)
    a, b, c = t[:, 0], t[:, 1], t[:, 2]
    ab, ac = b - a, c - a
    out_q, out_k, out_d = np.zeros_like(p), np.zeros(len(p), np.int64), np.zeros(len(p))

    def ratio(u, v):
        return u / np.where(np.abs(v) < 1e-12, 1e-12, v)
    for s in range(0, len(p), chunk):
        q = p[s:s + chunk, None, :]
        ap, bp, cp = q - a, q - b, q - c
        d1, d2 = (ab * ap).sum(-1), (ac * ap).sum(-1)
        d3, d4 = (ab * bp).sum(-1), (ac * bp).sum(-1)
        d5, d6 = (ab * cp).sum(-1), (ac * cp).sum(-1)
        va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
        den = va + vb + vc
        res = a + ab * ratio(vb, den)[..., None] + ac * ratio(vc, den)[..., None]     # (inside the face)
        on = (vc <= 0) & (d1 >= 0) & (d3 <= 0)                                         # (then its sides, corners)
        res = np.where(on[..., None], a + ab * ratio(d1, d1 - d3)[..., None], res)
        on = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
        res = np.where(on[..., None], a + ac * ratio(d2, d2 - d6)[..., None], res)
        on = (va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0)
        res = np.where(on[..., None], b + (c - b) * ratio(d4 - d3, (d4 - d3) + (d5 - d6))[..., None], res)
        res = np.where(((d1 <= 0) & (d2 <= 0))[..., None], a, res)
        res = np.where(((d3 >= 0) & (d4 <= d3))[..., None], b, res)
        res = np.where(((d6 >= 0) & (d5 <= d6))[..., None], c, res)
        dist = np.linalg.norm(res - q, axis=-1)
        k = dist.argmin(1)
        r = np.arange(len(k))
        out_q[s:s + chunk], out_k[s:s + chunk], out_d[s:s + chunk] = res[r, k], k, dist[r, k]
    return out_q, out_k, out_d


def hug(wrapped, tris, body, skin=SKIN, band=BAND, bins=BINS, side=SIDE):
    """The shell's edge laid on his body (the rule above): wrapped [(positions (n, 3), normals (n, 3))] per polygon,
    tris [triangles (m, 3)] per polygon, body (k, 3, 3) the triangles of his body and legs -> ([(positions, normals)]
    per polygon, per bin the edge's move (bins, 3))."""
    body = np.asarray(body, np.float64).reshape(-1, 3, 3)
    nrm = backward(body)
    surf, snrm = body[nrm[:, 2] <= side], nrm[nrm[:, 2] <= side]
    allm, smalls = main_points([(q, t) for (q, _), t in zip(wrapped, tris)])
    centre = (allm.min(0) + allm.max(0)) / 2
    rim = outline(allm, centre, bins)
    at, rho = polar(allm, centre, rim, bins)
    move = np.zeros((bins, 3))
    have = np.zeros(bins, bool)
    k = np.floor(at + 0.5).astype(np.int64) % bins
    cand = np.flatnonzero(rho >= EDGE)
    if len(cand) and len(surf):
        near, tri, dist = closest(allm[cand], surf)
        for b in range(bins):
            m = k[cand] == b
            if m.any():
                j = np.flatnonzero(m)[dist[m].argmin()]
                move[b] = near[j] + snrm[tri[j]] * skin - allm[cand[j]]
                have[b] = True
    if not have.any():
        return [(np.asarray(q, np.float64), np.asarray(n, np.float64)) for q, n in wrapped], move
    if not have.all():
        idx = np.arange(bins)
        for c in range(3):
            move[:, c] = np.interp(idx, idx[have], move[have, c], period=bins)
    move = circular_blur(move, EDGE_BLUR)
    across = np.hypot(move[:, 0], move[:, 1])                       # (across at most band / FOLD: never folds)
    move[:, :2] *= np.minimum(1.0, band / FOLD / np.maximum(across, 1e-9))[:, None]

    def field(pts):
        a, r = polar(pts, centre, rim, bins)
        inside = np.interp(a, np.arange(bins), rim, period=bins) * (1 - r)      # (mm inside the outline)
        w = 1 - smoothstep(inside / band)
        return np.stack([np.interp(a, np.arange(bins), move[:, c], period=bins) for c in range(3)], 1) * w[:, None]
    return [mapped(q, n, sp, field) for (q, n), sp in zip(wrapped, smalls)], move


# ------------------------------------------------------------------------------------------------ the tail's way out
def clip(f, arrays, tris):
    """A mesh cut along the zero line of a value per vertex: f (n,) (kept where >= 0), arrays [(n, k)] per vertex
    (positions, normals, uv: taken between the ends of each cut side), tris (m, 3) -> (the arrays with the new
    vertices after the old, the kept triangles (m', 3) in their winding, the number of triangles cut or left out)."""
    f = np.asarray(f, np.float64)
    arrays = [np.asarray(x, np.float64) for x in arrays]
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    n0, extra, made = len(f), [[] for _ in arrays], {}

    def value(k, i):
        return arrays[k][i] if i < n0 else extra[k][i - n0]

    def cut_at(a, b):
        key = (min(a, b), max(a, b))
        if key not in made:
            t = f[a] / (f[a] - f[b])
            for k in range(len(arrays)):
                extra[k].append(value(k, a) + t * (value(k, b) - value(k, a)))
            made[key] = n0 + len(extra[0]) - 1
        return made[key]
    keep = f[tris] >= 0
    out = [tris[keep.all(1)]]
    for tri in tris[keep.any(1) & ~keep.all(1)]:
        k = f[tri] >= 0
        odd = int(np.flatnonzero(k if k.sum() == 1 else ~k)[0])     # (the corner alone on its side first)
        a, b, c = (int(tri[(odd + i) % 3]) for i in range(3))
        ab, ac = cut_at(a, b), cut_at(a, c)
        out.append(np.array([[a, ab, ac]]) if k.sum() == 1 else np.array([[ab, b, c], [ab, c, ac]]))
    arrays = [np.concatenate([x, np.array(e).reshape(-1, x.shape[1])]) if e else x for x, e in zip(arrays, extra)]
    return arrays, np.concatenate(out).astype(np.int64), int((~keep.all(1)).sum())


def piece_groups(pos, tris, numbers, which):
    """The pieces `which` (numbers of pieces()'s parts) in groups: those whose boxes overlap (a spike and the ring it
    stands in) together -> [[piece numbers]]."""
    pos, tris = np.asarray(pos, np.float64), np.asarray(tris, np.int64).reshape(-1, 3)
    which = [int(k) for k in which]
    boxes = []
    for k in which:
        p = pos[np.unique(tris[numbers == k])]
        boxes.append((p.min(0), p.max(0)))
    parent = list(range(len(which)))

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for i in range(len(which)):
        for j in range(i + 1, len(which)):
            if ((boxes[i][0] <= boxes[j][1]) & (boxes[j][0] <= boxes[i][1])).all():
                parent[root(j)] = root(i)
    out = {}
    for i, k in enumerate(which):
        out.setdefault(root(i), []).append(k)
    return list(out.values())


def way_out(wrapped, uvs, tris, tail, grid, room=ROOM):
    """The shell after the tail's way out (the rule above): wrapped [(positions (n, 3), normals (n, 3))], uvs [(n, 2)],
    tris [(m, 3)] per polygon (conformed), tail (k, 3) the look's tail points, grid: conform()'s -> ([(positions,
    normals)], [uv], [kept triangles] per polygon (new vertices after the old), triangles cut or left out)."""
    tail = np.asarray(tail, np.float64).reshape(-1, 3)
    tris = [np.asarray(t, np.int64).reshape(-1, 3) for t in tris]
    front = zmap(np.concatenate([np.asarray(q, np.float64)[t] for (q, _), t in zip(wrapped, tris)]), grid, front=True)
    ix, iy, ok = grid.index(tail)
    z = np.full(len(tail), np.nan)
    z[ok] = front[ix[ok], iy[ok]]
    behind = ok & ~np.isnan(z)
    behind[behind] = tail[behind, 2] < z[behind]
    if behind.sum() < 3:
        return list(wrapped), list(uvs), tris, 0
    out_ = tail[behind]
    low = min(float(np.asarray(q)[:, 1].min()) for q, _ in wrapped) - 1000.0
    hull = hull2d(np.concatenate([out_[:, :2], [[out_[:, 0].min(), low], [out_[:, 0].max(), low]]]))
    if len(hull) < 3:
        return list(wrapped), list(uvs), tris, 0
    W, U, T, cut = [], [], [], 0
    for (q, n), uv, t in zip(wrapped, uvs, tris):
        q = np.asarray(q, np.float64)
        f = poly_distance(hull, q[:, 0], q[:, 1]) - room
        numbers, counts = pieces(t, q)
        small = counts < PIECE * len(t)
        gone = np.zeros(len(t), bool)
        for group in piece_groups(q, t, numbers, np.flatnonzero(small)):
            m = np.isin(numbers, group)
            mid = q[np.unique(t[m])].mean(0)
            if poly_distance(hull, [mid[0]], [mid[1]])[0] - room < 0:
                gone |= m
        (q2, n2, uv2), t2, c = clip(f, [q, n, uv], t[~gone & ~small[numbers]])
        n2 /= np.maximum(np.linalg.norm(n2, axis=1, keepdims=True), 1e-9)
        W.append((q2, n2))
        U.append(uv2)
        T.append(np.concatenate([t2, t[~gone & small[numbers]]]))
        cut += c + int(gone.sum())
    return W, U, T, cut


def skin_of(points, tris, field, grid, steps=SMOOTH_STEPS, reach=SMOOTH_REACH):
    """The shell's skin (the rule above) for one polygon: per point (n, 3) {slot: w} from the weights field (a dict
    {slot: (nx, ny) field}, back_skin()'s) where it is seen from behind, smoothed `steps` times over the points within
    reach (mm), each small piece (tris: its triangles) on its points' mean."""
    points = np.asarray(points, np.float64).reshape(-1, 3)
    slots = sorted(field)
    w = np.stack([grid.sample(field[k], points) for k in slots], 1)
    w = np.maximum(w, 0)
    r2 = reach ** 2
    for _ in range(steps):
        new = np.zeros_like(w)
        for a in range(0, len(points), 1024):
            near = ((points[a:a + 1024, None, :] - points[None, :, :]) ** 2).sum(2) <= r2
            new[a:a + 1024] = (near @ w) / near.sum(1, keepdims=True)
        w = new
    for piece in small_pieces(points, tris):
        w[piece] = w[piece].mean(0)
    out = []
    for row in w:
        row = np.where(row / max(row.sum(), 1e-9) > 1e-4, row, 0.0)
        total = max(row.sum(), 1e-9)
        out.append({slots[k]: float(x / total) for k, x in enumerate(row) if x > 0})
    return out


def back_skin(tris, pos, slots, parent_of, grid, blur_steps=BLUR):
    """The skin of the body's back seen from behind as fields on the grid: {slot: (nx, ny)} from the back-most of the
    triangles (m, 3: indices into pos, slots [{slot: w}] per vertex) over each cell (its corners' slots by their
    barycentric weights; parent_of maps a slot to the one the shell takes instead), cells off the back given their
    nearest's, smoothed by blur_steps passes."""
    which, bary = surface(tris, pos, grid)
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    keys = sorted({parent_of.get(k, k) for d in slots for k in d})
    col = {k: i for i, k in enumerate(keys)}
    vw = np.zeros((len(pos), len(keys)))
    for v, d in enumerate(slots):
        for k, x in d.items():
            vw[v, col[parent_of.get(k, k)]] += x
    on = which >= 0
    out = {}
    corner = vw[tris[which[on]]]                    # (cells, 3, slots)
    vals = np.einsum('ck,cks->cs', bary[on], corner)
    for k, i in col.items():
        f = np.full(grid.shape, np.nan)
        f[on] = vals[:, i]
        out[k] = blur(fill(f), blur_steps)
    return out


class Fitted:
    """The shell on the look: parts [(gloves3.Part, first vertex in the rebound)], scale (3,), narrowed (fit_outline()'s
    smallest factor), moved (mm forward: conform()'s smallest and largest), cut (triangles cut or left out for the
    tail), slot (the Tekken 3 shell's slot)."""


TRUNK = ('body', 'head', 'leg R', 'leg L')     # the look's parts the shell rests on and takes its skin from
BODY = ('body', 'leg R', 'leg L')               # the look's parts the shell's outline and edge are laid on
SPINE = (skeleton3.TORSO, skeleton3.PELVIS)     # the slots the shell's skin is on (the others' as their spine slot)


def put_on(shell, rebound, t3model, tp, box, slot, log=None):
    """The shell put on the look's back (rebound: look3ds.Rebound, changed in place: the shell's vertices and meshes
    (texture names (NAME, k)) added) in the Tekken 3 shell's box (t3_shell's (lo, hi)) -> Fitted."""
    lo_t, hi_t = (np.asarray(v, np.float64) for v in box)
    allp = np.concatenate([p.pos for p in shell.parts])
    lo_d, hi_d = allp.min(0), allp.max(0)
    s = (hi_t - lo_t) / np.maximum(hi_d - lo_d, 1e-6)
    s[2] = float(np.sqrt(s[0] * s[1]))
    base_d = np.array([(lo_d[0] + hi_d[0]) / 2, lo_d[1], lo_d[2]])
    base_t = np.array([(lo_t[0] + hi_t[0]) / 2, lo_t[1], lo_t[2]])
    placed = []
    for p in shell.parts:
        n = p.nrm / s
        placed.append((base_t + s * (p.pos - base_d), n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9),
                       p.tris))
    # the look's trunk (its body, head and legs), body (body and legs) and tail
    n0 = len(rebound.shares)
    top = rebound.shares.argmax(1)
    trunk_v = np.isin(top, [look3ds.PARTS.index(k) for k in TRUNK])
    body_v = np.isin(top, [look3ds.PARTS.index(k) for k in BODY])
    tail_v = top == look3ds.PARTS.index('tail')
    pos0 = np.asarray(rebound.pos[:n0], np.float64)

    def triangles_of(v):
        out = []
        for f, _, t, _ in rebound.meshes:
            t = np.asarray(t, np.int64).reshape(-1, 3) + f
            t = t[(t < n0).all(1)]
            out.append(pos0[t[v[t].all(1)]])
        return np.concatenate(out) if out else np.zeros((0, 3, 3))
    trunk, body = triangles_of(trunk_v), triangles_of(body_v)
    narrowed = None
    if len(body):
        placed, narrowed = fit_outline(placed, pos0[body_v])
    wrapped, grid, off, _ = conform(placed, trunk)
    if len(body):
        wrapped, _ = hug(wrapped, [t for _, _, t in placed], body)
    wrapped, uvs, kept, cut = way_out(wrapped, [p.uv for p in shell.parts], [t for _, _, t in placed], pos0[tail_v],
                                      grid)
    # skin: the look's trunk's back under it
    parent_of = {}                                  # (each slot as the spine slot it hangs from)
    for k in t3model.joints:
        p = k
        while p not in SPINE and t3model.joints[p].parent is not None:
            p = t3model.joints[p].parent
        parent_of[k] = p
    tt = []
    for f, _, t, _ in rebound.meshes:
        t = np.asarray(t, np.int64).reshape(-1, 3) + f
        t = t[(t < n0).all(1)]
        tt.append(t[trunk_v[t].all(1)])
    field = back_skin(np.concatenate(tt), pos0, rebound.slots[:n0], parent_of, grid)
    height = float(hi_t[1] - lo_t[1])
    pos, nrm, uv, slots = [rebound.pos], [rebound.nrm], [rebound.uv], list(rebound.slots)
    meshes = list(rebound.meshes)
    first = len(rebound.pos)
    fitted = Fitted()
    fitted.parts, fitted.scale, fitted.cut, fitted.slot = [], s, cut, slot
    moved = np.concatenate([q[:len(p[0]), 2] - p[0][:, 2] for (q, _), p in zip(wrapped, placed)])
    fitted.moved = (float(moved.min()), float(moved.max()))
    fitted.narrowed = float(narrowed.min()) if narrowed is not None else 1.0
    for k, (p, (q, n), t, u) in enumerate(zip(shell.parts, wrapped, kept, uvs)):
        pos.append(q)
        nrm.append(n)
        uv.append(u)
        slots += skin_of(q, t, field, grid, reach=SMOOTH_REACH * height)
        meshes.append((first, len(q), t, (NAME, k)))
        fitted.parts.append((p, first))
        first += len(q)
    rebound.pos, rebound.nrm, rebound.uv = np.concatenate(pos), np.concatenate(nrm), np.concatenate(uv)
    rebound.slots, rebound.meshes = slots, meshes
    rebound.own = dict(getattr(rebound, 'own', {}))
    for k, p in enumerate(shell.parts):
        rebound.own[(NAME, k)] = p
    if log:
        log('%s: shell on (%d polygons, %d vertices, scale %.3f / %.3f / %.3f, brought in to his body (outline x %.2f '
            'at most), wrapped onto his back: moved %.0f to %.0f mm forward, its edge laid on him; %d triangles cut '
            'for the tail\'s way out; skinned as his back under it)' % (
                look3ds.LOG_PREFIX, len(shell.parts), sum(len(p.pos) for p in shell.parts), s[0], s[1], s[2],
                fitted.narrowed, fitted.moved[0], fitted.moved[1], cut))
    return fitted


def images(fitted):
    """{texture name: RGBA} of the shell (its own colours)."""
    return {(NAME, k): np.asarray(p.textures[0][0], np.uint8) for k, (p, _) in enumerate(fitted.parts)}
