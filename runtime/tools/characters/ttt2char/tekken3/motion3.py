"""Tekken 3 animations (anim3.py, named by AnimRef: 'o025' the fighter's own record 25, 'c148' the common file's
148th) -> TTT2 body clips (ttt2/animation.py) on the pack skeleton (skeleton3.py).

Per frame, anim3 gives every matrix slot's local rotation (the Euler slots and the two-bone IK on the generic
skeleton) and the root's translation in the generic skeleton's units; the model's own joint offsets place the slots
(model3.Model.fk). Rotations do not depend on the fighter (the IK is generic), so the same conversion serves the
fighter's own clips and the clips his throws make the opponent play (victim clips).

1. Axes: game space (y down, facing -z) -> TTT2's: points p -> AXES p, rotations R -> AXES R AXES (model3.AXES).
   Tekken 3's slot matrices are not quite orthonormal (fixed point): each world rotation is replaced by the nearest
   rotation first (nearest_rotation), so the mesh is not sheared as the game's own drawing slightly shears it.
2. Bind corrections: TTT2 bone b driven by slot j (skeleton3.SLOT_BONE) gets the world rotation
   G_b(t) = S_j(t) S_j_bind^T B_b, S_j the slot's world rotation in TTT2 space, S_j_bind its T-pose (skeleton3:
   the pose every mesh of the fighter is bound in) and B_b the bone's bind frame. Bone and slot share their joint
   in the bind, so the skinned mesh moves as Tekken 3 moves it (exact for rigid corners; a 0.5 / 0.5 corner is a
   linear blend of the two bones, as TTT2 skins). This is convert/retarget.py's calibration with the T-pose as the
   reference (Calibration: its offsets O_b = (AXES R_j_bind)^T B_b), so retarget.body_channels makes the channels:
   MUNE1 solved from MUNE2's driver (the torso), HARA_ROT1 upright, KUBI, TSUMASAKI and the rest at their bind,
   channel 6 = 0 (TTT2's spine post-process off). The tail has no channels (its springs move it).
3. Root: channel 1 = the root joint (HARA_ROT1's place) relative to the displaced origin: its height each frame and
   its frame-0 x, z; channel 0 = its x, z travel since frame 0 (y = 0); both in TTT2 units before the skeleton's
   scale: Tekken 3 scales the root by the model's scale percent, so k = scale percent / 100 / the .bon's scale
   (root_scale). Channel 2 (the turn) is 0: the body carries his facing as Tekken 3's does (a turn-around move keeps
   its yaw in the hips and chest); yaw_to_turn moves the pelvis' heading into channel 2 instead (retarget: the
   bones turned back first, the root's offset too).
4. 60 frames a second, frame for frame; encoded as 0x64 (retarget.encode: the finest rotation shift that holds the
   values) or 0xC8 raw.
5. Moves that travel in the program, not in the clip: on a move's "airborne" frames (frame counter from move +0x19
   - 1 to move +0x1A, the counter 1 on the move's first frame) Tekken 3 moves the fighter along his facing by the
   s16 at move +0x16 / 256 game millimetres a frame, in the sense of the root's local z (+ backward), NOT scaled
   by the model's scale percent (his back dash: no travel in the clip, +35 a frame). TTT2 moves a fighter by
   channel 0 only, so a converted move gets that travel added to its clip's channel 0 (velocity_of, Velocity):
   in the plain clip when every converted move playing the animation has the same one (velocities), else in a
   clip of its own named by velocity_key (key@v:first-last).
6. Victim clips (the opponent plays them when his throws connect; convert's victims): Tekken 3 scales a thrown
   fighter's root by the thrower's scale percent; TTT2 plays it at the victim's own size: victim_heights keeps the
   standing height (frame 0) and below at the victim's size and gives the lift above it the thrower's share.
7. Moves that turn the fighter as they end: Tekken 3 turns a fighter's facing by the angle at move +0x12 (the high
   half of the transition word; 16-bit, + = the other way round in TTT2's axes) when the move ends, and the next
   move's clip goes on from the last pose in that turned frame (a jump landing head first, then lying feet first in
   the next clip's own frame; a throw ending turned a quarter round, then the stance) [P: the clips' last and next
   frames differ by that turn about the vertical in every such move checked]. TTT2 has no such turn: 15 frames
   before a clip's end it blends every bone but HARA_ROT1 and the turn to the next clip's frame 0 (convert/retarget.py
   PREBLEND), which turned his body round on the floor in two frames. A move with an end turn so gets a clip of its
   own (handoff_key: key>next:end) whose tail retarget.handoff re-splits with keep_body: the drawn body as it is, the
   facing turned before the pre-blend (channel 2) to where the next clip's frame 0 lies in it, the children the next
   clip's, so the pre-blend moves nothing and the facing ends where Tekken 3's does.
8. Rows that turn the facing half round: a cancel row with flag bit 7 turns the fighter's facing half round as it is
   taken (the back-turned attacks that turn round, a roll's second half, a get-up's turn-around half; also the END
   record of such a move), and the next move's clip plays in the turned frame from its first frame. TTT2's cancel
   extradata bit 0x8000 does the same (moveset3.TURN_ROW: the converted row carries it), so a row taken in a move's
   frame needs nothing more. An END row is different: TTT2's pre-blend blends the body to the next clip's frame 0 in
   the facing BEFORE the row's turn, half a turn away from where that frame is drawn after it (the body twisted round
   over the last 15 frames, then a snap). A move whose END record turns so gets a clip of its own (handoff_key with
   the half mark) whose tail carries the half turn in HARA_ROT1 (held through the pre-blend): the drawn body as it is,
   the facing unchanged (the row turns it), the children those of the next clip's frame 0 as it will be drawn, so the
   pre-blend moves nothing and the row's turn lands on the next clip's first pose. Leaving the move early by another
   row shows the same body (the split changes no drawn pose).

Written for this project (no third-party code).
"""
import collections
import re
import struct

