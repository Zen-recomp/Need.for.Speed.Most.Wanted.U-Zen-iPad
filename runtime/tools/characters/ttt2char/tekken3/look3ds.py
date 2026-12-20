"""Another look for a Tekken 3 fighter, from the player's own Nintendo 3DS game with the same fighter in it (Gon: the
definition's LOOK_3DS): its model, textures and voice drawn on and played by the Tekken 3 fighter, whose skeleton,
clips, moveset, hit points, hurt cylinders, effects, portrait and command list stay exactly Tekken 3's. Optional:
without the 3DS game (or with any other file) the import makes the Tekken 3 look, byte for byte the same pack.

Which files. The player's image is read in place (ctr/container.py: a card image, trimmed or not, or a bare NCCH or
RomFS; an encrypted one is refused, no key is ever used). The model is a part of the game's packed archive
(ctr/irarc.py, found by structure) of the size and SHA-1 the definition pins; the voice is the game's sound archive
(ctr/sound.py, found by its magic) of the digest the definition pins, its waves picked by their own digests. Nothing
of the game is named or numbered here: every bone, mesh and sound is found by a rule or a hash at import time.

The model on the Tekken 3 skeleton (rebind()). The pack's skeleton, T-pose and clips are Tekken 3's (skeleton3,
motion3: every bone driven by a Tekken 3 slot), so the 3DS mesh is put into that T-pose and skinned to those bones:
1. Roles (bone_roles): the 3DS skeleton's bones by structure and place alone: the root, the body, the pelvis and
   torso (the body's two children, lower and higher), the legs (chains off the middle of the pelvis), the tail (the
   chain behind it on the middle), the arms (chains off the middle of the torso), the neck, the head and the head's
   own bones (the jaw: a child with no children; the upper face and its brow). Sides by the sign of x.
2. Pose (repose): the 3DS bind holds the arms forward and the feet turned out; the arms are turned to point straight
   out to the sides as Tekken 3's T-pose holds them, each foot about the vertical through its ankle so that its long
   horizontal axis (its toes, away from the ankle) points forward.
3. Volumes (fit_maps): the mesh in parts (head: the head's bones and every rigid part on them; body; each leg above its
   ankle; each foot below it; each arm; the tail), each part's box mapped onto the box of the Tekken 3 mesh's
   matching slots in the T-pose, axis by axis (the head uniformly, by height, standing on its box's floor and centred
   in it; each foot uniformly, its heel at the box's back, so its toes keep their lengths; the arms along their
   length, their girth at the body's scale; the tail across at the body's scale, along from where the body's map puts
   its root to the Tekken 3 tail's tip). Each vertex takes its parts' maps blended
   by shares that are its skin's spread over the mesh (smooth()): the seams where parts meet become smooth bands, and
   separate meshes that touch (the head on the neck) move together. So the 3DS fighter takes Tekken 3's proportions
   (his height, his joints inside the right limbs) and keeps his own shape and textures.
4. Skin (slot_weights): the head's share on the head's slot (Tekken 3's head is one rigid piece: the jaw stays shut,
   the eyes open, as Tekken 3 draws him), the body's on the pelvis and torso as the 3DS skin splits them, each leg's
   by height (thigh, shin, foot at Tekken 3's knee and ankle, blended over BAND), each arm's by its distance from the
   middle (clavicle, upper arm, forearm, hand at Tekken 3's joints), the tail's along the tail (skeleton3's spread on
   the springs).
Textures are the 3DS game's own at their own size (the pack's BC1); materials the donor's skin template (body3).

Costume 2: the 3DS game has one look. When his Tekken 3 second costume wears a shell over the first (shell3.t3_shell)
and the definition names a TTT2 fighter's shell (LOOK_3DS['shell']), the second costume is the 3DS look with that
shell on his back (shell3.py); otherwise (recolour) the 3DS look with its skin's colour moved to the skin colour of
Tekken 3's second costume (that costume's head texels, measured at import), its other colours kept.

Voice (Clips): every Tekken 3 voice clip the definition's LOOK_3DS['voice'] table names a 3DS wave for (by the wave's
digest, per kind and position in Tekken 3's lists) is replaced by that wave, decoded, resampled to voice3.OUT_RATE and
matched in loudness to the Tekken 3 clip it replaces (ctr/sound_level.py); the others stay Tekken 3's. The 3DS look's
own shouts (own_shouts: the table's 'moves', 3DS sounds on moves Tekken 3 leaves silent) are appended to his shouts in
their order, at his Tekken 3 shouts' middle loudness: the 3DS look's moveset (only that look's: voiced) says them as
the shouts past his Tekken 3 list (moveset3.Graft3.look_voice_rows). (The Tekken 3 look's has no such rows: TTT2 plays
a move's shout n as shout n modulo the list's count, so a shout past his list would say one of his others.)

Written for this project (no third-party code).
"""
import collections
import hashlib

import numpy as np

from .. import InputError
from ..ctr import cgfx, container, sound, sound_level
from .image3ds import find_model
from . import body3, model3, skeleton3

AXES = model3.AXES
EPS = 1e-3                          # 3DS units: a bone this far off the middle is on a side
SMOOTH_STEPS = 24                   # blend steps of the parts' shares over the mesh (smooth())
SMOOTH_RATE = 0.5
TOUCH = 0.03                        # how near (a share of his height) vertices of separate meshes count as touching
BAND = 0.12                         # a joint's blend between two bones: this share of the limb's length each side
# the Tekken 3 model's slots (model3 / skeleton3) by part: the arms' clavicle, upper arm, forearm, hand; the legs'
# thigh, shin, foot
ARMS = {'R': (3, 4, 5, 6), 'L': (7, 8, 9, 10)}
LEGS = {'R': (12, 13, 14), 'L': (15, 16, 17)}
BODY_SLOTS = (skeleton3.ROOT_SLOT, skeleton3.TORSO, skeleton3.PELVIS)
LOG_PREFIX = '3DS look'
SHOUTS = ('atk', 'm')               # his shouts' kind (voice3.kinds_of: a move's shout n is the n-th)


class LookError(InputError):
    """The 3DS model is not shaped as the rules expect (roles, parts)."""


# ------------------------------------------------------------------------------------------------ the files
class Look:
    """The 3DS game's look for a fighter: cgfx (ctr/cgfx.Cgfx of the pinned model part), model (its skeletal
    model), sounds (ctr/sound.Archive of the pinned sound archive, or None: Tekken 3's voice kept), waves ({digest:
    (wave archive, wave)})."""

    def __init__(self, cgfx_, sounds=None):
        self.cgfx = cgfx_
        models = [m for m in cgfx_.models if m.skeleton is not None and m.meshes]
        if not models:
            raise LookError('the model part holds no skinned model')
        self.model = models[0]
        self.sounds, self.waves = sounds, {}
        if sounds is not None:
            for a in range(len(sounds.archives)):
                archive = sounds.wave_archive(a)
                for n in range(archive.count):
                    self.waves.setdefault(sound.digest(archive.wave(n)), (a, n))


def find_sounds(romfs, pin):
    """The sound archive (sound.Archive) of the RomFS whose digest is `pin`, or None."""
    for path in sound.find_archives(romfs):
        data = romfs.read(path)
        if sound.digest(data) == pin:
            return sound.Archive(data)
    return None


def open_look(path, d, log=print):
    """The definition d's LOOK_3DS from the 3DS game image at `path` -> Look, or None (no path, or a file that is not
    the pinned game: the Tekken 3 look, said in one line)."""
    spec = getattr(d, 'LOOK_3DS', None)
    if not path or not spec:
        return None
    keep = '%s keeps Tekken 3\'s look' % d.NAME
    try:
        image = container.open_image(path)
    except (InputError, OSError, ValueError) as error:
        log('%s: %s cannot be read (%s): %s' % (LOG_PREFIX, path, error, keep))
        return None
    try:
        size, sha1 = spec['model']
        data = find_model(image.romfs, size, sha1)
        if data is None:
            log('%s: %s holds no model of %s known to this importer (%s): %s'
                % (LOG_PREFIX, path, d.NAME, spec.get('game', 'another game or another version'), keep))
            return None
        sounds = find_sounds(image.romfs, spec['voice']['archive']) if spec.get('voice') else None
        if spec.get('voice') and sounds is None:
            log('%s: %s holds no sound archive known to this importer: %s keeps Tekken 3\'s voice'
                % (LOG_PREFIX, path, d.NAME))
        return Look(cgfx.Cgfx(data), sounds)
    except (InputError, OSError, ValueError, KeyError, IndexError) as error:
        log('%s: %s could not be read as %s\'s (%s): %s' % (LOG_PREFIX, path, d.NAME, error, keep))
        return None
    finally:
        image.close()


