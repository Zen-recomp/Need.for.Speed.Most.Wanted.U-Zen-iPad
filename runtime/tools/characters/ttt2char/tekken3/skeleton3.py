"""The pack skeleton of a Tekken 3 fighter (Gon): the donor's TTT2 skeleton with its joints moved onto the Tekken 3
model's, his T-pose, and which TTT2 bone each Tekken 3 skin source goes to. THIS IS THE CONTRACT every model of the
fighter is bound to (the Tekken 3 mesh here, a later 3DS mesh: skinned to the same .bon, posed into the same T-pose),
and the frame every converted animation (motion3.py) is measured against.

Bones
* All the donor's bones, as convert/skeleton.py keeps them: names, order, parents, rest rotations, OPT list,
  parameters (bones 0..137 are the same in every TTT2 skeleton and the game drives helpers by index). The donor's
  file is read from the player's TTT2 at import time; nothing of it is stored here.
* Joint positions (skeleton.build's rules, on a donor first shrunk by r = scale / donor scale about its origin, so
  the bones that keep the donor's offsets, helpers, fingers, face and the OPT bones, keep them at the fighter's size):
      HARA_ROT1, MUNE1, KOSHI    the root joint (Tekken 3's root, torso and pelvis share it)
      MUNE2, KUBI                on the line root -> head joint at the donor's fractions (Tekken 3 has one spine
                                 bone and no neck)
      ATAMA                      the head joint exactly (the head turns about Tekken 3's own pivot)
      SAKOTSU, KATA, UDE, TE     the clavicle, upper arm, forearm and hand joints
      MOMO, HIZA, ASHI           the thigh, shin and foot joints
      TSUMASAKI                  under the foot's front: (ankle x, the foot's lowest y, the foot's front z)
      KUBI/ATAMA assists, face   the donor's offsets to KUBI / ATAMA, shrunk (skeleton.KEEP_OFFSET_TO)
      tail (the donor's 4 OPT tail bones, TAIL_OPT)
                                 the first at Tekken 3's first tail joint, the second at the second, the last two at
                                 1/3 and 2/3 of the way from it to the tip of the tail mesh along its axis; their
                                 rest rotations turned so that each one's local +X points at the next (the tip for
                                 the last) with local +Z the fighter's left (+X) made square to it: the springs
                                 rest along the tail, straight back.
* Scale (skeleton.py's rule): the root's height above the soles in the T-pose / BASE_HEIGHT. Body bone scales follow.
  TTT2 scales channels 0/1 (root motion) by it; Tekken 3 scales its root motion by the model's scale percent.

T-pose (the bind every mesh of the fighter is bound in, TTT2 space): per Tekken 3 matrix slot, a world rotation
built from the donor's bind frames (TPOSE): the torso, pelvis and head upright, each = the donor bone's bind frame
with its y and z turned over (FLIP: the Tekken 3 slot's axes against TTT2's; checked on the stance: x up / back /
right for the torso and so on); the clavicles = the donor's; the upper and lower arms and legs straight along the
donor's limbs, turned so that the elbows bend forward and the knees back (Tekken 3's two-bone IK bends them towards
the upper bone's +y for the arms and -y for the legs: FLIP of the donor's frames puts that so); the hands in their
forearm's frame (a straight wrist); the feet flat, toes forward (FOOT: x forward, y up); the tail slots at their
rest angles on the pelvis (model3.Model.rest_rotations). Every slot's joint position follows from the model's own
offsets (Model.fk). Bone b (driven by slot j) and slot j share their joint position in the bind, which is what
makes the converted motion exact (motion3.py: G_b(t) = S_j(t) S_j_bind^T B_b, B_b = the bone's bind frame).

Skin (skin_bones / weights): a Tekken 3 corner is rigid on one slot or 0.5 / 0.5 of two (model3); each source's
weight goes to its slot's bone (SLOT_BONE); a tail slot's weight is spread over the tail bones by where the corner
lies along the tail (tail_weights: linear between neighbouring bones, centred on their joints), so the springs bend
the tail smoothly.

Springs (springs()): the donor's .mop as it is, its tail entries re-tuned for a tail held out behind him
(TAIL_SPRINGS: less gravity, more pull back to rest than the donor's hanging tail; no pull off the rest, TAIL_PULL;
their range about Z widened to hold the rest) with their lengths scaled to the fighter's tail, and its colliders
scaled to his size.

TTT2 space: millimetres, Y up, the fighter facing +Z with his left at +X; Tekken 3's game space: y down, facing -z,
left +x (model3.AXES turns one into the other: points p -> AXES p, rotations R -> AXES R AXES).
Written for this project (no third-party code).
"""
import collections
import struct

