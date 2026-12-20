"""Boxing gloves for a Tekken 3 fighter drawn in his 3DS look (look3ds.py) whose Tekken 3 model wears them and whose
3DS model does not. The gloves are a TTT2 fighter's own (the definition's LOOK_3DS['gloves']: a TTT2 fighter code),
read from the player's TTT2 at import time, made the size of the Tekken 3 fighter's gloves, put on the look's hands
and coloured as Tekken 3 colours each costume's.
Only the 3DS look gets them: the Tekken 3 look keeps the gloves of its own model.

Which polygons (find()). The donor's default-costume items (item database: EquipType the default costume) whose models
are bound to the donor's own skeleton; of their polygons, those every vertex of which is skinned only to the hands: the
bones of the hand slots (skeleton3.SLOT_BONE), the bones under them, and the bones whose joint lies at a hand's joint
(a forearm's twist helper turning with the wrist). Their textures are found by their ids in the donor's texture pack
(convert/wardrobe.py finds the packs by structure) or the donor's own texture file.

Size (scale()). One scale on all three axes (the gloves keep their shape): the cube root of the product of the three
ratios of the Tekken 3 gloves' extents (the fighter's T-pose: his triangles on the hand slots; how far they reach past
the wrist joint, how tall, how deep) to the donor's (its bind: the gloves past its wrist joints).

Place (put_on()). Both binds hold the arms straight out to the sides (TTT2 space, the donor's hand bones turned as the
pack skeleton's: skeleton3 keeps the donor's rest rotations), so each glove keeps its turn and is scaled about the
donor's wrist joint onto the fighter's (the T-pose's hand joint), then moved across the arm (y, z) so that its cuff
(the part nearer the body than the wrist) is centred on the look's forearm where the cuff is: the forearm runs into
the cuff, and nothing of it pokes out through the cuff's side.

Skin (rewrist()). A glove holds the wrist stiff: the gloves are on the hand slots alone, and the look's arm rule
(look3ds.arm_ramps: the forearm and hand slots blended by the distance from the middle at Tekken 3's joints) has its
hand ramp moved to end at the cuff's open end (the rim), so the forearm inside the cuff moves with the glove and a turn
of the wrist (Tekken 3's stance twists it) is taken by the forearm before the cuff, never by the cuff (blended across
its rim, the cuff would be sheared).

Colour. A glove polygon whose material is TTT2's colourable cloth (a palette in NU_vReg_04: the colour is 2 x the grey
of its first texture x the palette's colour) gets that colour baked into its first texture, the colour being the
Tekken 3 costume's (the most common hue of the texels the hand slots' triangles sample: look3ds.disc_skin); its
material is the donor polygon's own with the palette off (as the skin template has it), its other textures (normal,
shine, mask) the donor's. Polygons without a palette (the wrist tape) keep their own colours.

The look's hands under the gloves: the look's arm triangles whose every corner lies past the wrist joint (its hand
and claws, inside the glove) are left out, so nothing pokes through the glove as the hand turns.

Written for this project (no third-party code).
"""
import copy

import numpy as np

from ..convert import itemdb, model as cmodel, wardrobe
from ..ttt2 import bone, bxml, nud, nut
from ..ttt2.archive import key_of, member_key
from . import look3ds, model3, skeleton3

AXES = model3.AXES
HAND_NEAR = 1.0                     # mm: a bone whose joint lies this near a hand's is the hand's (a twist helper)
ARM_SHARE = 0.5                     # a look vertex with more of this arm's share is the arm's (cuff centre, covered)
CUFF_ROOM = 0.9                     # the look's forearm is kept within this share of the cuff's half sizes (into_cuff)
TAPER = 1.0                         # ... narrowing into it over this many cuff lengths before the cuff
MOUTH = 0.1                         # the cuff's lip (this share of its length from its open end) is not checked
PALETTE = 'NU_vReg_04'              # a material's colour from a palette: (r, g, b, palette number)
MEMBERS = 4096                      # texture pack members looked through at most for a glove's textures
OUT = {'R': -1.0, 'L': 1.0}         # the side of x each arm reaches out to (TTT2 space: the left at +X)
NAME = 'glove'                      # the gloves' meshes in the look: texture names (NAME, polygon number)