# ------------------------------------------------------------------------------------------------ the 3DS model
def _chain(children, start):
    out = [start]
    while len(children[out[-1]]) == 1:
        out.append(children[out[-1]][0])
    return out


def bone_roles(model):
    """{bone index: (role, side)} of the model's skeleton by structure and place (the module's rule 1): roles 'root',
    'body', 'pelvis', 'torso', 'neck', 'head', 'jaw', 'upper face', 'brow', 'thigh', 'knee', 'ankle', 'toe' (a leg's
    chain from the pelvis out), 'shoulder', 'elbow', 'hand', 'tail' (side None); side 'L' (x > 0) or 'R'. Bones in
    no chain to a skinned bone are left out."""
    bones = model.skeleton.bones
    n = len(bones)
    parents = [b.parent for b in bones]
    children = {i: [j for j in range(n) if parents[j] == i] for i in range(n)}
    pos = np.array([m[:3, 3] for m in model.skeleton.bind()])
    skinned = set()
    for s in model.shapes:
        for st in s.sets:
            skinned.update(st.bones)
    chains = set()
    for b in skinned:
        while b >= 0 and b not in chains:
            chains.add(b)
            b = parents[b]
    roots = [i for i in range(n) if parents[i] < 0 and i in chains]
    if len(roots) != 1:
        raise LookError('the skeleton has %d roots' % len(roots))
    body = [c for c in children[roots[0]] if c in chains]
    if len(body) != 1:
        raise LookError('the skeleton\'s root has %d bodies' % len(body))
    kids = sorted([c for c in children[body[0]] if c in chains], key=lambda c: pos[c][1])
    if len(kids) != 2:
        raise LookError('the body has %d parts (pelvis and torso expected)' % len(kids))
    pelvis, torso = kids
    roles = {roots[0]: ('root', None), body[0]: ('body', None), pelvis: ('pelvis', None), torso: ('torso', None)}
    for c in children[pelvis]:
        if c not in chains:
            continue
        if abs(pos[c][0] - pos[pelvis][0]) > EPS:
            side = 'L' if pos[c][0] > pos[pelvis][0] else 'R'
            for k, b in enumerate(_chain(children, c)[:4]):
                roles[b] = (('thigh', 'knee', 'ankle', 'toe')[k], side)
        elif pos[c][2] < pos[pelvis][2]:
            for b in _chain(children, c):
                roles[b] = ('tail', None)
    for c in children[torso]:
        if c not in chains:
            continue
        if abs(pos[c][0] - pos[torso][0]) > EPS:
            side = 'L' if pos[c][0] > pos[torso][0] else 'R'
            for k, b in enumerate(_chain(children, c)[:3]):
                roles[b] = (('shoulder', 'elbow', 'hand')[k], side)
        else:
            roles[c] = ('neck', None)
            heads = [h for h in children[c] if h in chains]
            if len(heads) != 1:
                raise LookError('the neck has %d heads' % len(heads))
            roles[heads[0]] = ('head', None)
            for f in children[heads[0]]:
                if f not in chains:
                    continue
                if children[f]:
                    roles[f] = ('upper face', None)
                    stack = list(children[f])
                    while stack:
                        g = stack.pop()
                        roles[g] = ('brow', None)
                        stack += children[g]
                else:
                    roles[f] = ('jaw', None)
    found = {r for r, _ in roles.values()}
    missing = {'head', 'thigh', 'ankle', 'shoulder', 'hand', 'tail'} - found
    if missing:
        raise LookError('the skeleton has no %s by the rules' % ', '.join(sorted(missing)))
    left = sorted(b for b in skinned if b not in roles)
    if left:
        raise LookError('skinned bones %s have no role' % left)
    return roles


def skin(shape):
    """Per vertex of a cgfx shape its skin: (bones (n, k) skeleton bone indices, weights (n, k)); a rigid or
    unskinned set's vertices wholly on their one bone (bone -1: none)."""
    n = shape.count
    idx = shape.values(cgfx.BONE_INDEX)
    wts = shape.values(cgfx.BONE_WEIGHT)
    k = 1 if idx is None else idx.shape[1]
    bones = np.full((n, k), -1, np.int64)
    weights = np.zeros((n, k))
    for s in shape.sets:
        used = np.unique(s.triangles())
        if not s.bones:
            continue
        palette = np.asarray(s.bones, np.int64)
        if s.skinning == cgfx.SKIN_SMOOTH and idx is not None:
            ii = np.clip(idx[used].astype(np.int64), 0, len(palette) - 1)
            ww = wts[used] if wts is not None else np.ones((len(used), 1))
            c = min(ii.shape[1], ww.shape[1])
            bones[used, :c] = palette[ii[:, :c]]
            weights[used, :c] = ww[:, :c]
        else:
            which = idx[used, 0].astype(np.int64) if (s.skinning == cgfx.SKIN_RIGID and idx is not None) \
                else np.zeros(len(used), np.int64)
            bones[used, 0] = palette[np.clip(which, 0, len(palette) - 1)]
            weights[used, 0] = 1.0
    total = weights.sum(1, keepdims=True)
    weights = np.where(total > 0, weights / np.where(total > 0, total, 1), 0)
    return bones, weights


def _turn(a, b):
    """The smallest rotation (3x3) turning direction a onto direction b."""
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v, c = np.cross(a, b), float(a @ b)
    if np.linalg.norm(v) < 1e-9:
        if c > 0:
            return np.eye(3)
        axis = np.cross(a, [1.0, 0, 0] if abs(a[0]) < 0.9 else [0, 1.0, 0])
        axis /= np.linalg.norm(axis)
        return 2 * np.outer(axis, axis) - np.eye(3)
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx / (1 + c)


def repose(model, roles):
    """The model's bone locals (4x4 list) in the pose its mesh is fitted in (rule 2): each arm from its shoulder
    to its hand turned to point straight out to its side, each foot turned about the vertical through its ankle
    to point forward."""
    sk = model.skeleton
    local = [b.transform() for b in sk.bones]
    by = collections.defaultdict(list)
    for b, (role, side) in roles.items():
        by[(role, side)].append(b)
    world = sk.world(local)
    for side, sx in (('L', 1.0), ('R', -1.0)):
        sh, hands = by.get(('shoulder', side)), by.get(('hand', side))
        if not sh or not hands:
            continue
        a = world[hands[0]][:3, 3] - world[sh[0]][:3, 3]
        turn = _turn(a, np.array([sx, 0.0, 0.0]))
        _turn_bone(sk, local, world, sh[0], turn)
        world = sk.world(local)
    for side in ('L', 'R'):
        ankles = by.get(('ankle', side))
        if not ankles:
            continue
        ankle = ankles[0]
        axis = foot_axis(model, roles, side)
        if axis is None:
            continue
        a = np.array([axis[0], 0.0, axis[1]])
        turn = _turn(a, np.array([0.0, 0.0, 1.0]))
        _turn_bone(sk, local, world, ankle, turn)
        world = sk.world(local)
    return local


def _turn_bone(sk, local, world, b, turn):
    """Turns bone b (and so its children) by `turn` (a world-space 3x3) about its own joint."""
    w = world[b]
    m = np.eye(4)
    m[:3, :3] = w[:3, :3].T @ turn @ w[:3, :3]          # (bone frames are rotations with no scale in a bind)
    local[b] = local[b] @ m