import numpy as np

from ..convert import retarget
from ..ttt2 import animation
from . import anim3, model3, skeleton3

AXES = model3.AXES
# TTT2 bone -> the slot that drives it (HARA_ROT1 keeps its bind: no driver)
DRIVERS = {b: s for s, b in skeleton3.SLOT_BONE.items() if s != skeleton3.ROOT_SLOT}


def joint(slot):
    """The source joint name of a slot (Calibration.drivers' values, body_channels' world keys)."""
    return 'slot%d' % slot


class Calibration:
    """convert/retarget.py's Calibration for a Tekken 3 model on its pack skeleton: dst (retarget.ttt2_skeleton of
    the .bon), C (AXES), drivers {TTT2 bone: source joint}, offsets {TTT2 bone: O_b = (AXES R_j_bind)^T B_b} with
    R_j_bind the slot's T-pose rotation in game space, parents and bind of the animated bones."""

    def __init__(self, tp, bon):
        self.dst = retarget.ttt2_skeleton(bon)
        self.C = AXES
        self.drivers = {b: joint(s) for b, s in DRIVERS.items() if b in self.dst.index}
        DR, _ = self.dst.bind_world()
        self.offsets = {}
        for b, s in DRIVERS.items():
            if b in self.dst.index:
                R_bind = AXES @ tp.frames[s] @ AXES
                self.offsets[b] = (AXES @ R_bind).T @ DR[self.dst.index[b]]
        self.parents = self.dst.parents[:retarget.ANIMATED]
        self.bind = self.dst.R[:retarget.ANIMATED]


def nearest_rotation(m):
    """The rotation nearest a 3x3 matrix (..., 3, 3) (polar decomposition). Tekken 3's matrices are not quite
    orthonormal (4.12 fixed point, the IK's integer steps: up to ~1% off, a few degrees by the angle between them);
    TTT2's channels hold rotations only."""
    u, _, vt = np.linalg.svd(np.asarray(m, np.float64))
    d = np.sign(np.linalg.det(u @ vt))
    u[..., :, 2] *= d[..., None]
    return u @ vt


def heading(R):
    """The yaw (radians about +Y) of a TTT2-space pelvis rotation (Tekken 3's pelvis: local y forward)."""
    f = R[..., :, 1]
    return np.arctan2(f[..., 0], f[..., 2])