class Part:
    """One glove polygon of the donor (both hands): pos, nrm (n, 3) the donor's bind (TTT2 space, mm); uv (n, 2) as
    stored (v down); tris (m, 3); material (its NUD material); textures [(RGBA, NUT format)] per material slot;
    palette (bool: TTT2 colours it from a palette)."""


class Gloves:
    """The donor's gloves: parts [Part], joints {'R' / 'L': the donor's wrist joint (its hand bone's), bind}."""

    def __init__(self, parts, joints):
        self.parts, self.joints = parts, joints


# ------------------------------------------------------------------------------------------------ the donor's gloves
def hand_bones(bon):
    """(the set of bones of the hands (the rule above), {'R' / 'L': the hand bone}) of a TTT2 skeleton."""
    idx = skeleton3.names(bon)
    W = bone.world_matrices(bon)
    parents = list(bon['parent'])
    hands = {side: idx[skeleton3.SLOT_BONE[look3ds.ARMS[side][3]]] for side in OUT}
    out = set()
    for h in hands.values():
        stack = [h]
        while stack:
            b = stack.pop()
            out.add(b)
            stack += [i for i, p in enumerate(parents) if p == b and i not in out]
        out |= {i for i in range(len(parents)) if np.linalg.norm(W[i][:3, 3] - W[h][:3, 3]) < HAND_NEAR}
    return out, hands


def glove_polys(model, hands):
    """The polygons of a NUD model (nud.read) every vertex of which is skinned only to bones in `hands`."""
    out = []
    for mesh in model['meshes']:
        for poly in mesh['polys']:
            v = poly['verts']
            if not len(v) or 'bones' not in v.dtype.names or not poly['materials']:
                continue
            b = np.asarray(v['bones'], np.int64)
            w = np.asarray(v['w'], np.float64)
            if all(int(x) in hands for x in np.unique(b[w > 0])):
                out.append(poly)
    return out


def _textures(archives, ids, sources):
    """{texture id: RGBA, format} of `ids` from the NUT files `sources` (an iterable of their bytes), stopping when all
    are found."""
    found, want = {}, set(ids)
    for data in sources:
        try:
            textures = nut.read(data)['textures']
        except (ValueError, AssertionError, KeyError, IndexError):
            continue
        for t in textures:
            if t['gidx'] in want and t['gidx'] not in found:
                try:
                    found[t['gidx']] = (nut.decode(t), t['fmt'])
                except NotImplementedError:
                    continue
        if want <= set(found):
            break
    return found