import numpy as np

from ..convert import skeleton
from ..ttt2 import bone, mop
from . import model3

AXES = model3.AXES
FLIP = np.diag([1.0, -1.0, -1.0])     # a Tekken 3 slot's axes in its TTT2 bone's bind frame: y and z turned over
UP, FWD, LEFT = np.array([0, 1.0, 0]), np.array([0, 0, 1.0]), np.array([1.0, 0, 0])
FOOT = np.stack([FWD, UP, np.cross(FWD, UP)], 1)          # a flat foot: x forward, y up
BASE_HEIGHT = 1150.0                  # skeleton.py: TTT2 puts HARA_ROT1 at 1150 x the skeleton's scale

ROOT_SLOT, TORSO, HEAD, PELVIS = 0, 1, 2, 11
FEET = (14, 17)
# Tekken 3 matrix slot -> the TTT2 bone it drives and whose joint it shares (model3: 1 torso, 2 head, 3-6 right
# clavicle / upper arm / forearm / hand, 7-10 the left ones, 11 pelvis, 12-14 right thigh / shin / foot, 15-17 left)
SLOT_BONE = {ROOT_SLOT: 'HARA_ROT1', TORSO: 'MUNE2_jnt', HEAD: 'ATAMA_jnt', PELVIS: 'KOSHI_jnt'}
for _s, _first in (('R', 3), ('L', 7)):
    for _k, _b in enumerate(('SAKOTSU', 'KATA', 'UDE', 'TE')):
        SLOT_BONE[_first + _k] = '%s_%s_jnt' % (_b, _s)
for _s, _first in (('R', 12), ('L', 15)):
    for _k, _b in enumerate(('MOMO', 'HIZA', 'ASHI')):
        SLOT_BONE[_first + _k] = '%s_%s_jnt' % (_b, _s)
# slot -> (the donor bone whose bind frame the slot's T-pose frame is made from, the slot's axes in it)
TPOSE = {TORSO: ('MUNE2_jnt', FLIP), PELVIS: ('KOSHI_jnt', FLIP), HEAD: ('ATAMA_jnt', FLIP),
         3: ('SAKOTSU_R_jnt', np.eye(3)), 7: ('SAKOTSU_L_jnt', np.eye(3))}
for _s, _first in (('R', 4), ('L', 8)):
    TPOSE.update({_first: ('KATA_%s_jnt' % _s, FLIP), _first + 1: ('UDE_%s_jnt' % _s, FLIP),
                  _first + 2: ('UDE_%s_jnt' % _s, FLIP)})               # the hand straight on its forearm
for _s, _first in (('R', 12), ('L', 15)):
    TPOSE.update({_first: ('MOMO_%s_jnt' % _s, FLIP), _first + 1: ('HIZA_%s_jnt' % _s, FLIP)})
# skeleton.build's source joints (Tekken 7 names) -> where they go: a slot's joint, or a point named here
SOURCE_JOINTS = {'BASE': ROOT_SLOT, 'Spine1': ROOT_SLOT, 'Hip': ROOT_SLOT, 'Spine2': 'chest', 'Neck': 'neck',
                 'Head': 'head'}
for _s, _first in (('R', 3), ('L', 7)):
    SOURCE_JOINTS.update({'%s_Shoulder' % _s: _first, '%s_Arm' % _s: _first + 1, '%s_ForeArm' % _s: _first + 2,
                          '%s_Hand' % _s: _first + 3})
for _s, _first in (('R', 12), ('L', 15)):
    SOURCE_JOINTS.update({'%s_UpLeg' % _s: _first, '%s_Leg' % _s: _first + 1, '%s_Foot' % _s: _first + 2,
                          '%s_Toe' % _s: 'toe_' + _s})