def foot_axis(model, roles, side):
    """The long horizontal axis (x, z) of a foot in the bind: the principal direction of the vertices on its ankle
    and toe bones under its ankle joint, signed away from the ankle; None when there are none."""
    bind = model.skeleton.bind()
    feet = {b for b, r in roles.items() if r in (('ankle', side), ('toe', side))}
    ankle = next(b for b, r in roles.items() if r == ('ankle', side))
    joint = bind[ankle][:3, 3]
    posed = cgfx.pose(model, bind)
    pts = []
    for k, mesh in enumerate(model.meshes):
        if not mesh.visible:
            continue
        bones, weights = skin(model.shapes[mesh.shape])
        top = bones[np.arange(len(bones)), weights.argmax(1)]
        sel = np.isin(top, list(feet)) & (posed[k][0][:, 1] < joint[1])
        pts.append(posed[k][0][sel])
    pts = np.concatenate(pts) if pts else np.zeros((0, 3))
    if len(pts) < 3:
        return None
    xz = pts[:, [0, 2]]
    centre = xz.mean(0)
    _, _, vt = np.linalg.svd(xz - centre, full_matrices=False)
    axis = vt[0]
    if (centre - joint[[0, 2]]) @ axis < 0:
        axis = -axis
    return axis


# ------------------------------------------------------------------------------------------------ the fit
PARTS = ('head', 'body', 'leg R', 'leg L', 'foot R', 'foot L', 'arm R', 'arm L', 'tail')


def _part_of(role, side):
    if role in ('head', 'jaw', 'upper face', 'brow'):
        return 'head'
    if role in ('thigh', 'knee', 'ankle', 'toe'):
        return 'leg ' + side
    if role in ('shoulder', 'elbow', 'hand'):
        return 'arm ' + side
    if role == 'tail':
        return 'tail'
    return 'body'


class Source:
    """The 3DS model's visible meshes in the fitted pose: per vertex (all meshes in a row) pos, nrm (3DS units), uv
    (v up, coordinators applied), part shares (n, len(PARTS)), skin (bones, weights), bind_pos, bind_nrm (in the 3DS
    game's own bind); meshes [(first vertex, count, triangles (local), texture name)]; roles; joints {(role, side):
    bind position after the pose}."""


def source(model, textures=None):
    """Source of the cgfx model (rules 1-2): its visible meshes posed by repose()."""
    roles = bone_roles(model)
    local = repose(model, roles)
    world = model.skeleton.world(local)
    posed = cgfx.pose(model, world)
    bind = cgfx.pose(model, model.skeleton.bind())
    src = Source()
    src.roles = roles
    src.joints = {}
    for b, r in roles.items():
        src.joints.setdefault(r, world[b][:3, 3].copy())
    pos, nrm, uv, shares, sb, sw, meshes, bpos, bnrm = [], [], [], [], [], [], [], [], []
    count = 0
    for k, mesh in enumerate(model.meshes):
        if not mesh.visible:
            continue
        shape = model.shapes[mesh.shape]
        p, n, tris = posed[k]
        bpos.append(bind[k][0])
        bnrm.append(bind[k][1] if bind[k][1] is not None else np.zeros_like(bind[k][0]))
        bones, weights = skin(shape)
        mat = model.materials[mesh.material]
        t = shape.values(cgfx.TEXCOORD0)
        t = np.zeros((len(p), 2)) if t is None else np.asarray(t[:, :2], np.float64)
        co = mat.coordinators[0] if mat.coordinators else None
        if co is not None:
            t = t * np.array(co.scale) + np.array(co.translation)
        mapper = mat.mappers[0] if mat.mappers else None
        name = mapper.texture if mapper is not None else None
        s = np.zeros((len(p), len(PARTS)))
        for c in range(bones.shape[1]):
            for v in range(len(p)):
                b = bones[v, c]
                if b < 0 or weights[v, c] <= 0:
                    continue
                s[v, PARTS.index(_part_of(*roles.get(b, ('body', None))))] += weights[v, c]
        s[s.sum(1) == 0, PARTS.index('body')] = 1.0
        pos.append(p)
        nrm.append(n if n is not None else np.zeros_like(p))
        uv.append(t)
        shares.append(s)
        sb.append(bones)
        sw.append(weights)
        meshes.append((count, len(p), np.asarray(tris, np.int64), name))
        count += len(p)
    if not meshes:
        raise LookError('the model has no visible mesh')
    width = max(b.shape[1] for b in sb)
    src.pos, src.nrm, src.uv = np.concatenate(pos), np.concatenate(nrm), np.concatenate(uv)
    src.bind_pos, src.bind_nrm = np.concatenate(bpos), np.concatenate(bnrm)
    src.shares = np.concatenate(shares)
    src.bones = np.concatenate([np.pad(b, ((0, 0), (0, width - b.shape[1])), constant_values=-1) for b in sb])
    src.weights = np.concatenate([np.pad(w, ((0, 0), (0, width - w.shape[1]))) for w in sw])
    src.meshes = meshes
    # each leg's vertices under its ankle joint are its foot's
    for side in ('L', 'R'):
        joint = src.joints.get(('ankle', side))
        if joint is None:
            continue
        leg, foot = PARTS.index('leg ' + side), PARTS.index('foot ' + side)
        low = src.pos[:, 1] < joint[1]
        src.shares[low, foot] += src.shares[low, leg]
        src.shares[low, leg] = 0.0
    src.textures = textures
    return src


def neighbours(src, touch):
    """The vertex graph: (a, b) pairs of every triangle edge and of vertices of different meshes (or split copies)
    nearer than `touch`."""
    pairs = []
    for first, _, tris, _ in src.meshes:
        t = tris + first
        pairs += [t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]
    pairs = np.concatenate(pairs)
    p = src.pos
    owner = np.zeros(len(p), np.int64)
    for k, (first, count, _, _) in enumerate(src.meshes):
        owner[first:first + count] = k
    near = []
    for i in range(0, len(p), 512):
        d = np.linalg.norm(p[i:i + 512, None, :] - p[None, :, :], axis=2)
        a, b = np.nonzero(d < touch)
        a = a + i
        keep = a < b
        near.append(np.stack([a[keep], b[keep]], 1))
    pairs = np.concatenate([pairs] + near)
    pairs = np.sort(pairs, 1)
    pairs = pairs[pairs[:, 0] != pairs[:, 1]]
    return np.unique(pairs, axis=0)


def welds(pos, eps=1e-4):
    """Per vertex the number of its group of vertices at the same place (split copies of one vertex: a texture
    seam), numbered from 0."""
    keys = np.round(np.asarray(pos, np.float64) / eps).astype(np.int64)
    _, group = np.unique(keys, axis=0, return_inverse=True)
    return group.reshape(-1)


def weld_mean(values, group):
    """values (n, k) with each weld group's rows replaced by their mean (copies of one vertex move as one)."""
    values = np.asarray(values, np.float64)
    total = np.zeros((group.max() + 1,) + values.shape[1:])
    np.add.at(total, group, values)
    count = np.bincount(group).astype(np.float64)
    return (total / count.reshape((-1,) + (1,) * (values.ndim - 1)))[group]


def smooth(shares, pairs, steps=SMOOTH_STEPS, rate=SMOOTH_RATE):
    """The parts' shares spread over the vertex graph: each step moves every vertex's shares `rate` of the way to
    its neighbours' mean (a part's inside keeps its own; its edges become bands)."""
    s = np.asarray(shares, np.float64).copy()
    n = len(s)
    deg = np.zeros(n)
    np.add.at(deg, pairs[:, 0], 1)
    np.add.at(deg, pairs[:, 1], 1)
    alone = deg == 0
    for _ in range(steps):
        acc = np.zeros_like(s)
        np.add.at(acc, pairs[:, 0], s[pairs[:, 1]])
        np.add.at(acc, pairs[:, 1], s[pairs[:, 0]])
        mean = acc / np.where(alone, 1, deg)[:, None]
        s = np.where(alone[:, None], s, (1 - rate) * s + rate * mean)
    return s / s.sum(1, keepdims=True)