def find(archives, code, log=print):
    """The gloves of TTT2 fighter `code` (find(): the rule above) -> Gloves, or None (said in one line)."""
    if not code:
        return None
    try:
        db = bxml.parse(archives.read_name(code + '.xml'))[0]
        bon = bone.read(archives.read_name(code + '.bon'))
    except (KeyError, ValueError, AssertionError) as error:
        log('%s: no gloves (%s\'s files cannot be read: %s)' % (look3ds.LOG_PREFIX, code, error))
        return None
    model_pack, texture_pack = wardrobe.source_packs(archives, db, bon)[:2]
    if model_pack is None:
        log('%s: no gloves (%s\'s part models were not found in the game)' % (look3ds.LOG_PREFIX, code))
        return None
    hands, hand = hand_bones(bon)
    polys = []
    for inst in db['children']:
        data = [c for c in inst['children'] if c['tag'] == 'Data']
        if not data or dict(data[0]['attrs']).get('EquipType') != itemdb.DEFAULT_COSTUME:
            continue
        for g in itemdb.groups(inst):
            a = dict(g['attrs'])
            if 'mi' not in a or 'bi' in a:          # (a model with a skeleton of its own: its bones mean others)
                continue
            try:
                polys += glove_polys(nud.read(archives.read(member_key(model_pack, int(a['mi'])))), hands)
            except (KeyError, ValueError, AssertionError):
                continue
    if not polys:
        log('%s: no gloves (%s\'s default costume has none)' % (look3ds.LOG_PREFIX, code))
        return None

    def sources():
        if archives.has(key_of(code + '.nut')):
            yield archives.read_name(code + '.nut')
        if texture_pack is not None:
            for i in range(MEMBERS):
                key = member_key(texture_pack, i)
                if not archives.has(key):
                    break
                yield archives.read(key)
    ids = [t['id'] for p in polys for t in p['materials'][0]['textures']]
    found = _textures(archives, ids, sources())
    W = bone.world_matrices(bon)
    parts = []
    for p in polys:
        mat = p['materials'][0]
        if any(t['id'] not in found for t in mat['textures']):
            log('%s: a glove polygon of %s left out (its textures are not in the game)' % (look3ds.LOG_PREFIX, code))
            continue
        v = p['verts']
        part = Part()
        part.pos = np.asarray(v['pos'], np.float64).reshape(-1, 3)
        part.nrm = np.asarray(v['nrm'], np.float64)[:, :3] if 'nrm' in v.dtype.names else np.zeros_like(part.pos)
        part.uv = np.asarray(v['uv'], np.float64)[:, 0, :] if 'uv' in v.dtype.names else np.zeros((len(v), 2))
        part.tris = np.array(nud.strip_to_tris(p['indices']), np.int64).reshape(-1, 3)
        part.material = copy.deepcopy(mat)
        part.textures = [found[t['id']] for t in mat['textures']]
        props = dict(mat['props'])
        part.palette = len(props.get(PALETTE, ())) >= 4 and props[PALETTE][3] > 0
        parts.append(part)
    if not parts:
        return None
    return Gloves(parts, {side: W[b][:3, 3].astype(np.float64) for side, b in hand.items()})


# ------------------------------------------------------------------------------------------------ on the look
def side_of(x):
    """'R' or 'L' per x (TTT2 space)."""
    return np.where(np.asarray(x) < 0, 'R', 'L')


def hand_points(t3model, tp, side):
    """The Tekken 3 model's points on the side's hand slot in the T-pose (TTT2 space)."""
    hand = look3ds.ARMS[side][3]
    pts = [AXES @ np.asarray(p, np.float64) for poly in tp.polys for p, src in zip(poly.pos, poly.src)
           if max(src, key=lambda s: s[2])[0] == hand]
    return np.array(pts).reshape(-1, 3)


def _extents(pts, joint, out):
    """(how far past the joint, height, depth) of the points past the wrist joint (out: the arm's side of x)."""
    past = pts[out * (pts[:, 0] - joint[0]) > 0]
    if len(past) < 3:
        return None
    return np.array([float((out * (past[:, 0] - joint[0])).max()), float(np.ptp(past[:, 1])),
                     float(np.ptp(past[:, 2]))])


def scale(gloves, t3model, tp):
    """The gloves' one scale (the rule above), the mean of the two hands'; None when either has nothing to measure."""
    out = []
    for side, o in OUT.items():
        theirs = _extents(hand_points(t3model, tp, side), tp.joints[look3ds.ARMS[side][3]], o)
        pts = np.concatenate([p.pos[side_of(p.pos[:, 0]) == side] for p in gloves.parts])
        mine = _extents(pts, gloves.joints[side], o)
        if theirs is None or mine is None or (mine <= 0).any():
            return None
        out.append(float(np.prod(theirs / mine) ** (1.0 / 3.0)))
    return float(np.mean(out))


def _centre(pts):
    return (pts.min(0) + pts.max(0)) / 2