TAIL_OPT = (650, 651, 652, 653)       # the donor's tail spring bones (OPT numbers), from the hips out
# per tail bone from the hips out: (gravity, return to rest) of its spring entry (.mop +8, +12; 100 = rigid) for a
# tail held out straight back [a guess until a game run: the donor's hang down at 35..60 / 40..70]
TAIL_SPRINGS = ((15.0, 70.0), (25.0, 80.0), (25.0, 80.0), (20.0, 70.0))
# a tail entry's pull (.mop +4; + bends the bone about its local Z towards -Y, i.e. down for a tail along +X with +Z
# the fighter's left): the donor's 40/30/-5/-10 shape his hanging tail; 0 = the springs come to rest at the bind,
# which is Tekken 3's rest angles (game run: the donor's values lifted Gon's tail tip segment 18 deg)
TAIL_PULL = 0.0
TAIL_Z_LIMITS = (28, 32)              # a spring entry's limits about local Z (max, min; rad; the rest must lie inside)
SPRING = 0x60                         # a .mop entry's size
CAPSULE = 0x50                        # a .mop collider's size; after the entries: u32 count + 12 bytes, then these


def _strip(name):
    return name[4:] if name.startswith('cha:') else name


def names(bon):
    """{bone name without 'cha:': index}."""
    return {_strip(n): i for i, n in enumerate(bon['names'])}


def opt_bone(bon, opt):
    """The index of OPT bone `opt` ('OPT<opt>_...')."""
    prefix = 'OPT%d_' % opt
    for i, n in enumerate(bon['names']):
        if _strip(n).startswith(prefix):
            return i
    raise ValueError('the skeleton has no OPT bone %d' % opt)


def _parents_first(model):
    """The model's slots, each after its parent."""
    order, done = [], set()
    slots = model.slots()
    while len(order) < len(slots):
        before = len(order)
        for s in slots:
            p = model.joints[s].parent
            if s not in done and (p is None or p in done):
                order.append(s)
                done.add(s)
        if len(order) == before:
            raise ValueError('the model\'s slots make a loop')
    return order


class TPose:
    """A Tekken 3 model in the T-pose. frames {slot: TTT2-space world rotation S_j}; local {slot: game-space local
    rotation} and base (R, T) (Model.fk's arguments); world (Model.fk's result, game space); joints {slot: TTT2
    position}; height (the root above the soles); toes {'R'/'L': TTT2 position}; tail [TTT2 positions: the tail
    bones' joints, then the tip]; polys (Model.build of the pose, with skin information)."""


def tpose(model, donor):
    """The T-pose of a Tekken 3 model (model3.Model) against the donor's skeleton (bone.read), standing on y = 0 with
    its root over the origin."""
    W = bone.world_matrices(donor)
    idx = names(donor)
    S = {ROOT_SLOT: np.eye(3)}
    for slot, (b, q) in TPOSE.items():
        S[slot] = W[idx[b]][:3, :3] @ q
    for slot in FEET:
        S[slot] = FOOT.copy()
    rest = model.rest_rotations()
    order = _parents_first(model)
    for slot in order:
        if slot not in S:
            p = model.joints[slot].parent
            parent = S[p] if p is not None else np.eye(3)
            S[slot] = parent @ AXES @ rest.get(slot, np.eye(3)) @ AXES
    R = {s: AXES @ S[s] @ AXES for s in S}
    local = {}
    for slot in order:
        p = model.joints[slot].parent
        local[slot] = R[slot] if p is None else R[p].T @ R[slot]
    world = model.fk(local)
    polys = model.build(world, skin_info=True)
    root = world[ROOT_SLOT][1]
    feet = [AXES @ p for t in polys for p, src in zip(t.pos, t.src) if any(s in FEET for s, _, _ in src)]
    if not feet:
        raise ValueError('the model has no feet')
    sole = min(float(p[1]) for p in feet)
    height = float((AXES @ root)[1]) - sole
    # stand it on y = 0 over the origin: game space y down, so the root goes to (0, -height, 0)
    shift = np.array([0.0, -height, 0.0]) - root
    base = (np.eye(3), shift)
    world = model.fk(local, root=base)
    polys = model.build(world, skin_info=True)
    tp = TPose()
    tp.frames, tp.local, tp.base, tp.world, tp.polys, tp.height = S, local, base, world, polys, height
    tp.joints = {s: AXES @ world[s][1] for s in world}
    tp.toes = {}
    for side, slot in (('R', FEET[0]), ('L', FEET[1])):
        pts = np.array([AXES @ p for t in polys for p, src in zip(t.pos, t.src) if all(s == slot for s, _, _ in src)])
        if not len(pts):
            pts = np.array([tp.joints[slot]])
        tp.toes[side] = np.array([tp.joints[slot][0], pts[:, 1].min(), pts[:, 2].max()])
    tp.tail = _tail_nodes(model, tp, polys)
    return tp