# ------------------------------------------------------------------------------------------------ moves' own travel
VELOCITY_AT = 0x16                    # move record: s16, 1/256 game millimetres a frame (+ = backward)
VELOCITY_ONE = 256.0
Velocity = collections.namedtuple('Velocity', 'value first last')   # value: the s16; first / last: move +0x19, +0x1A
_KEY = re.compile(r'^(.+)@(-?\d+):(\d+)-(\d+)$')


def velocity_of(move):
    """The travel Tekken 3 gives a move (moves3.Move) on its airborne frames (Velocity), or None."""
    value, = struct.unpack_from('<h', move.raw, VELOCITY_AT)
    if not value or not move.airborne_start:
        return None
    return Velocity(value, move.airborne_start, move.airborne_end)


def velocity_key(key, velocity):
    """The clip key of an animation key played with a move's travel ('o030@8960:2-26'); the key when None."""
    if velocity is None:
        return key
    return '%s@%d:%d-%d' % (key, velocity.value, velocity.first, velocity.last)


# ------------------------------------------------------------------------------------------------ turns at a move's end
END_TURN_AT = 0x12                    # move record: s16, the facing's turn as the move ends (65536 = a whole turn)
HANDOFF = '>'                         # a clip key's hand-off part: '>' the next clip's key, ':' the move's last frame
HALF = '!'                            # a clip key's hand-off mark: the END row turns the facing half round


def end_turn_value(move):
    """The s16 at move +0x12 of a move (moves3.Move): its end turn, 65536 = a whole turn (end_turn)."""
    value, = struct.unpack_from('<h', move.raw, END_TURN_AT)
    return value


def turn_radians(value):
    """The turn (radians about TTT2's +Y) of an end turn value (the game's y points down: its + is TTT2's -)."""
    return -value * 2.0 * np.pi / 65536.0


def end_turn(move):
    """The turn (radians about TTT2's +Y) Tekken 3 gives a move's (moves3.Move) facing as it ends, 0 for none."""
    return turn_radians(end_turn_value(move))


def handoff_key(key, next_key, end=None, turn=None, half=False):
    """The clip key of a clip key (velocity_key's) whose tail hands off to the next clip's frame 0 in a turned facing
    ('o080>c034', 'o080>c034:60': the move ends on frame 60 of its clip, before the clip's end; '^32767': the facing
    turned by that end turn value (end_turn_value), else as the next's frame 0 fits; '!': the END row turns the
    facing half round as well, the next clip drawn in that facing)."""
    return '%s%s%s%s%s%s' % (key, HANDOFF, next_key, '' if end is None else ':%d' % end,
                             '' if turn is None else '^%d' % turn, HALF if half else '')


def handoff_values(values, nxt, end=None, kind=animation.COMPRESSED, turn=None, half=False):
    """Body channel values (F, 23, 3) whose tail is re-split for the hand-off to the next clip's frame 0 (nxt:
    (23, 3)) with the drawn body kept (retarget.handoff keep_body): the turn (channel 2) goes to the facing in which
    the next clip's frame 0 lies as the body does, by the time the game's pre-blend begins (PREBLEND frames before the
    clip's end, or before `end`, the frame the move leaves the clip on, when that is earlier). turn: the facing's
    change (radians, end_turn's) to end on instead of the fit (Tekken 3's own: a clip ending in a stance whose hips
    are turned off his facing, as his is, fits a turn that much off). half: the END row turns the facing half round
    as it is taken (item 8): HARA_ROT1 ends on the next's turned half round, so the children are the next's as it is
    drawn after the row."""
    v = np.asarray(values, np.float64)
    F = len(v)
    last = F if end is None or not 0 < end < F else end
    preblend = retarget.PREBLEND + (F - last)
    if turn is None and not half:
        return retarget.handoff(v, kind, nxt, kind, preblend=preblend, keep_body=True)
    return _handoff_turned(v, kind, np.asarray(nxt, np.float64), float(turn or 0.0), preblend, half=half)