def shift_of(cuff, look_pts, joint, out):
    """The move across the arm ((0, dy, dz)) centring a cuff's points on the look's forearm points under it (those
    within the cuff's reach along the arm and up to half of it nearer the body; failing that, within all of it each
    way): zero when either is empty."""
    if not len(cuff) or not len(look_pts):
        return np.zeros(3)
    d_cuff = out * (cuff[:, 0] - joint[0])
    lo, hi = float(d_cuff.min()), float(d_cuff.max())
    reach = max(hi - lo, 1e-6)
    d = out * (look_pts[:, 0] - joint[0])
    for before, after in ((0.5, 0.0), (1.0, 1.0)):
        under = look_pts[(d >= lo - before * reach) & (d <= hi + after * reach)]
        if len(under):
            move = _centre(under) - _centre(cuff)
            return np.array([0.0, move[1], move[2]])
    return np.zeros(3)


def into_cuff(pts, cuff, joint, out, keep=CUFF_ROOM, start=None, taper=TAPER):
    """The look's forearm points `pts` (TTT2 space) drawn into a cuff (its points `cuff`): across the arm, each point
    outside the ellipse of `keep` x the cuff's half height and depth about its middle is moved onto it, fully from
    `start` (a distance past the wrist joint along the arm; None: where the cuff begins, nearer the body) on, fading
    out over `taper` x the cuff's length before that."""
    pts = np.array(pts, np.float64)
    if not len(cuff) or not len(pts):
        return pts
    d_cuff = out * (cuff[:, 0] - joint[0])
    lo, length = float(d_cuff.min()), max(float(np.ptp(d_cuff)), 1e-6)
    lo = lo if start is None else min(lo, start)
    lo_c, hi_c = cuff.min(0), cuff.max(0)
    mid = (lo_c + hi_c) / 2
    half = np.maximum((hi_c - lo_c) / 2 * keep, 1e-6)
    d = out * (pts[:, 0] - joint[0])
    t = np.clip((d - (lo - taper * length)) / (taper * length), 0, 1)
    t = t * t * (3 - 2 * t)
    off = pts[:, 1:] - mid[1:]
    e = np.sqrt(((off / half[1:]) ** 2).sum(1))
    target = mid[1:] + off / np.maximum(e, 1.0)[:, None]
    pts[:, 1:] += t[:, None] * (target - pts[:, 1:])
    return pts


def crossings(points, direction, tris):
    """How many triangles (m, 3, 3) the ray from each point (n, 3) along `direction` crosses -> (n,) int."""
    points = np.asarray(points, np.float64).reshape(-1, 3)
    tris = np.asarray(tris, np.float64).reshape(-1, 3, 3)
    if not len(points) or not len(tris):
        return np.zeros(len(points), np.int64)
    d = np.asarray(direction, np.float64)
    a, e1, e2 = tris[:, 0], tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    p = np.cross(d, e2)                                     # (m, 3)
    det = (e1 * p).sum(1)
    ok = np.abs(det) > 1e-12
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    s = points[:, None, :] - a[None, :, :]                  # (n, m, 3)
    u = (s * p[None]).sum(2) * inv
    q = np.cross(s, e1[None])
    v = (q * d).sum(2) * inv
    t = (q * e2[None]).sum(2) * inv
    hit = ok[None] & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6)
    return hit.sum(1)


ACROSS = ((0.0, 1.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, 1.0), (0.0, 0.0, -1.0))


def inside(points, parts):
    """Whether each point is enclosed by the glove (its polygons `parts`, each a (m, 3, 3) triangle array): of the rays
    from it across the arm (up, down, forward, back) all but one at most meet it (a cuff has a wall and a lining: a
    point in its hole or in its wall is enclosed, a point beside it is not; one ray may leave through the cuff's lace
    slit)."""
    points = np.asarray(points, np.float64).reshape(-1, 3)
    tris = np.concatenate([np.asarray(t, np.float64).reshape(-1, 3, 3) for t in parts]) if parts else \
        np.zeros((0, 3, 3))
    met = np.zeros(len(points), np.int64)
    for direction in ACROSS:
        met += crossings(points, direction, tris) > 0
    return met >= len(ACROSS) - 1


SAMPLES = 4                         # a triangle is checked at the points of this barycentric grid (corners included)