def _tail_nodes(model, tp, polys):
    """The tail bones' joints and the tail's tip (TTT2 space): the procedural slots' joints, the last slot's span to
    its mesh's farthest point along its axis cut in thirds."""
    slots = [s for s in _parents_first(model) if model.joints[s].draw >= model.constants.procedural]
    if len(slots) != 2:
        raise ValueError('a 2-joint tail expected, the model has %d procedural slots' % len(slots))
    first, last = slots
    axis = tp.frames[last][:, 0]
    base = tp.joints[last]
    pts = np.array([AXES @ p for t in polys for p, src in zip(t.pos, t.src) if any(s == last for s, _, _ in src)])
    reach = float(((pts - base) @ axis).max()) if len(pts) else 0.0
    tip = base + axis * max(reach, 1.0)
    return [tp.joints[first], base, base + (tip - base) / 3, base + 2 * (tip - base) / 3, tip]


def source_joints(tp, donor, r):
    """skeleton.build's source skeleton: {'names', 'parents', 'world' (n, 4, 4)} of the points SOURCE_JOINTS names,
    in TTT2 space; r = the donor's shrink (the assists' offsets are the donor's x r)."""
    W = bone.world_matrices(donor)
    idx = names(donor)
    P = W[:, :3, 3]
    root, head = tp.joints[ROOT_SLOT], tp.joints[HEAD]
    d_root, d_head = P[idx['MUNE1_jnt']], P[idx['ATAMA_jnt']]
    span = d_head - d_root
    frac = {b: float((P[idx[b]] - d_root) @ span / (span @ span)) for b in ('MUNE2_jnt', 'KUBI_jnt')}
    kubi = root + frac['KUBI_jnt'] * (head - root)
    points = {'chest': root + frac['MUNE2_jnt'] * (head - root),
              'neck': kubi + r * (P[idx['KUBI_jnt_assist']] - P[idx['KUBI_jnt']]),
              'head': head + r * (P[idx['ATAMA_jnt_assist']] - P[idx['ATAMA_jnt']]),
              'toe_R': tp.toes['R'], 'toe_L': tp.toes['L']}
    out_names, world = [], []
    for name, where in SOURCE_JOINTS.items():
        m = np.eye(4)
        m[:3, 3] = tp.joints[where] if isinstance(where, int) else points[where]
        out_names.append(name)
        world.append(m)
    return {'names': out_names, 'parents': [-1] * len(out_names), 'world': np.array(world)}


def _frame_along(x, side=LEFT):
    """A rotation whose x is `x` and whose z is `side` made square to it."""
    x = x / np.linalg.norm(x)
    z = side - x * (side @ x)
    if np.linalg.norm(z) < 1e-6:
        z = UP - x * (UP @ x)
    z /= np.linalg.norm(z)
    return np.stack([x, np.cross(z, x), z], 1)


def build(model, donor):
    """The pack skeleton (a bone dict for bone.write) of a Tekken 3 model (model3.Model: its joints and, for the
    height, toes and tail tip, its mesh) on the donor's (bone.read) -> (skeleton, TPose)."""
    tp = tpose(model, donor)
    scale = tp.height / BASE_HEIGHT
    r = scale / float(donor['scale'])
    shrunk = dict(donor)
    shrunk['t'] = np.asarray(donor['t'], np.float64) * r
    out = skeleton.build(source_joints(tp, donor, r), shrunk)
    # the tail: its bones on Tekken 3's tail, turned to rest along it
    W = bone.world_matrices(out)
    newP = W[:, :3, 3].copy()
    newR = W[:, :3, :3].copy()
    tail = [opt_bone(out, o) for o in TAIL_OPT]
    for k, i in enumerate(tail):
        newP[i] = tp.tail[k]
        newR[i] = _frame_along(tp.tail[k + 1] - tp.tail[k])
    out['t'] = np.asarray(out['t'], np.float64).copy()
    out['r'] = np.asarray(out['r'], np.float64).copy()
    changed = set(tail)
    for i in range(len(out['parent'])):
        p = out['parent'][i]
        if i in changed:
            out['r'][i] = bone.euler_xyz_from_matrix(newR[p].T @ newR[i])
        if i in changed or p in changed:
            out['t'][i] = newR[p].T @ (newP[i] - newP[p])
    out['t'] = out['t'].astype(np.float32)
    out['r'] = out['r'].astype(np.float32)
    return out, tp