def _handoff_turned(v, kind, nxt, turn, preblend, window=retarget.HANDOFF_WINDOW, half=False):
    """retarget.handoff's keep_body re-split with the facing's change given (`turn`, radians, from the clip's last
    turn) instead of fitted: over `window` frames ending one frame before the pre-blend the turn goes to the clip's
    last plus `turn`, the drawn body (the children's world in the facing) unchanged, HARA_ROT1's world to the next's
    (turned half round about the vertical with `half`: the row turns the facing so) when KOSHI's world is within
    HANDOFF_MATCH of that, else to the one that gives KOSHI the next's."""
    rt = retarget
    F = len(v)
    if F < 2:
        return v.copy()
    last = F - 1
    w1 = max(1, last - preblend - 1)
    w0 = max(1, w1 - window)
    T = rt._rotations(v[:, rt.TURN], kind)
    R = np.swapaxes(T, -1, -2) @ rt._rotations(v[:, rt.HARA_CH], kind)
    Wc = {c: R @ rt._rotations(v[:, c], kind) for c in rt.CHILD_CHANNELS}
    Rn = rt._rotations(nxt[rt.TURN][None], kind)[0].T @ rt._rotations(nxt[rt.HARA_CH][None], kind)[0]
    if half:
        Rn = _about_y(np.pi) @ Rn
    K5n = rt._rotations(nxt[5][None], kind)[0]
    phi = np.unwrap(np.arctan2(T[:, 0, 2], T[:, 0, 0]))
    phi_n = float(phi[last] + turn)
    f = np.arange(F)
    s = np.clip((f - w0) / max(1, w1 - w0), 0.0, 1.0)
    s = s * s * (3 - 2 * s)
    s[f >= w1] = 1.0
    new_phi = (1 - s) * phi + s * phi_n
    T_new = rt._rotations(rt._turn_values(new_phi, kind), kind)
    D = np.swapaxes(T_new, -1, -2) @ T                            # the body (T R, T Wc) in the new facing
    R = D @ R
    Wc = {c: D @ w for c, w in Wc.items()}
    Rk = Wc[5][last] @ K5n.T
    R_end = Rn if rt.angle(Rk, Rn) <= rt.HANDOFF_MATCH else Rk
    R_new = rt.slerp(R, np.broadcast_to(R_end, R.shape), s)
    H_new = T_new @ R_new
    tail = slice(w0, F)
    out = v.copy()
    out[tail, rt.TURN] = rt._turn_values(new_phi[tail], kind)
    if half:                       # the half turn: the turn steps on the move's last frame (the other channels as
        e = max(1, last - (preblend - rt.PREBLEND))         # they are: the body drawn the same), the facing takes it
        out[e:, rt.TURN] = rt._turn_values(new_phi[e:] + np.pi, kind)
    chans = [rt.HARA_CH] + list(rt.CHILD_CHANNELS)
    mats = np.stack([H_new[tail]] + [np.swapaxes(R_new[tail], -1, -2) @ Wc[c][tail] for c in rt.CHILD_CHANNELS], 1)
    if kind == animation.COMPRESSED:
        out[tail, chans] = animation.axis_angles(mats, v[w0 - 1, chans])
        for c in chans:                                           # the last frame in the next's hemisphere
            qa = animation.game_quaternion(out[last, c], kind)
            qb = animation.game_quaternion(nxt[c], kind)
            if qa @ qb < 0:
                out[tail, c, 2] += 2 * np.pi * (1 if out[last, c, 2] < 0 else -1)
    else:
        for k, c in enumerate(chans):
            out[tail, c] = rt._euler(mats[:, k])
    return out


def turn_of(values, frame=-1, kind=animation.COMPRESSED):
    """The turn (radians about +Y) of body channel values at a frame."""
    T = animation.local_rotation(np.asarray(values, np.float64)[frame, 2][None], kind)[0]
    return float(np.arctan2(T[0, 2], T[0, 0]))


def split_key(key):
    """(animation key, Velocity or None) of a clip key (velocity_key's, handoff_key's)."""
    name, velocity, _ = parse_key(key)
    return name, velocity