def target_boxes(t3model, tp):
    """{part: (low, high)} of the Tekken 3 mesh's slots of each part in the T-pose (TTT2 space)."""
    tail = skeleton3.tail_slots(t3model)
    slots = {'head': (skeleton3.HEAD,), 'body': BODY_SLOTS, 'tail': tail,
             'arm R': ARMS['R'], 'arm L': ARMS['L'], 'leg R': LEGS['R'][:2], 'leg L': LEGS['L'][:2],
             'foot R': LEGS['R'][2:], 'foot L': LEGS['L'][2:]}
    pts = collections.defaultdict(list)
    for poly in tp.polys:
        for p, src in zip(poly.pos, poly.src):
            slot = max(src, key=lambda s: s[2])[0]
            pts[slot].append(AXES @ np.asarray(p, np.float64))
    out = {}
    for part, which in slots.items():
        a = [q for s in which for q in pts.get(s, ())]
        if not a:
            raise LookError('the Tekken 3 model has no mesh on slots %s (%s)' % (which, part))
        a = np.array(a)
        out[part] = (a.min(0), a.max(0))
    return out


def fit_maps(src, boxes, shares=None):
    """{part: (scale (3), shift (3))}: each part's box (its vertices whose largest share is the part) onto the Tekken 3
    box (rule 3): axis by axis; the head uniformly by height, on its box's floor, centred; an arm along its length,
    its girth at the scale of the body's height, round the box's middle."""
    shares = src.shares if shares is None else shares
    top = shares.argmax(1)
    body = None
    maps = {}
    order = ['body'] + [p for p in PARTS if p != 'body']
    for part in order:
        sel = top == PARTS.index(part)
        if not sel.any():
            continue
        lo, hi = src.pos[sel].min(0), src.pos[sel].max(0)
        tlo, thi = boxes[part]
        scale = (thi - tlo) / np.maximum(hi - lo, 1e-6)
        if part == 'head':
            s = (thi[1] - tlo[1]) / max(hi[1] - lo[1], 1e-6)
            scale = np.array([s, s, s])
            shift = np.array([(tlo[0] + thi[0]) / 2 - (lo[0] + hi[0]) / 2 * s, tlo[1] - lo[1] * s,
                              (tlo[2] + thi[2]) / 2 - (lo[2] + hi[2]) / 2 * s])
        elif part.startswith('foot'):
            # uniformly (its toes keep their lengths whichever way the foot turns): by the mean of the box's
            # width and length scales, on its floor, its heel at the box's back, centred across
            s = float(np.sqrt(scale[0] * scale[2]))
            scale = np.array([s, s, s])
            shift = np.array([(tlo[0] + thi[0]) / 2 - (lo[0] + hi[0]) / 2 * s, tlo[1] - lo[1] * s, tlo[2] - lo[2] * s])
        elif part == 'tail' and body is not None:
            # across, the body's map (the tail goes on from the body as it leaves it); along, from where the body's
            # map puts its root back to the Tekken 3 tail's tip
            bs, bt = body
            root = hi[2] * bs[2] + bt[2]
            along = (root - tlo[2]) / max(hi[2] - lo[2], 1e-6)
            scale = np.array([bs[0], bs[1], along])
            shift = np.array([bt[0], bt[1], root - hi[2] * along])
        elif part.startswith('arm') and body is not None:
            girth = body[0][1]
            scale = np.array([scale[0], girth, girth])
            shift = np.array([tlo[0] - lo[0] * scale[0], (tlo[1] + thi[1]) / 2 - (lo[1] + hi[1]) / 2 * girth,
                              (tlo[2] + thi[2]) / 2 - (lo[2] + hi[2]) / 2 * girth])
        else:
            shift = tlo - lo * scale
        maps[part] = (scale, shift)
        if part == 'body':
            body = maps[part]
    return maps


def apply_maps(src, maps, shares):
    """Fitted positions and normals (TTT2 space, mm) of the source's vertices: each the blend of its parts' maps by
    its smoothed shares; normals by the blended scale's inverse."""
    scale = np.zeros((len(src.pos), 3))
    shift = np.zeros((len(src.pos), 3))
    for k, part in enumerate(PARTS):
        if part not in maps:
            continue
        s, t = maps[part]
        scale += shares[:, k:k + 1] * s
        shift += shares[:, k:k + 1] * t
    covered = sum(shares[:, PARTS.index(p)] for p in maps)
    covered = np.where(covered > 0, covered, 1)[:, None]
    scale, shift = scale / covered, shift / covered
    pos = src.pos * scale + shift
    nrm = src.nrm / np.maximum(scale, 1e-9)
    length = np.linalg.norm(nrm, axis=1, keepdims=True)
    return pos, nrm / np.where(length > 0, length, 1)


def _ramp(x, at, band):
    """0 below at - band, 1 above at + band, smooth between."""
    t = np.clip((np.asarray(x, np.float64) - (at - band)) / max(2 * band, 1e-9), 0, 1)
    return t * t * (3 - 2 * t)


def arm_ramps(x, side, joints, wrist=None):
    """The ramps (upper arm, forearm, hand: 0 before the joint, 1 past it, blended over BAND) of a point of a side's
    arm at distance x from the middle, at the Tekken 3 joints (TTT2 space) of the T-pose; wrist (a distance from the
    middle, or None): the hand's ramp ends there instead (all on the hand from there on: a glove's rim, gloves3)."""
    clav, upper, fore, hand = ARMS[side]
    xs = [abs(joints[j][0]) for j in (upper, fore, hand)]
    band = BAND * (xs[2] - xs[0])
    at = xs[2] if wrist is None else wrist - band
    return _ramp(x, xs[0], band), _ramp(x, xs[1], band), _ramp(x, at, band)


def slot_weights(src, pos, t3model, tp):
    """Per vertex its Tekken 3 slots' weights [{slot: w}] (rule 4) from the raw shares and fitted positions pos."""
    tail_slots = skeleton3.tail_slots(t3model)
    joints = tp.joints
    out = []
    shares = src.shares
    body_k = PARTS.index('body')
    for v in range(len(pos)):
        w = collections.defaultdict(float)
        s = shares[v]
        p = pos[v]
        if s[PARTS.index('head')] > 0:
            w[skeleton3.HEAD] += s[PARTS.index('head')]
        if s[body_k] > 0:
            # pelvis / torso as the 3DS skin splits the body's bones
            pelvis = torso = 0.0
            for b, wt in zip(src.bones[v], src.weights[v]):
                if b < 0 or wt <= 0:
                    continue
                role = src.roles.get(b, ('body', None))[0]
                if role == 'pelvis':
                    pelvis += wt
                elif role in ('torso', 'neck', 'body', 'root'):
                    torso += wt
            if pelvis + torso <= 0:
                torso = 1.0
            w[skeleton3.PELVIS] += s[body_k] * pelvis / (pelvis + torso)
            w[skeleton3.TORSO] += s[body_k] * torso / (pelvis + torso)
        for side in ('R', 'L'):
            leg = s[PARTS.index('leg ' + side)] + s[PARTS.index('foot ' + side)]
            if leg > 0:
                thigh, shin, foot = LEGS[side]
                hip, knee, ankle = joints[thigh][1], joints[shin][1], joints[foot][1]
                band = BAND * (hip - ankle)
                up = _ramp(p[1], knee, band)
                down = 1 - _ramp(p[1], ankle, band)
                w[thigh] += leg * up
                w[foot] += leg * down * (1 - up)
                w[shin] += leg * (1 - up) * (1 - down)
            arm = s[PARTS.index('arm ' + side)]
            if arm > 0:
                clav, upper, fore, hand = ARMS[side]
                a, b_, c = arm_ramps(abs(p[0]), side, joints)
                w[clav] += arm * (1 - a)
                w[upper] += arm * a * (1 - b_)
                w[fore] += arm * b_ * (1 - c)
                w[hand] += arm * c
        tail = s[PARTS.index('tail')]
        if tail > 0:
            # (skeleton3.weights spreads a tail slot's share over the tail's bones by place; the first slot's)
            w[tail_slots[0]] += tail
        total = sum(w.values())
        out.append({k: x / total for k, x in w.items() if x > 1e-6})
    return out


UNTANGLE_STEPS = 60                 # untangle(): relaxing steps at most
UNTANGLE_RATE = 0.5


def inverted(pos, nrm, tris):
    """Per triangle (m, 3) whether it faces against its corners' normals (its corners wound clockwise about their
    mean normal: folded over)."""
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    a, b, c = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    mean = nrm[tris[:, 0]] + nrm[tris[:, 1]] + nrm[tris[:, 2]]
    return (np.cross(b - a, c - a) * mean).sum(1) < 0