def samples(tris_pos):
    """Points of each triangle ((m, 3, 3)) on a barycentric grid -> (m x k, 3)."""
    g = [(i / SAMPLES, j / SAMPLES) for i in range(SAMPLES + 1) for j in range(SAMPLES + 1 - i)]
    w = np.array([(1 - a - b, a, b) for a, b in g])
    return np.einsum('kc,mcx->mkx', w, np.asarray(tris_pos, np.float64).reshape(-1, 3, 3)).reshape(-1, 3)


ROOMS = (0.9, 0.85, 0.8, 0.75, 0.7, 0.65, 0.6, 0.55, 0.5)     # into_cuff's room, tried in turn


def fit_forearm(pos, tris, arm, cuff, glove_tris, joint, out, reach):
    """The look's positions (n, 3) with this side's forearm drawn into the glove's cuff (into_cuff) by the largest
    room of ROOMS that leaves no point of the look's arm triangles inside the glove's reach (past the cuff's lip, up
    to `reach` past the wrist joint) outside the glove (inside(): the glove's polygons `glove_tris`), every corner of
    a triangle reaching into the cuff fully drawn in -> (positions, room, points left outside)."""
    pos = np.asarray(pos, np.float64)
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    if not len(cuff) or not len(tris):
        return pos, None, 0
    d_cuff = out * (cuff[:, 0] - joint[0])
    lo = float(d_cuff.min())
    lip = lo + MOUTH * float(np.ptp(d_cuff))
    mine = tris[arm[tris].all(1)]
    d = out * (pos[:, 0] - joint[0])
    reaching = mine[(d[mine] >= lo).any(1)]
    if not len(reaching):
        return pos, None, 0
    start = float(d[reaching].min())
    idx = np.flatnonzero(arm)
    best = None
    for room in ROOMS:
        moved = pos.copy()
        moved[idx] = into_cuff(pos[idx], cuff, joint, out, keep=room, start=start)
        pts = samples(moved[reaching])
        dd = out * (pts[:, 0] - joint[0])
        pts = pts[(dd > lip) & (dd < reach)]
        left = int((~inside(pts, glove_tris)).sum())
        if best is None or left < best[2]:
            best = (moved, room, left)
        if left == 0:
            break
    return best


def arm_slots(x, side, joints, wrist=None):
    """{slot: share} of a point of a side's arm at x (TTT2 space): the look's arm rule (look3ds.arm_ramps; wrist: the
    hand's ramp ending there)."""
    clav, upper, fore, hand = look3ds.ARMS[side]
    a, b, c = look3ds.arm_ramps(abs(x), side, joints, wrist)
    w = {clav: 1 - a, upper: a * (1 - b), fore: b * (1 - c), hand: c}
    total = sum(w.values())
    return {k: v / total for k, v in w.items() if v > 1e-6}


def rewrist(pos, slots, joints, rims):
    """The look's slots [{slot: w}] with each side's arm share re-split by the arm rule whose hand ramp ends at the
    side's rim (rims {'R'/'L': distance from the middle}); points nearer the middle than the moved ramp keep theirs."""
    band = {side: look3ds.BAND * (abs(joints[look3ds.ARMS[side][3]][0]) - abs(joints[look3ds.ARMS[side][1]][0]))
            for side in rims}
    out = []
    for x, d in zip(np.asarray(pos, np.float64)[:, 0], slots):
        for side, rim in rims.items():
            arm = look3ds.ARMS[side]
            share = sum(d.get(k, 0.0) for k in arm)
            if share <= 0 or abs(x) < rim - 2 * band[side]:
                continue
            d = {k: w for k, w in d.items() if k not in arm}
            for k, w in arm_slots(x, side, joints, rim).items():
                d[k] = d.get(k, 0.0) + share * w
        out.append(d)
    return out


class Fitted:
    """The gloves on the look: parts [(Part, first vertex in the rebound)], scale, shifts {'R'/'L': (3,)}, rims
    {'R'/'L': the cuffs' open ends (distance from the middle)}, covered (the look's triangles left out), rooms
    {'R'/'L': (fit_forearm's room, points left outside)}."""