def parse_key(key):
    """(animation key, Velocity or None, (next animation key, end frame or None, end turn value or None, half) or
    None) of a clip key: 'o031', 'o031@-14771:9-38' (velocity_key), 'o080>c034:78^32767', 'c086>c087^0!',
    'o042@-10240:1-40>c044' (handoff_key)."""
    if not isinstance(key, str):
        return key, None, None
    hand = None
    if HANDOFF in key:
        key, nxt = key.split(HANDOFF, 1)
        half = nxt.endswith(HALF)
        nxt = nxt[:-len(HALF)] if half else nxt
        nxt, _, turn = nxt.partition('^')
        name, _, end = nxt.partition(':')
        hand = (name, int(end) if end else None, int(turn) if turn else None, half)
    m = _KEY.match(key)
    if not m:
        return key, None, hand
    return m.group(1), Velocity(int(m.group(2)), int(m.group(3)), int(m.group(4))), hand


def travel(velocity, frames):
    """(frames,) game millimetres along the root's local z by each frame: frame f (the counter f + 1) has moved by
    the counters from max(first - 1, 1) up to min(last, f)."""
    out = np.zeros(frames)
    if velocity is None:
        return out
    lo = max(velocity.first - 1, 1)
    f = np.arange(frames)
    steps = np.clip(np.minimum(velocity.last, f) - lo + 1, 0, None)
    return steps * (velocity.value / VELOCITY_ONE)


def velocities(fighter, refs):
    """{animation key: Velocity} of the animations every converted move (refs: moves3 Refs, with moves3.Fighter
    `fighter`) plays with the same travel, and {animation key: {Velocity or None, ...}} of those played with
    several (they need clips of their own: velocity_key)."""
    seen = collections.defaultdict(set)
    for ref in refs:
        try:
            key = fighter.anim_ref(ref).key
        except (KeyError, IndexError, ValueError, AttributeError):
            continue
        seen[key].add(velocity_of(fighter.move(ref)))
    same = {k: next(iter(v)) for k, v in seen.items() if len(v) == 1 and None not in v}
    mixed = {k: v for k, v in seen.items() if len(v) > 1 and any(x is not None for x in v)}
    return same, mixed


def anim_keys(fighter, refs):
    """The animation keys of moves (refs: moves3 Refs of moves3.Fighter `fighter`), e.g. his victim moves'."""
    out = set()
    for ref in refs:
        try:
            out.add(fighter.anim_ref(ref).key)
        except (KeyError, IndexError, ValueError, AttributeError):
            continue
    return out


def victim_heights(heights, share):
    """A victim clip's root heights (game space y, down: millimetres at the thrower's scale, `share` = his scale
    percent / 100) as the opponent plays them in TTT2. Tekken 3 places a thrown fighter's root by the THROWER's scale
    percent (EXE: the root-scale picker takes the other player's when the player's +0x74 < 0), so a small thrower
    lifts his victim less. TTT2 plays the clip at the victim's own size (channel 1 times its skeleton's scale): the
    height of frame 0 (the victim standing, grabbed) and anything below it (crouched, lying) keep the victim's own
    size, as his feet and body need (TTT2 has no leg IK); only the lift above frame 0 is the thrower's, `share` of
    it (Gon's 1+3: 6.2 m at a man's size, ~3.4 m so)."""
    y = np.asarray(heights, np.float64)
    lift = np.maximum(y[0] - y, 0.0)                   # above frame 0 (y down)
    return y + lift * (1.0 - share)


# ------------------------------------------------------------------------------------------------ toes under the floor
# Tekken 3 draws a fighter over its floor (the PS1 has no depth buffer), so its clips put a foot well under the
# floor in places (toe down in a kick's recovery, a stomp, a get-up). TTT2 lifts a leg whose toe joint (TSUMASAKI)
# would go under its floor line: it bends the knee and raises the ankle that much in one frame, so his legs jumped
# up and back down. keep_toes_up turns such a foot up about its ankle
# instead, just far enough to bring the toe joint to the floor: the leg stays where Tekken 3 has it and TTT2's lift
# stays as small as it is in his stance.
TOE_FLOOR = 0.0                       # game millimetres: the lowest a converted clip's toe joint goes
FOOT_TURN_MAX = np.radians(80.0)      # the most a foot is turned at its ankle to get its toe there
FEET = (('ASHI_R_jnt', 'TSUMASAKI_R_jnt'), ('ASHI_L_jnt', 'TSUMASAKI_L_jnt'))