def untangle(pos, nrm, tris, fine, group, steps=UNTANGLE_STEPS, rate=UNTANGLE_RATE):
    """Positions (n, 3) with the folds the pose and the fit made smoothed out: while any triangle that faced its
    normals in the 3DS game (`fine`, per triangle) faces against them (inverted()), its corners and their
    neighbours move `rate` of the way to their neighbours' mean (split copies, `group` (welds()), as one) -> (positions,
    triangles still folded)."""
    pos = np.array(pos, np.float64)
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    fine = np.asarray(fine, bool)
    pairs = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    pairs = np.concatenate([pairs, pairs[:, ::-1]])
    for _ in range(steps):
        bad = fine & inverted(pos, nrm, tris)
        if not bad.any():
            return pos, 0
        move = np.zeros(len(pos), bool)
        move[tris[bad].reshape(-1)] = True
        move |= np.bincount(pairs[:, 1], weights=move[pairs[:, 0]], minlength=len(pos)) > 0
        move = np.bincount(group, weights=move, minlength=group.max() + 1)[group] > 0
        acc = np.zeros_like(pos)
        np.add.at(acc, pairs[:, 0], pos[pairs[:, 1]])
        deg = np.bincount(pairs[:, 0], minlength=len(pos)).astype(np.float64)
        mean = weld_mean(acc, group) / np.maximum(weld_mean(deg[:, None], group), 1)
        pos[move] += rate * (mean[move] - pos[move])
    return pos, int((fine & inverted(pos, nrm, tris)).sum())


def open_loops(tris, group):
    """The open edges of triangles (m, 3) whose corners are welded by `group` (welds()) chained into loops: [[vertex,
    ...]] each in the direction its triangle uses the edges (a cap wound the other way round continues the surface);
    a chain that does not close is left out."""
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    uses = collections.Counter()
    directed = {}
    for t in tris:
        for u, v in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            gu, gv = group[u], group[v]
            if gu != gv:
                uses[(min(gu, gv), max(gu, gv))] += 1
                directed[(gu, gv)] = (u, v)
    after = {}
    for (gu, gv), (u, v) in directed.items():
        if uses[(min(gu, gv), max(gu, gv))] == 1:
            after[gu] = (gv, u)
    loops, done = [], set()
    for start in list(after):
        if start in done:
            continue
        loop, g = [], start
        while g in after and g not in done:
            done.add(g)
            loop.append(after[g][1])
            g = after[g][0]
        if g == start and len(loop) >= 3:
            loops.append(loop)
    return loops


class Rebound:
    """The 3DS model fitted to the Tekken 3 T-pose: pos, nrm (n, 3) TTT2 space; uv (n, 2) v down; slots [{slot: w}];
    meshes [(first, count, triangles, texture name)] as Source's; maps (fit_maps')."""


def rebind(look_or_model, t3model, tp, log=None):
    """The 3DS model (Look or cgfx Model) on the Tekken 3 model's T-pose tp (skeleton3.tpose) -> Rebound."""
    model = look_or_model.model if isinstance(look_or_model, Look) else look_or_model
    src = source(model)
    boxes = target_boxes(t3model, tp)
    height = float(src.pos[:, 1].max() - src.pos[:, 1].min())
    pairs = neighbours(src, TOUCH * height)
    group = welds(src.pos)
    src.shares = weld_mean(src.shares, group)
    shares = weld_mean(smooth(src.shares, pairs), group)
    maps = fit_maps(src, boxes)
    pos, nrm = apply_maps(src, maps, shares)
    tris = np.concatenate([np.asarray(t, np.int64) + f for f, _, t, _ in src.meshes])
    folded = inverted(pos, nrm, tris)
    pos, left = untangle(pos, nrm, tris, ~inverted(src.bind_pos, src.bind_nrm, tris), group)
    r = Rebound()
    r.pos, r.nrm = pos, nrm
    r.uv = np.stack([src.uv[:, 0], 1.0 - src.uv[:, 1]], 1)
    r.meshes = src.meshes
    r.maps, r.source, r.shares = maps, src, shares
    r.slots = slot_weights(src, pos, t3model, tp)
    caps = capped(r, group)
    if log:
        log('%s: %d vertices, %d triangles in %d meshes fitted to Tekken 3\'s T-pose (%s); %d triangles the pose and '
            'the fit folded over smoothed out%s; %d open edges of the body closed (%d caps)' % (
                LOG_PREFIX, len(pos), sum(len(m[2]) for m in src.meshes), len(src.meshes),
                ', '.join('%s x%.0f' % (p, maps[p][0][1]) for p in PARTS if p in maps),
                int((folded & ~inverted(src.bind_pos, src.bind_nrm, tris)).sum()),
                ' (%d still folded)' % left if left else '', sum(caps), len(caps)))
    return r


def capped(r, group):
    """Closes the body's open loops (the 3DS game hides its neck's open top inside the head; the fit and Tekken 3's
    head turns can show it): per loop of vertices whose largest share is the body's (open_loops of every mesh), a
    fan from its middle as a mesh of its own (its texture the loop's mesh's, every vertex at the first loop vertex's
    texel, the loop's skin, the middle's the loop's mean, the cap's normal). r (rebind's Rebound) changed in place
    -> [open edges closed, per cap]."""
    body = PARTS.index('body')
    out, new = [], []
    first = len(r.pos)
    for f, count, tris, name in list(r.meshes):
        for loop in open_loops(np.asarray(tris, np.int64) + f, group):
            loop = np.asarray(loop, np.int64)
            if (r.shares[loop].argmax(1) != body).any():
                continue
            ring = r.pos[loop]
            mid = ring.mean(0)
            # (the loop runs as its triangles use its edges: the cap runs the other way round)
            n = np.cross(ring - mid, np.roll(ring, -1, 0) - mid).sum(0)
            n = -n / max(np.linalg.norm(n), 1e-9)
            k = len(loop)
            at = first + sum(len(x[0]) for x in new)
            pos = np.concatenate([ring, mid[None]])
            uv = np.repeat(r.uv[loop[:1]], k + 1, 0)
            slots = [dict(r.slots[v]) for v in loop]
            m = collections.defaultdict(float)
            for s in slots:
                for b, w in s.items():
                    m[b] += w / k
            shares = np.concatenate([r.shares[loop], r.shares[loop].mean(0, keepdims=True)])
            fan = np.array([[(i + 1) % k, i, k] for i in range(k)], np.int64)
            new.append((pos, np.repeat(n[None], k + 1, 0), uv, slots + [dict(m)], shares, (at, k + 1, fan, name)))
            out.append(k)
    if new:
        r.pos = np.concatenate([r.pos] + [x[0] for x in new])
        r.nrm = np.concatenate([r.nrm] + [x[1] for x in new])
        r.uv = np.concatenate([r.uv] + [x[2] for x in new])
        r.slots = list(r.slots) + [s for x in new for s in x[3]]
        r.shares = np.concatenate([r.shares] + [x[4] for x in new])
        r.meshes = list(r.meshes) + [x[5] for x in new]
    return out


# ------------------------------------------------------------------------------------------------ the pack model
def textures_of(look):
    """{texture name: RGBA (h, w, 4) uint8, row 0 at v = 1} of the look's model's textures (level 0: their own
    size)."""
    out = {}
    for name, t in look.cgfx.textures.items():
        if t.kind == cgfx.IMAGE_TEXTURE:
            out[name] = np.ascontiguousarray(t.rgba(0), np.uint8)
    return out