# ------------------------------------------------------------------------------------------------ skin
def tail_weights(position, nodes):
    """{tail bone k: weight} of a point along the tail (TTT2 space): its place along the polyline of the tail's
    nodes (bone joints + tip), linear between neighbouring bones, each bone's share 1 at its segment's middle."""
    nodes = np.asarray(nodes, np.float64)
    nb = len(nodes) - 1
    best = None
    for k in range(nb):
        a, b = nodes[k], nodes[k + 1]
        ab = b - a
        t = float(np.clip((position - a) @ ab / max(ab @ ab, 1e-12), 0.0, 1.0))
        d = float(np.linalg.norm(position - (a + t * ab)))
        if best is None or d < best[0] - 1e-9:
            best = (d, k, t)
    _, k, t = best
    s = k + t - 0.5                              # bone k owns [k, k + 1]; its middle at k + 0.5
    if s <= 0:
        return {0: 1.0}
    if s >= nb - 1:
        return {nb - 1: 1.0}
    lo = int(np.floor(s))
    f = s - lo
    out = {lo: 1.0 - f}
    if f > 0:
        out[lo + 1] = f
    return out


def skin_bones(bon):
    """{slot: bone index} of SLOT_BONE in this skeleton, and the tail bones' indices (TAIL_OPT order)."""
    idx = names(bon)
    return {s: idx[b] for s, b in SLOT_BONE.items()}, [opt_bone(bon, o) for o in TAIL_OPT]


def weights(sources, position, slot_bones, tail_bones, tail_nodes, tail_slots):
    """A corner's skin weights {bone index: weight}: sources [(slot, local, weight)] (model3), its bind position
    (TTT2 space); a tail slot's share spread along the tail (tail_weights)."""
    out = collections.defaultdict(float)
    for slot, _, w in sources:
        if slot in tail_slots:
            for k, tw in tail_weights(position, tail_nodes).items():
                out[tail_bones[k]] += w * tw
        else:
            out[slot_bones.get(slot, slot_bones[ROOT_SLOT])] += w
    total = sum(out.values())
    return {b: w / total for b, w in out.items() if w > 0}


def tail_slots(model):
    return tuple(s for s in model.slots() if model.joints[s].draw >= model.constants.procedural)


# ------------------------------------------------------------------------------------------------ springs
def springs(donor_mop, donor, bon):
    """The fighter's .mop (bytes): the donor's (donor_mop bytes, donor = its skeleton), its tail entries re-tuned
    (TAIL_SPRINGS) with their lengths scaled by the tails' lengths, its colliders' offsets and sizes by the
    skeletons' scales."""
    m = mop.read(donor_mop)

    def tail_length(b):
        W = bone.world_matrices(b)
        pts = [W[opt_bone(b, o)][:3, 3] for o in TAIL_OPT]
        return sum(float(np.linalg.norm(q - p)) for p, q in zip(pts, pts[1:]))
    ratio = tail_length(bon) / tail_length(donor)
    records = []
    for rec in m['records']:
        rec = bytearray(rec)
        opt, = struct.unpack_from('>I', rec, 0)
        if opt in TAIL_OPT:
            gravity, back = TAIL_SPRINGS[TAIL_OPT.index(opt)]
            length, = struct.unpack_from('>f', rec, 16)
            struct.pack_into('>4f', rec, 4, TAIL_PULL, gravity, back, length * ratio)
            # the donor's limits are about his own (hanging) bind; a minimum above 0 would hold this tail off its
            # rest (the donor's first bone: at least 0.2 rad up): the range is widened to hold the rest
            hi, lo = (struct.unpack_from('>f', rec, o)[0] for o in TAIL_Z_LIMITS)
            struct.pack_into('>f', rec, TAIL_Z_LIMITS[0], max(hi, abs(lo)))
            struct.pack_into('>f', rec, TAIL_Z_LIMITS[1], min(lo, -abs(lo)))
        records.append(bytes(rec))
    m['records'] = records
    tail = bytearray(m['tail'])
    if len(tail) >= 16:
        count, = struct.unpack_from('>I', tail, 0)
        size = float(bon['scale']) / float(donor['scale'])
        for k in range(count):
            at = 16 + CAPSULE * k
            if at + CAPSULE > len(tail):
                break
            for o in (32, 36, 40, 48, 52, 56):           # offset xyz, half axes xyz
                v, = struct.unpack_from('>f', tail, at + o)
                struct.pack_into('>f', tail, at + o, v * size)
        m['tail'] = bytes(tail)
    return mop.write(m)