def keep_toes_up(sk, values, kind=animation.COMPRESSED, floor=TOE_FLOOR, turn_max=FOOT_TURN_MAX):
    """Body channel values (F, 23, 3) with every foot whose toe joint goes under `floor` (y, TTT2 units after the
    skeleton's scale, as the game places it: retarget.pose) turned about its ankle's hinge (the axis square to the
    foot and the vertical in the bind) by the smallest angle that puts the toe joint on the floor (at most
    `turn_max`; the highest it gets when the floor is out of reach). Only the foot's channel changes, and only on
    those frames (the frames before them keep their values exactly); sk: retarget.ttt2_skeleton of the pack's .bon."""
    v = np.asarray(values, np.float64)
    chan = {b: c for c, b in enumerate(animation.BODY_BONES) if b >= 0}
    feet = [(sk.index[a], sk.index[t]) for a, t in FEET if a in sk.index and t in sk.index]
    feet = [(a, t) for a, t in feet if a in chan and sk.parents[t] == a]
    if not feet or not len(v):
        return v.copy()
    WR, Wp = retarget.pose(sk, v, kind, root_motion=False)
    out = v.copy()
    BR, Bp = sk.bind_world()
    up = np.array([0.0, 1.0, 0.0])
    for a, t in feet:
        low = np.nonzero(Wp[:, t, 1] < floor - 1e-6)[0]
        if not len(low):
            continue
        hinge = np.cross(up, Bp[t] - Bp[a])
        if np.linalg.norm(hinge) < 1e-9:
            continue
        hinge_local = BR[a].T @ (hinge / np.linalg.norm(hinge))
        L = animation.local_rotation(v[:, chan[a]], kind)
        p = sk.parents[a]
        for f in low:
            k = WR[f, a] @ hinge_local
            d = Wp[f, t] - Wp[f, a]
            d = d - k * (k @ d)                      # the part that turns (the toe's offset is square to the hinge)
            kd = np.cross(k, d)
            A, B = d[1], kd[1]
            R = np.hypot(A, B)
            if R < 1e-9:
                continue
            a0 = np.arctan2(B, A)                    # toe height = ankle + along-hinge part + R cos(angle - a0)
            base = Wp[f, a, 1] + (Wp[f, t] - Wp[f, a] - d)[1]
            c = (floor - base) / R
            if c >= 1.0:
                ang = a0
            else:
                cands = a0 + np.array([1.0, -1.0]) * np.arccos(max(c, -1.0))
                cands = (cands + np.pi) % (2 * np.pi) - np.pi
                ang = cands[np.argmin(np.abs(cands))]
            ang = (ang + np.pi) % (2 * np.pi) - np.pi
            ang = float(np.clip(ang, -turn_max, turn_max))
            L[f] = WR[f, p].T @ retarget._about(k, ang) @ WR[f, a]
        f0 = int(low[0])
        if kind == animation.COMPRESSED:
            prev = v[f0 - 1, chan[a]] if f0 > 0 else None
            out[f0:, chan[a]] = animation.axis_angles(L[f0:], prev)
        else:
            out[low, chan[a]] = retarget._euler(L[low])
    return out


def _about_y(a):
    c, s = np.cos(a), np.sin(a)
    out = np.zeros(np.shape(a) + (3, 3))
    out[..., 0, 0], out[..., 0, 2], out[..., 1, 1], out[..., 2, 0], out[..., 2, 2] = c, s, 1, -s, c
    return out