def bone_weights(rebound, bon, tp, t3model):
    """Per vertex its pack bones and weights ((n, 4) int, (n, 4) float, summing to 1): each slot's share on its
    bone, a tail slot's spread along the tail's bones by place (skeleton3.weights), the four largest kept."""
    slot_bones, tail_bones = skeleton3.skin_bones(bon)
    tail_slots = skeleton3.tail_slots(t3model)
    n = len(rebound.pos)
    bones, weights = np.zeros((n, 4), np.int64), np.zeros((n, 4))
    for v, slots in enumerate(rebound.slots):
        w = skeleton3.weights([(s, None, x) for s, x in sorted(slots.items())], rebound.pos[v], slot_bones,
                              tail_bones, tp.tail, tail_slots)
        top = sorted(w.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
        total = sum(x for _, x in top)
        for k, (b, x) in enumerate(top):
            bones[v, k], weights[v, k] = b, x / total
        bones[v, len(top):] = top[0][0]
    return bones, weights


def facing(tris, nrm, pos):
    """A mesh's triangles as its game winds them (one surface: turning a triangle on its own would turn it inside out
    wherever a pose folds it), all turned over only when most of them go clockwise about their vertices' mean normal
    (TTT2's front faces go counter-clockwise)."""
    tris = np.asarray(tris, np.int64).reshape(-1, 3)
    if len(tris) and inverted(pos, nrm, tris).sum() * 2 > len(tris):
        return tris[:, [0, 2, 1]]
    return tris


def convert(rebound, images, bon, tp, t3model, templates, code='gon', first=None, log=print):
    """(.nud bytes, .nut bytes, info) of the rebound 3DS model with its textures images ({name: RGBA}, textures_of's
    or recoloured), bound to the pack skeleton bon in its T-pose tp (as body3.convert binds Tekken 3's): one polygon
    per texture, the donor's skin material (templates['skin'], body3's materials, its shine as the Tekken 3 look has
    it), texture ids from `first`."""
    from ..convert import model as cmodel, strips
    from ..ttt2 import nud, nut
    first = cmodel.GIDX_BASE if first is None else first
    bones, weights = bone_weights(rebound, bon, tp, t3model)
    face = getattr(rebound, 'face', None)
    if face is not None:                            # (his face joints: face3.look_rig)
        from . import face3
        bones, weights = face3.reweigh(bones, weights, face.weights, skeleton3.skin_bones(bon)[0][skeleton3.HEAD],
                                       skeleton3.names(bon))
    bank = cmodel.TextureBank(first)
    template = templates['skin']
    vt = template[1] if (template[1] & 0xF0) == 0x10 else 0x13
    by_texture = collections.OrderedDict()
    for f, count, tris, name in rebound.meshes:
        by_texture.setdefault(name, []).append((f, count, tris))
    polys, allpos = [], []
    for name, parts in by_texture.items():
        if name not in images:
            raise LookError('the model\'s texture %r is missing' % name)
        ids = bank.add(('look', name), images[name], 0)
        verts_of = np.concatenate([np.arange(f, f + c) for f, c, _ in parts])
        local = {v: i for i, v in enumerate(verts_of)}
        tris = np.concatenate([facing(t + f, rebound.nrm, rebound.pos) for f, _, t in parts])
        tri_idx = np.vectorize(local.get)(tris).astype(np.int64)
        tri_idx = tri_idx[(tri_idx[:, 0] != tri_idx[:, 1]) & (tri_idx[:, 1] != tri_idx[:, 2])
                          & (tri_idx[:, 0] != tri_idx[:, 2])]
        pos, nrm, uv = rebound.pos[verts_of], rebound.nrm[verts_of], rebound.uv[verts_of]
        tan, bit = body3._tangents(pos, nrm, uv, tri_idx)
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
        verts['bones'] = bones[verts_of]
        verts['w'] = weights[verts_of]
        verts['uv'][:, 0, :] = uv
        strip = strips.stripify(tri_idx)
        if not strips.check(tri_idx, strip) or len(strip) >= 0x10000:
            raise LookError('could not make triangle strips for the %d triangles of one texture' % len(tri_idx))
        own = getattr(rebound, 'own', {}).get(name)
        if own is not None:                         # (a glove: its own material, gloves3)
            from . import gloves3
            mat = gloves3.material(own, template, ids, bank, name)
        else:
            mat, _ = body3._material(template, ids, bank)
        polys.append(dict(vtype=vt, uvtype=0x10, pflag=4, tail=bytes(12), indices=np.array(strip, np.uint16),
                          verts=verts, materials=[mat]))
        allpos.append(pos)
    allp = np.concatenate(allpos)
    sph = nud.bounding_sphere(allp)
    hips = skeleton3.names(bon)['KOSHI_jnt']
    meshes = [dict(name=body3.MESH_NAME % code, sphere=sph, center=sph[:3], sort_bias=0.0, zero=0, boneflag=0x2c,
                   singlebind=hips, polys=polys)]
    info = dict(vertices=len(allp), triangles=sum(len(m[2]) for m in rebound.meshes), textures=len(bank.textures),
                texture_bytes=sum(len(m) for t in bank.textures for m in t['mips']))
    log('  %s model: %d triangles, %d vertices, %d textures (%s), %d KB' % (
        LOG_PREFIX, info['triangles'], info['vertices'], info['textures'],
        ', '.join('%dx%d' % (t['w'], t['h']) for t in bank.textures), info['texture_bytes'] // 1024))
    return nud.write(dict(version=0x0201, sphere=sph, bone_first=None, meshes=meshes)), nut.write(bank.textures), info


# ------------------------------------------------------------------------------------------------ costume 2
HUE_BINS = 36                       # a skin colour: the most common hue among the colourful texels, in these bins
COLOURFUL = 0.3                     # saturation and value a texel needs to count
HUE_WIDTH = 30.0                    # degrees round the skin's hue that a recolour moves (fading to nothing at 2x)


def hsv(rgb):
    """RGB (..., 3) in 0..1 -> HSV (hue in degrees)."""
    rgb = np.asarray(rgb, np.float64)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx, mn = rgb.max(-1), rgb.min(-1)
    d = mx - mn
    h = np.zeros_like(mx)
    k = d > 1e-9
    rm = k & (mx == r)
    gm = k & (mx == g) & ~rm
    bm = k & ~rm & ~gm
    h[rm] = ((g - b)[rm] / d[rm]) % 6
    h[gm] = (b - r)[gm] / d[gm] + 2
    h[bm] = (r - g)[bm] / d[bm] + 4
    s = np.where(mx > 1e-9, d / np.where(mx > 1e-9, mx, 1), 0)
    return np.stack([h * 60.0, s, mx], -1)


def rgb(hsv_):
    """HSV (hue in degrees) -> RGB in 0..1."""
    h, s, v = hsv_[..., 0] % 360 / 60.0, hsv_[..., 1], hsv_[..., 2]
    i = np.floor(h).astype(int) % 6
    f = h - np.floor(h)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    table = [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)]
    out = np.zeros(h.shape + (3,))
    for k, (a, b, c) in enumerate(table):
        m = i == k
        out[m] = np.stack([a[m], b[m], c[m]], -1)
    return out


def skin_colour(texels):
    """The skin colour (HSV) of texels (n, 3 or 4) uint8: the median of the colourful texels of the most common hue
    (its bin and the two beside it)."""
    c = hsv(np.asarray(texels, np.float64)[:, :3] / 255.0)
    c = c[(c[:, 1] >= COLOURFUL) & (c[:, 2] >= COLOURFUL)]
    if not len(c):
        return None
    bins = (c[:, 0] / (360.0 / HUE_BINS)).astype(int) % HUE_BINS
    peak = np.bincount(bins, minlength=HUE_BINS).argmax()
    near = np.minimum((bins - peak) % HUE_BINS, (peak - bins) % HUE_BINS) <= 1
    sel = c[near]
    hue = (np.degrees(np.angle(np.exp(1j * np.radians(sel[:, 0])).mean())) + 360) % 360
    return np.array([hue, np.median(sel[:, 1]), np.median(sel[:, 2])])


def recolour(rgba, source, target, width=HUE_WIDTH):
    """The picture (H, W, 4 uint8) with the colours near the skin colour `source` (HSV) moved to `target`: hue turned
    by their difference, saturation and value scaled by their ratios, fully within `width` degrees of the source's
    hue and fading out by twice that; colourless texels (claws, the belly's cream) and other hues kept."""
    img = np.asarray(rgba, np.uint8)
    c = hsv(img[..., :3] / 255.0)
    off = np.abs((c[..., 0] - source[0] + 180) % 360 - 180)
    w = np.clip(2 - off / width, 0, 1) * np.clip(c[..., 1] / COLOURFUL, 0, 1)
    out = c.copy()
    out[..., 0] = c[..., 0] + w * ((target[0] - source[0] + 180) % 360 - 180)
    out[..., 1] = np.clip(c[..., 1] * (1 + w * (target[1] / max(source[1], 1e-6) - 1)), 0, 1)
    out[..., 2] = np.clip(c[..., 2] * (1 + w * (target[2] / max(source[2], 1e-6) - 1)), 0, 1)
    new = img.copy()
    new[..., :3] = np.clip(rgb(out) * 255 + 0.5, 0, 255).astype(np.uint8)
    return new


def disc_skin(model, vram, tp_local=None, slots=(skeleton3.HEAD,)):
    """The skin colour (HSV) of a Tekken 3 costume: skin_colour of the texels its head's triangles sample (its head
    slot: the head is skin, eyes and teeth); of another part's with `slots` (its gloves': the hand slots)."""
    polys = model.build(model.fk(tp_local) if tp_local is not None else model.fk({}), skin_info=True)
    mesh = model3.Mesh(polys)
    texels = []
    pages = {}
    for t in mesh.triangles:
        if not all(any(s in slots for s, _, _ in c.sources) for c in t.corners):
            continue
        page = mesh.pages[t.page]
        if page not in pages:
            pages[page] = vram.page(*page)
        img = pages[page]
        uv = np.array([c.uv for c in t.corners], np.float64)
        for u, v in body3.covered_texels(uv):
            if img[v, u, 3]:
                texels.append(img[v, u])
    return skin_colour(np.array(texels)) if texels else None


def costume_images(images, target):
    """The second costume's textures: every texture of images ({name: RGBA}) with the skin colour of the largest (the
    body's: skin_colour) moved to target (HSV, recolour()); the same images when target is None."""
    if target is None or not images:
        return dict(images)
    body = max(images, key=lambda n: images[n].shape[0] * images[n].shape[1])
    source = skin_colour(images[body].reshape(-1, 4))
    if source is None:
        return dict(images)
    return {name: recolour(img, source, target) for name, img in images.items()}


class Made:
    """What bodies() made, for the costume chooser's renders: rebound (Rebound: the first costume's, his face's rig
    on it), looks [{texture name: RGBA}] per costume, rebounds [Rebound] per costume (one wearing a shell: its own)."""

    def __init__(self, rebound, looks, rebounds=None):
        self.rebound, self.looks = rebound, looks
        self.rebounds = list(rebounds) if rebounds is not None else [rebound] * len(looks)


def bodies(look, fighter, bon, tp, templates, code, first, log=print, gloves=None, shell=None):
    """Both costumes of the fighter (importer3.Fighter: his Tekken 3 models, the first his skeleton's) in the 3DS look
    -> ([(.nud bytes, .nut bytes)] per costume, Made): the 3DS model rebound to his T-pose tp (rebind), costume 1
    with the 3DS textures; a later costume whose Tekken 3 model wears a shell over the first's (shell3.t3_shell)
    with the 3DS textures and `shell` (shell3.find's) put on his back (shell3.put_on), else (or with no shell) with
    them recoloured to the skin of his Tekken 3 costume (disc_skin); each costume's textures from first + n x
    body3.COSTUME_GIDX; gloves (gloves3.find's, or None): put on his hands, each costume's in the colour of that
    Tekken 3 costume's gloves; his face's rig (face3.look_rig: the jaw, the eye layers) as the rebound's face
    (Made.rebound.face)."""
    import copy
    from . import face3, gloves3, shell3
    rebound = rebind(look, fighter.models[0], tp, log)
    fitted = gloves3.put_on(gloves, rebound, fighter.models[0], tp, log) if gloves is not None else None
    images = textures_of(look)
    face3.look_rig(rebound, images, bon, face3.mouth_gap(fighter.models[0], tp), log=log)
    looks, rebounds, shells = [images], [rebound], {}
    for model, vram in list(zip(fighter.models, fighter.vrams))[1:]:
        worn = shell3.t3_shell(fighter.models[0], model, tp) if shell is not None else None
        if worn is not None:
            mine = copy.copy(rebound)
            shells[len(looks)] = shell3.put_on(shell, mine, fighter.models[0], tp, worn[0], worn[1], log)
            rebounds.append(mine)
            looks.append(dict(images))
            if log:
                log('%s: costume %d = the 3DS look with the shell his Tekken 3 costume %d wears' % (
                    LOG_PREFIX, len(looks), len(looks)))
            continue
        target = disc_skin(model, vram)
        rebounds.append(rebound)
        looks.append(costume_images(images, target))
        if log and target is not None:
            log('%s: costume %d = the 3DS look in his Tekken 3 costume %d\'s skin colour (hue %.0f, saturation %.2f, '
                'value %.2f)' % (LOG_PREFIX, len(looks), len(looks), target[0], target[1], target[2]))
    for n, fitted_shell in shells.items():
        looks[n].update(shell3.images(fitted_shell))
    if fitted is not None:
        for n, (model, vram) in enumerate(list(zip(fighter.models, fighter.vrams))[:len(looks)]):
            colour = gloves3.colour_of(model, vram)
            looks[n] = dict(looks[n])
            looks[n].update(gloves3.images(fitted, colour))
            if log:
                log('%s: costume %d\'s gloves in his Tekken 3 costume %d\'s glove colour %s' % (
                    LOG_PREFIX, n + 1, n + 1, 'not found (left grey)' if colour is None else
                    '(R %.2f, G %.2f, B %.2f)' % tuple(colour)))
    out = []
    for n, imgs in enumerate(looks):
        mesh, textures, _ = convert(rebounds[n], imgs, bon, tp, fighter.models[0], templates, code=code,
                                    first=first + n * body3.COSTUME_GIDX, log=log)
        out.append((mesh, textures))
    return out, Made(rebound, looks, rebounds)


def costume_renders(made, fighter, tp, room=None, log=print):
    """{'costume<n>': render} of each costume of `made` (bodies()) as importer3.costume_renders makes the Tekken 3
    look's: in importer3.RENDER_ANIMATION's first frame, fitted to the chooser's pictures (room)."""
    from . import anim3, importer3
    model = fighter.models[0]
    local = root = None
    try:
        pose = fighter.animations[anim3.AnimRef.from_key(importer3.RENDER_ANIMATION)].local(0, fighter.ac)
        local = dict(pose.local)
        local.update(model.rest_rotations())
        root = (np.eye(3), np.zeros(3))
    except (KeyError, IndexError, ValueError) as error:
        log('WARNING: no pose for the costume pictures (%s): they show the model in the T-pose' % error)
    out = {}
    for n, imgs in enumerate(made.looks):
        r = made.rebounds[n]
        pos, nrm = posed(r, model, tp, local, root) if local is not None else (r.pos, r.nrm)
        img = picture(r, imgs, pos, nrm, importer3.RENDER_HEIGHT, importer3.RENDER_TURN)
        out['costume%d' % (n + 1)] = importer3.fit_chooser(img, room)
    return out


# ------------------------------------------------------------------------------------------------ pictures
def posed(rebound, t3model, tp, local=None, root=None):
    """The rebound model's positions and normals (TTT2 space) in a Tekken 3 pose (t3model.fk's local and root): each
    vertex by its slots' moves from the T-pose (a tail slot's: the tail at rest)."""
    world = t3model.fk(local, root)
    moves = {}
    for s, (r, t) in tp.world.items():
        if s in world:
            R = AXES @ np.asarray(world[s][0], np.float64) @ np.asarray(r, np.float64).T @ AXES
            T = AXES @ (np.asarray(world[s][1], np.float64) - np.asarray(world[s][0], np.float64)
                        @ np.asarray(r, np.float64).T @ np.asarray(t, np.float64))
            moves[s] = (R, T)
    pos = np.zeros_like(rebound.pos)
    nrm = np.zeros_like(rebound.nrm)
    for v, slots in enumerate(rebound.slots):
        for s, w in slots.items():
            R, T = moves.get(s, (np.eye(3), np.zeros(3)))
            pos[v] += w * (R @ rebound.pos[v] + T)
            nrm[v] += w * (R @ rebound.nrm[v])
    length = np.linalg.norm(nrm, axis=1, keepdims=True)
    return pos, nrm / np.where(length > 0, length, 1)


def picture(rebound, images, pos, nrm, height=900, turn=-0.25):
    """A picture of the posed model (pos, nrm: posed()'s) textured from images, on a transparent background: (H, W,
    4) uint8, lit from the front, seen from the front a little turned (orthographic), as importer3.render draws the
    Tekken 3 look."""
    c, s = np.cos(turn), np.sin(turn)
    view = np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])
    p = pos @ view.T
    n = nrm @ view.T
    lo, hi = p.min(0), p.max(0)
    k = (height - 8) / max(hi[1] - lo[1], 1e-6)
    W, H = int(np.ceil((hi[0] - lo[0]) * k)) + 8, height
    img = np.zeros((H, W, 4), np.float64)
    depth = np.full((H, W), -np.inf)
    light = np.array([0.3, 0.5, 0.8])
    light /= np.linalg.norm(light)
    sx = (p[:, 0] - lo[0]) * k + 4
    sy = (hi[1] - p[:, 1]) * k + 4
    for f, count, tris, name in rebound.meshes:
        tex = images[name]
        th, tw = tex.shape[:2]
        for tri in np.asarray(tris, np.int64) + f:
            x, y = sx[tri], sy[tri]
            x0, x1 = max(int(np.floor(x.min())), 0), min(int(np.ceil(x.max())), W - 1)
            y0, y1 = max(int(np.floor(y.min())), 0), min(int(np.ceil(y.max())), H - 1)
            if x0 > x1 or y0 > y1:
                continue
            den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
            if abs(den) < 1e-9:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            w0 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
            w1 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
            w2 = 1.0 - w0 - w1
            inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
            if not inside.any():
                continue
            ys, xs = np.nonzero(inside)
            ww = np.stack([w0[inside], w1[inside], w2[inside]], 1)
            z = ww @ p[tri, 2]
            near = z > depth[y0 + ys, x0 + xs]
            if not near.any():
                continue
            ys, xs, ww, z = ys[near], xs[near], ww[near], z[near]
            t = ww @ rebound.uv[tri]
            u = np.clip((t[:, 0] * tw).astype(int), 0, tw - 1)
            v = np.clip((t[:, 1] * th).astype(int), 0, th - 1)
            colour = tex[v, u].astype(np.float64)
            nn = ww @ n[tri]
            nn /= np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-9)
            shade = 0.55 + 0.45 * np.abs(nn @ light)
            depth[y0 + ys, x0 + xs] = z
            img[y0 + ys, x0 + xs, :3] = colour[:, :3] * shade[:, None]
            img[y0 + ys, x0 + xs, 3] = 255.0
    return np.clip(img, 0, 255).astype(np.uint8)