def put_on(gloves, rebound, t3model, tp, log=None):
    """The gloves put on the look's hands (rebound: look3ds.Rebound, changed in place: the gloves' vertices and
    meshes (texture names (NAME, k)) added, the look's hands under them left out) -> Fitted, or None (the gloves left
    off, said in one line)."""
    s = scale(gloves, t3model, tp)
    if s is None:
        if log:
            log('%s: no gloves (the hands cannot be measured)' % look3ds.LOG_PREFIX)
        return None
    joints = {side: np.asarray(tp.joints[look3ds.ARMS[side][3]], np.float64) for side in OUT}
    placed = []
    for p in gloves.parts:
        sides = side_of(p.pos[:, 0])
        q = np.zeros_like(p.pos)
        for side in OUT:
            m = sides == side
            q[m] = joints[side] + s * (p.pos[m] - gloves.joints[side])
        placed.append((q, sides))
    shifts, rims = {}, {}
    for side, o in OUT.items():
        cuff = np.concatenate([q[(sides == side) & (o * (q[:, 0] - joints[side][0]) < 0)] for q, sides in placed])
        arm = rebound.shares[:, look3ds.PARTS.index('arm ' + side)] > ARM_SHARE
        shifts[side] = shift_of(cuff, rebound.pos[arm], joints[side], o)
        ends = np.concatenate([o * q[sides == side][:, 0] for q, sides in placed])
        rims[side] = float(ends.min()) if len(ends) else abs(float(joints[side][0]))
    # the look's arms: on the hand alone from the gloves' rims on (a glove holds the wrist stiff: the forearm inside
    # the cuff moves with it, a twist of the wrist is taken by the forearm before the cuff)
    rebound.slots = rewrist(rebound.pos, rebound.slots, tp.joints, rims)
    # the look's hands under the gloves left out
    covered = 0
    past = np.zeros(len(rebound.pos), bool)
    for side, o in OUT.items():
        arm = rebound.shares[:, look3ds.PARTS.index('arm ' + side)] > ARM_SHARE
        past |= arm & (o * (rebound.pos[:, 0] - joints[side][0]) > 0)
    meshes = []
    for first, count, tris, name in rebound.meshes:
        keep = ~past[np.asarray(tris, np.int64) + first].all(1)
        covered += int((~keep).sum())
        meshes.append((first, count, np.asarray(tris, np.int64)[keep], name))
    # the look's forearms drawn into the cuffs
    pos = np.array(rebound.pos, np.float64)
    tris_all = np.concatenate([np.asarray(t, np.int64).reshape(-1, 3) + f for f, _, t, _ in meshes])
    rooms = {}
    for side, o in OUT.items():
        here = [(q + shifts[side], sides == side) for q, sides in placed]
        cuff = np.concatenate([q[m & (o * (q[:, 0] - joints[side][0]) < 0)] for q, m in here])
        glove_tris = [q[p.tris[m[p.tris].all(1)]] for p, (q, m) in zip(gloves.parts, here)]
        reach = max(float((o * (q[m][:, 0] - joints[side][0])).max()) for q, m in here if m.any())
        arm = rebound.shares[:, look3ds.PARTS.index('arm ' + side)] > ARM_SHARE
        pos, room, left = fit_forearm(pos, tris_all, arm, cuff, glove_tris, joints[side], o, reach)
        rooms[side] = (room, left)
    moved = float(np.linalg.norm(pos - rebound.pos, axis=1).max()) if len(pos) else 0.0
    rebound.pos = pos
    # the gloves' vertices and meshes
    pos, nrm, uv, slots = [rebound.pos], [rebound.nrm], [rebound.uv], list(rebound.slots)
    first = len(rebound.pos)
    fitted = Fitted()
    fitted.parts, fitted.scale, fitted.shifts, fitted.covered, fitted.rooms = [], s, shifts, covered, rooms
    fitted.rims = rims
    for k, (p, (q, sides)) in enumerate(zip(gloves.parts, placed)):
        q = q + np.array([shifts[side] for side in sides]).reshape(-1, 3)
        n = p.nrm / np.maximum(np.linalg.norm(p.nrm, axis=1, keepdims=True), 1e-9)
        pos.append(q)
        nrm.append(n)
        uv.append(p.uv)
        slots += [arm_slots(x, side, tp.joints, rims[side]) for x, side in zip(q[:, 0], sides)]
        meshes.append((first, len(q), p.tris, (NAME, k)))
        fitted.parts.append((p, first))
        first += len(q)
    rebound.pos, rebound.nrm, rebound.uv = np.concatenate(pos), np.concatenate(nrm), np.concatenate(uv)
    rebound.slots, rebound.meshes = slots, meshes
    rebound.own = getattr(rebound, 'own', {})
    for k, p in enumerate(gloves.parts):
        rebound.own[(NAME, k)] = p
    if log:
        log('%s: gloves on (%d polygons, %d vertices, scale %.3f; cuffs moved %s mm across onto the forearms, the '
            'forearms drawn into them (%s) by %.1f mm at most; %d triangles of the hands under them left out)' % (
                look3ds.LOG_PREFIX, len(gloves.parts), sum(len(p.pos) for p in gloves.parts), s,
                ' / '.join('%s (%.0f, %.0f)' % (side, shifts[side][1], shifts[side][2]) for side in OUT),
                ' / '.join('%s room %s, %d points out' % (side, '-' if rooms[side][0] is None else
                                                          '%.2f' % rooms[side][0], rooms[side][1]) for side in OUT),
                moved, covered))
    return fitted