class Converter:
    """Converts a fighter's Tekken 3 animations (anim3.Animations, anim3.Constants) for his model (model3.Model) on
    his pack skeleton (bone dict) in its T-pose (skeleton3.tpose / skeleton3.build's)."""

    def __init__(self, model, animations, constants, bon, tp, kind=animation.COMPRESSED):
        self.model, self.animations, self.constants = model, animations, constants
        self.cal = Calibration(tp, bon)
        self.scale = float(bon['scale'])
        self.kind = kind
        self.root_scale = 1.0 / self.scale            # game millimetres -> TTT2 units before the scale

    def frames(self, ref):
        """Per frame of AnimRef `ref`: the slots' world rotations (game space) {joint: (F, 3, 3)} and the root
        joint's position (F, 3) (game space, millimetres: the root scaled by the model's scale percent)."""
        an = self.animations[ref]
        F = max(an.frames, 1)
        sp = self.model.scale_percent / 100.0
        world = {joint(s): np.zeros((F, 3, 3)) for s in set(DRIVERS.values()) | {skeleton3.PELVIS}}
        root = np.zeros((F, 3))
        for f in range(F):
            pose = an.local(f, self.constants)
            w = self.model.fk(pose.local, root=(np.eye(3), np.asarray(pose.root, np.float64) * sp))
            for s in set(DRIVERS.values()) | {skeleton3.PELVIS}:
                world[joint(s)][f] = nearest_rotation(w[s][0])
            root[f] = w[skeleton3.ROOT_SLOT][1]
        return world, root

    def values(self, ref, yaw_to_turn=False, root_scale=None, velocity=None, victim=False):
        """Body channel values (F, 23, 3) of AnimRef `ref` (retarget.body_channels'); root_scale: game millimetres
        -> TTT2 units (default: this skeleton's: 1 / its scale); velocity: a move's travel (Velocity) added to the
        ground displacement; victim: a clip his throws make the opponent play (victim_heights)."""
        world, root = self.frames(ref)
        F = len(root)
        hip = np.repeat(root[:1], F, 0)
        hip[:, 1] = root[:, 1]                         # height each frame; x, z where frame 0 has them
        if victim:
            hip[:, 1] = victim_heights(root[:, 1], self.model.scale_percent / 100.0)
        disp = root - root[:1]
        disp[:, 1] = 0.0
        disp[:, 2] += travel(velocity, F)              # the root's local z (the clip's frame: no turn in it)
        yaw = None
        if yaw_to_turn:
            yaw = np.unwrap(heading(AXES @ world[joint(skeleton3.PELVIS)] @ AXES))
            back = AXES @ _about_y(-yaw) @ AXES                      # the turn taken off, in game axes
            world = {j: back @ R for j, R in world.items()}
            hip = np.einsum('fij,fj->fi', back, hip)
        k = self.root_scale if root_scale is None else float(root_scale)
        values = retarget.body_channels(self.cal, world, hip, displacement=disp, yaw=yaw, root_scale=k, kind=self.kind)
        if victim:                                     # played on the opponent's skeleton: his own feet
            return values
        return keep_toes_up(self.cal.dst, values, self.kind)

    def clip(self, ref, **kw):
        """The TTT2 body animation (bytes, big-endian) of AnimRef `ref` (values()'s options)."""
        return retarget.encode(self.values(ref, **kw), self.kind)


def refs_of(keys):
    """AnimRefs of keys ('o025', 'c148') or AnimRefs."""
    return [k if isinstance(k, anim3.AnimRef) else anim3.AnimRef.from_key(k) for k in keys]


def convert(converter, refs, velocities=None, victims=(), log=None, progress=None, **kw):
    """{clip key: clip bytes} of any set of animations (AnimRefs, their keys, velocity_key's or handoff_key's keys),
    each converted once; velocities {animation key: Velocity}: the travel baked into an animation's plain clip
    (velocities()); victims: the animation keys his throws make the opponent play (their heights: victim_heights);
    log: told how far each hand-off turns the facing; progress(i, n): told before each of the n (i done)."""
    out, first = {}, {}
    velocities = velocities or {}
    refs = list(refs)
    for i, item in enumerate(refs):
        if progress is not None:
            progress(i, len(refs))
        key, velocity, hand = parse_key(item) if isinstance(item, str) else (item, None, None)
        ref = refs_of([key])[0]
        name = velocity_key(ref.key, velocity)
        if hand is not None:
            name = handoff_key(name, *hand)
        if name in out:
            continue
        values = converter.values(ref, velocity=velocity or velocities.get(ref.key), victim=ref.key in victims, **kw)
        if hand is not None:
            nref = refs_of([hand[0]])[0]
            if nref.key not in first:
                first[nref.key] = converter.values(nref, **kw)[0]
            values = handoff_values(values, first[nref.key], hand[1], converter.kind,
                                    turn=None if hand[2] is None else turn_radians(hand[2]), half=hand[3])
            if log is not None:
                log('%s: the facing turned %.0f degrees before the hand-off'
                    % (name, np.degrees(turn_of(values, kind=converter.kind))))
        out[name] = retarget.encode(values, converter.kind)
    return out