# ------------------------------------------------------------------------------------------------ the voice
class Clips:
    """Tekken 3's voice (voice3.Clips, `base`) with the 3DS waves of the definition's table in place of the clips
    they stand for (convert/voice.py's clip interface: kinds, clips, native, kiai(), damage(), pick()); replaced: the
    number of clips replaced."""

    def __init__(self, base, look, table, code, log=None, own=()):
        from . import voice3
        self.base, self.native = base, getattr(base, 'native', {})
        self.kinds = {key: list(found) for key, found in base.kinds.items()}
        self.replaced, missing, made = 0, [], {}

        def decoded(dg):
            if dg not in made:
                rate, x = sound.Wave(look.sounds.wave(*look.waves[dg])).decode()
                if x.shape[0] > 1:
                    x = np.round(x.astype(np.float64).mean(0, keepdims=True)).astype(np.int16)
                if rate != voice3.OUT_RATE:
                    x = voice3.resample(x, rate, voice3.OUT_RATE)
                made[dg] = x
            return made[dg]
        for key, digests in table.items():
            theirs = base.kinds.get(key)
            if not theirs:
                continue
            out = []
            for k, dg in enumerate(digests):
                ref = theirs[k % len(theirs)]
                if dg is None or dg not in look.waves:
                    if dg is not None:
                        missing.append(dg)
                    out.append(ref)
                    continue
                y, _, _ = sound_level.match(decoded(dg), voice3.OUT_RATE, sound_level.level(ref[2], ref[1]))
                out.append(('%s_3ds_%s_%d' % (code, dg[:8], k), voice3.OUT_RATE, y))
                self.replaced += 1
            if len(digests) < len(theirs):
                out += theirs[len(digests):]
            self.kinds[key] = out
        # the 3DS look's own shouts after his Tekken 3 ones (the moves say shout count + k: a shout list as long as
        # his Tekken 3 list says, short ones padded with a moment of silence, so that k stays the k-th)
        self.own = 0
        if own:
            theirs = base.kinds.get(SHOUTS, [])
            shouts = self.kinds.setdefault(SHOUTS, [])
            listed = getattr(base, 'shouts_listed', len(theirs))
            while len(shouts) < listed:
                shouts.append(('%s_none_%d' % (code, len(shouts)), voice3.OUT_RATE, np.zeros((1, 32), np.int16)))
            del shouts[listed:]
            levels = [sound_level.level(c[2], c[1]) for c in theirs]
            target = float(np.median(levels)) if levels else 0.0
            for k, dg in enumerate(own):
                if dg not in look.waves:
                    missing.append(dg)
                    shouts.append(('%s_3ds_none_%d' % (code, k), voice3.OUT_RATE, np.zeros((1, 32), np.int16)))
                    continue
                y, _, _ = sound_level.match(decoded(dg), voice3.OUT_RATE, target)
                shouts.append(('%s_3ds_%s_own%d' % (code, dg[:8], k), voice3.OUT_RATE, y))
                self.own += 1
        seen, unique = set(), []
        for c in (c for found in self.kinds.values() for c in found):
            if id(c) not in seen:
                seen.add(id(c))
                unique.append(c)
        self.clips = unique
        if log:
            log('%s: %d of Tekken 3\'s voice clips replaced by the 3DS game\'s (%d waves)%s%s' % (
                LOG_PREFIX, self.replaced, len(made),
                ', %d shouts of its own on moves Tekken 3 leaves silent (shouts %d on)' % (
                    self.own, len(self.kinds.get(SHOUTS, ())) - len(own)) if own else '',
                '; %d waves not in the game (Tekken 3\'s kept)' % len(missing) if missing else ''))

    def kiai(self):
        return [c for size in 'sml' for c in self.kinds.get(('atk', size), [])] + self.kinds.get(('org', None), [])

    def damage(self, sizes):
        return [c for size in sizes for c in self.kinds.get(('dmg', size), [])]

    def pick(self, kind, counter):
        from . import voice3
        return voice3._Kinds.pick(self, kind, counter)