# ------------------------------------------------------------------------------------------------ colours
def coloured(rgba, colour):
    """A colourable cloth's first texture (its grey) in `colour` (RGB 0..1) as TTT2 colours it: 2 x grey x colour."""
    img = np.asarray(rgba, np.uint8)
    grey = img[..., :3].astype(np.float64).mean(-1, keepdims=True) / 255.0
    out = img.copy()
    out[..., :3] = np.clip(2.0 * grey * np.asarray(colour, np.float64) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    out[..., 3] = 255
    return out


def colour_of(t3model, vram):
    """The gloves' colour (RGB 0..1) of a Tekken 3 costume: the colour of its hand slots' texels (look3ds.disc_skin),
    or None."""
    hsv = look3ds.disc_skin(t3model, vram, slots=tuple(look3ds.ARMS[side][3] for side in OUT))
    return None if hsv is None else look3ds.rgb(np.asarray(hsv, np.float64))


def images(fitted, colour):
    """{texture name: RGBA} of the gloves for one costume: colourable polygons in `colour` (None: their grey as it
    is), the others in their own colours."""
    out = {}
    for k, (p, _) in enumerate(fitted.parts):
        img = p.textures[0][0]
        out[(NAME, k)] = coloured(img, colour) if (p.palette and colour is not None) else np.asarray(img, np.uint8)
    return out


def material(part, template, ids, bank, name):
    """The NUD material of a glove polygon: its own, the palette off (the template's NU_vReg_04), slot 0 = `ids`
    (the costume's colour texture), the others its own textures (added to the bank)."""
    mat = copy.deepcopy(part.material)
    off = dict(template[0]['props']).get(PALETTE)
    props = []
    for n, v in mat['props']:
        if n == PALETTE:
            v = list(off) if off is not None else [0.0] * len(v)
        props.append((n, v))
    mat['props'] = props
    for k, t in enumerate(mat['textures']):
        if k == 0:
            t['id'] = ids
            continue
        rgba, fmt = part.textures[k]
        mean = np.asarray(rgba, np.float64).reshape(-1, 4).mean(0).round().astype(int)
        kind = 'nrm' if cmodel.normal_slot({'mean': mean, 'fmt': fmt}, strict=False) else NAME
        t['id'] = bank.add((kind, name, k), rgba, fmt)
    return mat