def clips(base, look, d, log=None):
    """The fighter's voice for voice.build: Tekken 3's (base) with the look's 3DS waves in it (Clips), or base when
    the look has no sound archive or the definition no table."""
    if not voiced(look, d):
        return base
    return Clips(base, look, d.LOOK_3DS['voice']['clips'], d.CODE, log, own=own_shouts(d)[0])


def voiced(look, d):
    """Whether the look (open_look's, or None) gives the definition d its 3DS game's voice (clips makes it: the game's
    sound archive and the definition's LOOK_3DS voice 'clips'): then the moveset says the look's own shouts too
    (moveset3.Graft3.look_voice)."""
    table = ((getattr(d, 'LOOK_3DS', None) or {}).get('voice') or {}).get('clips')
    return look is not None and look.sounds is not None and bool(table)


def own_shouts(d):
    """The 3DS look's own shouts: the definition's LOOK_3DS['voice']['moves'] ({move key ('m' / 'c' + its number in
    his Tekken 3 moveset): [(frame from 1, or 'hit': its first active frame; wave digest)]}: the 3DS sounds said on
    moves Tekken 3 leaves silent) as (the wave
    digests in the order they are first named, {move key: [(frame, k)]}, k = the digest's place in that order). Said
    only in the 3DS look (voiced: the moveset's rows, moveset3.Graft3.look_voice_rows)."""
    table = ((getattr(d, 'LOOK_3DS', None) or {}).get('voice') or {}).get('moves') or {}
    order, out = [], {}
    for key, said in table.items():
        for frame, dg in said:
            if dg not in order:
                order.append(dg)
            out.setdefault(key, []).append((frame, order.index(dg)))
    return order, out
