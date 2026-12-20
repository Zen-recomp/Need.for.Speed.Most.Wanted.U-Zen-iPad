"""A Tekken 3 fighter's face in TTT2: his mouth opens and his eyes close when Tekken 3 shows it, he blinks, shuts his
eyes when hurt and knocked out as TTT2's fighters do, in both of his looks (his Tekken 3 model, the 3DS game's).

How TTT2 moves a face. Every fighter has a face player that drives the 31 face joints (convert/skeleton.FACE, the
children of the head's ATAMA_Joint) with face animations (convert/face.py: each joint's absolute local translation and
rotation): the moveset's face MOTA (its embedded MOTA 4) and the motion pack's (item 2). The first animation of the
moveset's MOTA is the expression library: the game's code plays its segments (expression_table: (first frame, last
frame, held), found in the executable by its structure) as expressions: it blinks (BLINK) at random times, shuts the
eyes at a knock-out (CLOSED, held), plays the HIT expressions when hit (others as an attack starts or in some states),
and a move's face property sets an expression (EXPRESSION_PROP) or plays one of the pack's face animations
(ANIMATION_PROP, 0x4000 | its number), after which the face goes back to the library's neutral expression; the
moveset MOTA's other animations are faces the game plays with the voice (a shout). Property rows fire on the frame
they name, in list order within a frame (a row before the frame a move is entered at never fires) and none after a
list's end row. The added fighter's pack is the donor's, so its face animations are made for the donor's face; his
mesh is weighted to none of the face joints, so they moved nothing. Here every face animation is made again for his
own face (rebuild()), and his head is weighted to the joints (Rig).

How Tekken 3 moves his face (the program's rules, read at import from his moves). His head part has alternate vertex
blocks (model3: SHAPES): 0 neutral, 1..3 the mouth opening wider, 4 the eyes squeezed shut (a grimace), 5 the eyes
shut. A move's property (SHAPE_PROPS: its type less the first is mask << 4 | command) sets a target: command 0 shut
the mouth, 1 open it all the way, 2 and 3 the eye shapes 4 and 5 (at once), 7 back to rest; the value is how many
frames the mouth takes. The mouth goes there by RAMP steps a frame and shows shape (value >> 7) - 1; the eye shapes
show at once. A move whose flags say the eyes are shut (eyes_shut()) shows shape 5 unless a mouth command holds the
other side (mask 0 = both sides: the head and the hand). So his moves' face is a sequence of shapes a frame
(Timelines.shapes); each distinct sequence becomes a pack face animation played by an ANIMATION_PROP row on the move
(Timelines.rows), from one frame before its first shape to the end of its last (the face then returns to neutral);
a move Tekken 3 enters later than its first frame (a follow-up going on with its clip: entries()) plays its sequence
from the frame it is entered at by a row at its start, after its voice's (which would play the shout face). Throw
victims' moves (played by the opponent) get none.

The library (library_poses()): the donor's expressions kept frame for frame, with his face: neutral (eyes open, mouth
shut: Tekken 3 changes his face only by his moves' commands), but BLINK's eyes shut where the donor's eyelids are at
least half closed, CLOSED's shut and the HIT expressions' hurt eyes. The faces the game plays with his voice
(voice_poses()) are his neutral face (his shouts and cries do not change it in Tekken 3), but the knock-out's (the
one whose donor's eyelids stay shut to its end): his eyes shut where the donor's are. The donor's intros' and wins'
talking faces are his neutral face; his win poses play his own (Timelines.pose_rows), also over their voices' faces.

The rig. A face pose is one of Tekken 3's shapes (shape 1..3 = the mouth 1/3..3/3 open) and an eye state for the
expressions: 'shut', 'squeeze', 'hurt', 'win'. Each look turns them into face joint motions (rigid motions in the
head's bind space: Rig.motion) and weights his head's vertices to those joints:
* Tekken 3 look (tekken3_rig()): the shapes are vertex morphs, which TTT2's skinning reproduces with joints that move
  (translate): his head vertices' displacements in the shapes (the mouth wide open, squeezed, shut) of both costumes
  are fitted (fit_joints()) by JOINTS face joints' translations and per-vertex weights (at most INFLUENCES joints, the
  rest on the head): each vertex moves by its weights times its joints' translations, so every shape and every mouth
  opening between them is the morph Tekken 3 shows (residual reported). The joint carrying the lower jaw's drop is
  the pack's Jaw_Joint. Hurt and the win's shut eyes show his shapes 5 and 4 as Tekken 3 shows its own.
* 3DS look (look_rig()): the 3DS model's jaw bone's weights move to the pack's Jaw_Joint, which turns about the jaw
  bone's joint (in the fitted pose) about the head's left-right axis, as far as makes the front of his jaw open as
  wide as Tekken 3's widest mouth (jaw_angle()); near the mouth's corners the weights are blended over the mesh
  (CORNER) so that the skin there stretches over a wide band and is not torn into a thin web. The eyes are the 3DS
  game's eye texture atlas: its eye mesh's UVs lie in one cell of a grid of cells, and the 3DS game moves them by
  whole cells. The cells are classed by their texels (eye_cells(): the closed eyes are all skin with a dark arc,
  calm when the arc sags (blinks, knock-outs, Tekken 3's shut shapes), happy when it bulges (wins); the half-closed
  ones show skin and eye white (squinting: hurt)). Each needed cell is an extra copy of the eye mesh (a layer, one
  joint per eye) with the cell's UVs, lying EPS outside the eye and pushed DEPTH behind it along the eye's mean
  normal, inside the head: hidden in the bind pose (what any screen without the face player shows); a pose shows a
  layer by moving its joints out by DEPTH, in front of the open eye. The atlas is then re-laid (padded_atlas()): only
  the cells in use, each with a border of its own edge texels, as at grazing angles (a steep fold of the eye, the
  sampler's anisotropic reach) a cell's edge reads past it into the next cell's picture.
* Both looks: the face joints' root (HEAD) hangs on the head's bone (reroot()), not on the head's assist bone the
  donor's skeleton gives it, which the game does not move with the head.

Written for this project from the games' data and code (no third-party code).
"""
import collections
import struct

import numpy as np

from ..convert import face as cface, skeleton
from ..ttt2 import animation, bone, motbin, motion
from . import look3ds, moves3, skeleton3

# --- TTT2 --------------------------------------------------------------------------------------------------------
EXPRESSION_PROP = 0x82F6            # a move's face property: expression k (value k << 8)
ANIMATION_PROP = 0x82F7             # a move's face property: play face animation n (0x4000 | n: the pack's item 2)
PACK_ANIMATION = 0x4000
MOVE_START = 0x8001                 # a property row's frame: as the move is entered (whatever frame it is entered at)
AS_ENTERED = 0x8000                 # (its bit)
BLINK, CLOSED = 1, 3                # expressions the game's code plays on its own: a blink (its timer), a knock-out
HIT = (2, 8)                        # ... and on a hit (the other ones it plays on its own, as an attack starts or in
                                    # a state, keep his neutral face: Tekken 3 changes his face only by its commands)
LIBRARY = 0                         # the moveset face MOTA's animation that holds the expressions
TABLE_FIRST = (0, 0, 1)             # the expression table's first row (expression 0: frame 0, held)
TABLE_MIN = 8                       # rows an expression table has at least
LID = 'UwaMabuta_Joint'             # the upper eyelids (L_/R_): the donor's eyes' closing
HALF = 0.5                          # a donor's lid this far closed (of its closed expression's) shuts his eyes
HURT_EDGE = (1, 3)                  # a HIT expression shows the hurt eyes from its 2nd frame to its 4th last
EXTRA = 2 * len(skeleton.FACE)      # a face animation's channels after the joints' (copied from the donor's)
# --- Tekken 3 ----------------------------------------------------------------------------------------------------
SHAPES = 6                          # his head's alternate shapes: 0 neutral, 1..3 mouth, 4 squeezed, 5 shut
MOUTH, SQUEEZE, SHUT = 3, 4, 5      # the widest mouth, the eyes squeezed shut, the eyes shut
SHAPE_PROPS = (0x0E, 0x3E)          # move properties [first, end) that command the shapes: mask << 4 | command
WIDE = 0x200                        # the mouth's value wide open (shape 3); the eye shapes are WIDE + 1, + 2
RAMP_UNIT = 0x200                   # a command's speed: RAMP_UNIT // (frames + 1) a frame
REST = 7                            # command: back to the costume's rest shape (Gon's: 0)
HEAD_SIDE = 1                       # mask bit of the side that is his head (the other: a hand)
EYES_SHUT = 0x04                    # a move's byte +0x26 bit, or its state bit with +0x27 & KEEP_OPEN clear
KEEP_OPEN = 0x40
# --- the rig -----------------------------------------------------------------------------------------------------
JOINTS = 26                         # face joints at most for Tekken 3's morphs
INFLUENCES = 3                      # face joints a vertex follows at most (and the head)
FIT_ROUNDS = 16
MOVES = 0.05                        # mm: a vertex moving less in every shape is not on the face joints
CORNER = 0.3                        # the 3DS jaw's weights blended this share of the head's width round each corner
CORNER_STEPS = 40
EPS = 0.01                          # a layer lies this share of its eye's size outside the eye ...
DEPTH = 0.1                         # ... and is hidden this share of it behind the eye
PAD = 0.5                           # the re-laid eye atlas: each cell's border, this share of its side
DARK = 0.45                         # texel value: a closed eye's arc
WHITE = (0.25, 0.8)                 # saturation at most, value at least: an eye's white
SKINLIKE = 25.0                     # degrees of hue from the skin's: a skin texel (saturation and value >= 0.3)
CLOSED_SKIN = 0.6                   # a cell at least this much skin and no white is a closed eye
WHITE_MIN = 0.03                    # ... a cell with this much white or more is open or half closed
LAYERS = ('shut', 'win', 'hurt')    # the 3DS look's layers: calm closed, happy closed, half closed
EYE_STATES = ('shut', 'squeeze', 'hurt', 'win')
# face joints the game turns itself whatever the face animation says (the eyes look about) [P: bone matrices read in a
# fight]: nothing of his face may ride on them
DRIVEN = ('L_Eye_Joint', 'R_Eye_Joint')
LAYER_JOINTS = {('shut', 'L'): 'L_UwaMabuta_Joint', ('shut', 'R'): 'R_UwaMabuta_Joint',
                ('win', 'L'): 'L_SitaMabuta_Joint', ('win', 'R'): 'R_SitaMabuta_Joint',
                ('hurt', 'L'): 'L_Hoho_Joint', ('hurt', 'R'): 'R_Hoho_Joint'}
JAW = 'Jaw_Joint'
HEAD = 'ATAMA_Joint'


# ------------------------------------------------------------------------------------------------ TTT2's face player
def expression_table(rpx, frames):
    """The game's expressions [(first frame, last frame, held)] (expression k = row k) of a face library of `frames`
    frames: the longest run of rows (3 big-endian i32) in the executable that starts with TABLE_FIRST, each row after
    the one before it, the last ending on the library's last frame; None when there is none."""
    first = struct.pack('>3i', *TABLE_FIRST)
    best = None
    for _, data in rpx.sections:
        at = data.find(first)
        while at >= 0:
            if at % 4 == 0:
                rows, o = [], at
                while o + 12 <= len(data):
                    s, e, h = struct.unpack_from('>3i', data, o)
                    if h not in (0, 1) or not 0 <= s <= e < frames or (rows and s <= rows[-1][1]):
                        break
                    rows.append((s, e, h))
                    o += 12
                if len(rows) >= TABLE_MIN and rows[-1][1] == frames - 1 and (best is None or len(rows) > len(best)):
                    best = rows
            at = data.find(first, at + 1)
    return best


def face_motas(moveset, pack):
    """The face MOTAs of a moveset (bytes) and its motion pack: {'moveset' | 'pack': (start, byte order, entries'
    animation numbers, animations' bytes)} (convert/face.py's reading)."""
    slot, = struct.unpack_from('>I', moveset, 0x1D8 + 4 * cface.MOTBIN_SLOT)
    used = [o for o in struct.unpack_from('>13I', moveset, 0x1D8) if o > slot]
    end = motbin.BASE + (min(used) if used else len(moveset) - motbin.BASE)
    at, size = motion.pack_items(pack)[cface.PACK_ITEM]
    return {'moveset': (motbin.BASE + slot,) + cface._animations(moveset, motbin.BASE + slot, end),
            'pack': (at,) + cface._animations(pack, at, at + size)}


def pack_face_count(pack):
    """How many entries the pack's face MOTA has (a new face animation's number is past them)."""
    at, size = motion.pack_items(pack)[cface.PACK_ITEM]
    return len(cface._animations(pack, at, at + size)[1])


def lid_closure(values, closed):
    """Per frame how far the donor's upper eyelids are closed (0 open .. 1 as at frame `closed`) in a face animation's
    values (frames, channels, 3): the turn of each lid from its frame-0 pose, over its turn at the closed frame."""
    out = []
    for side in 'LR':
        c = 2 * skeleton.FACE.index('%s_%s' % (side, LID)) + 1
        R = animation.local_rotation(values[:, c], animation.COMPRESSED)
        ref = animation.local_rotation(closed[c], animation.COMPRESSED)
        turn = np.degrees(np.arccos(np.clip((np.einsum('ij,fij->f', R[0], R) - 1) / 2, -1, 1)))
        full = np.degrees(np.arccos(np.clip((np.trace(R[0].T @ ref) - 1) / 2, -1, 1)))
        out.append(turn / max(full, 1e-6))
    return np.clip(np.mean(out, 0), 0, None)


# ------------------------------------------------------------------------------------------------ Tekken 3's commands
class Timelines:
    """His moves' face from Tekken 3 (f: moves3.Fighter): shapes(ref) a frame; rows(ref) the ANIMATION_PROP rows
    that play them, each distinct sequence a pack face animation numbered from `first` (anims: [(shapes, win)] in
    number order); wins: refs whose eyes shut happily in the 3DS look (his win poses and what they lead to);
    victims: refs played by the opponent (no rows)."""

    def __init__(self, f, first, wins=(), victims=(), length=None):
        self.f, self.first = f, first
        self.wins, self.victims = set(wins), victims        # (victims: the converter's, filled as it runs)
        self.length = length
        self.anims, self._index = [], {}
        self.stats = collections.Counter()
        self._entries = None

    def eyes_shut(self, ref):
        x = self.f.move(ref)
        b26, b27 = x.raw[0x26], x.raw[0x27]
        return bool(b26 & EYES_SHUT) or bool((x.state & EYES_SHUT) and not b27 & KEEP_OPEN)

    def frames(self, ref):
        """How many frames the move lasts: its list's end, else its animation's length (length(ref)), at least its
        last command's frame + 1."""
        n = self.f.end_row(ref).win_start
        if n <= 0 and self.length is not None:
            n = self.length(ref) or 0
        cmds = [fr for fr, kind, _ in self.f.props(ref) if SHAPE_PROPS[0] <= kind < SHAPE_PROPS[1]]
        return max([n] + [fr + 1 for fr in cmds])

    def shapes(self, ref):
        """His head's shape on each frame of the move (frame 0 = before its first; Tekken 3's rules, neutral at the
        start), and past its end while his mouth is still on its way (the ramp goes on in the next move)."""
        n = self.frames(ref)
        last = n + RAMP_UNIT
        cmds = collections.defaultdict(list)
        for fr, kind, value in self.f.props(ref):
            if SHAPE_PROPS[0] <= kind < SHAPE_PROPS[1]:
                c = kind - SHAPE_PROPS[0]
                cmds[fr].append((c >> 4 or 3, c & 7, value))
        v, target, speed = [0, 0], [0, 0], [0, 0]
        shut = self.eyes_shut(ref)
        out = [0]
        for fr in range(1, last + 1):
            if fr > n and (v == target or speed == [0, 0]):
                break
            for mask, cmd, frames in cmds.get(fr, ()):
                if cmd == REST:
                    cmd = 0
                for side in (0, 1):
                    if not (mask >> side) & 1:
                        continue
                    t = 0 if cmd == 0 else WIDE if cmd == 1 else WIDE - 1 + cmd
                    if v[side] > WIDE or t > WIDE:
                        v[side], speed[side] = t, 0
                    elif frames:
                        speed[side] = RAMP_UNIT // (abs(frames) + 1)
                    target[side] = t
            for side in (0, 1):
                if v[side] < target[side]:
                    v[side] = min(v[side] + speed[side], target[side]) if speed[side] else v[side]
                elif v[side] > target[side]:
                    v[side] = max(v[side] - speed[side], target[side]) if speed[side] else v[side]
            head = v[HEAD_SIDE - 1]
            s = min(head - (WIDE - 3), SHUT) if head > WIDE else max((head >> 7) - 1, 0)
            if s == 0 and shut and v[1] == 0 and fr <= n:
                s = SHUT
            out.append(s)
        return out

    def entries(self, ref):
        """The frame the move is most often entered at (ties: the earliest): a cancel or end record into a move that
        plays the same clip, or that keeps the timeline (moves3.Fighter.keeps_timeline), enters it at the record's
        start frame (its window's first without one: moveset3 writes them so), any other at frame 1."""
        if self._entries is None:
            self._entries = collections.defaultdict(collections.Counter)
            todo = list(self.f.refs())
            seen = set(todo)
            while todo:
                src = todo.pop()
                try:
                    rows = self.f.rows(src)
                except (IndexError, KeyError, ValueError):
                    continue
                for row in rows:
                    r = row.record
                    t = self.f.target(r.move)
                    if t is None:
                        continue
                    keep = self.f.keeps_timeline(r) or self._same_clip(src, t)
                    at = r.win_start if r.start == moves3.NO_START else r.start
                    self._entries[t][at if keep and at > 1 else 1] += 1
                    if t not in seen:
                        seen.add(t)
                        todo.append(t)
        c = self._entries.get(ref)
        return min(c, key=lambda e: (-c[e], e)) if c else 1

    def _same_clip(self, a, b):
        try:
            return self.f.anim_ref(a).key == self.f.anim_ref(b).key
        except (KeyError, IndexError, ValueError, AttributeError, TypeError):
            return self.f.move(a).anim == self.f.move(b).anim and a.common == b.common

    def rows(self, ref):
        """[(frame, ANIMATION_PROP, value)] of the move: none for a victim's or a move that keeps the neutral face;
        a move entered later than its first frame with a face to show from there plays it by a row at MOVE_START."""
        if ref in self.victims:
            return []
        s = self.shapes(ref)
        entry = max(self.entries(ref), 1)
        shown = [k for k in range(entry, len(s)) if s[k]]
        if not shown:
            return []
        start, end = max(shown[0] - 1, entry), shown[-1] + 1
        value = self._animation(s[start:end + 1], ref in self.wins)
        self.stats['moves with a face of their own'] += 1
        if start == entry and entry > 1:
            self.stats['moves entered later than their first frame (their face from there, as they start)'] += 1
            return [(MOVE_START, ANIMATION_PROP, value)]
        return [(start, ANIMATION_PROP, value)]

    def _animation(self, shapes, win):
        """The ANIMATION_PROP value playing the face animation of these shapes (one per distinct sequence)."""
        key = (tuple(shapes), win)
        if key not in self._index:
            self._index[key] = len(self.anims)
            self.anims.append(key)
        return PACK_ANIMATION | (self.first + self._index[key])

    def pose_rows(self, ref, frames=0, hold=False, voices=()):
        """The rows of a donor's intro or win pose part playing his move's clip (moveset3's pose()) for `frames`
        frames: the move's face with the shape it ends on held to the part's end, as the part holds the clip's last
        frame; hold: a later part showing that last frame alone (the shape from the part's start). voices: the frames
        of the part's voice rows (whose faces would take the face's place): a row at each that plays the rest of his
        face from there (to follow the voice row). None for a move whose face is neutral at its end and throughout."""
        win = ref in self.wins
        n = self.frames(ref)
        s = self.shapes(ref)[:n + 1]
        s = [s[-1]] * (frames + 1) if hold else s + [s[-1]] * max(0, frames + 1 - len(s))
        shown = [k for k in range(1, len(s)) if s[k]]
        if not shown:
            return []
        start, end = (1, len(s) - 1) if hold else (max(shown[0] - 1, 1), min(shown[-1] + 1, len(s) - 1))
        rows = [(MOVE_START if hold else start, ANIMATION_PROP, self._animation(s[start:end + 1], win))]
        for v in voices:                    # (one as the part is entered goes before the first row: rows' order)
            if not v & AS_ENTERED and start < v <= end:
                rows.append((v, ANIMATION_PROP, self._animation(s[v:end + 1], win)))
        self.stats['donor pose parts with his face'] += 1
        return rows


def win_refs(f, wins):
    """The refs of his win poses (moves3 Refs) and the moves they go on to."""
    out, todo = set(), [r for r in wins if r is not None]
    while todo:
        r = todo.pop()
        if r in out:
            continue
        out.add(r)
        n = f.transition(r)
        if n is not None:
            todo.append(n)
    return out


# ------------------------------------------------------------------------------------------------ the rig
class Rig:
    """A look's face: joints [face joint name]; motion(shape, eyes) -> {joint: (R (3, 3), t (3,))}, rigid motions in
    the head's bind space (x -> R x + t); per costume the weights its builder gives; info (for the log)."""

    def __init__(self, joints):
        self.joints = list(joints)
        self.info = {}

    def motion(self, shape, eyes=None):
        raise NotImplementedError

    def eye_state(self, shape, win):
        """A Tekken 3 shape's eye state in this look ('shut', 'squeeze', 'win' or None)."""
        if shape == SHUT:
            return 'shut'
        if shape == SQUEEZE:
            return 'win' if win else 'squeeze'
        return None


class MorphRig(Rig):
    """Joints that translate: sig {joint: {state: (3,)}} for the states 'mouth' (wide open), 'squeeze', 'shut' (head
    bind space); weights [{key: {joint: w}}] per costume."""

    def __init__(self, joints, sig, weights):
        Rig.__init__(self, joints)
        self.sig, self.weights = sig, weights

    def motion(self, shape, eyes=None):
        amount = {}
        if 1 <= shape <= MOUTH:
            amount['mouth'] = shape / float(MOUTH)
        state = {SQUEEZE: 'squeeze', SHUT: 'shut'}.get(shape) or {'hurt': 'shut', 'win': 'squeeze'}.get(eyes, eyes)
        if state in ('squeeze', 'shut'):
            amount[state] = 1.0
        out = {}
        for j in self.joints:
            t = sum((a * self.sig[j][s] for s, a in amount.items()), np.zeros(3))
            out[j] = (np.eye(3), t)
        return out


def fit_joints(targets, k, influences=INFLUENCES, rounds=FIT_ROUNDS):
    """Joint translations and weights that move points as `targets` say: targets (n, m) (each point's displacement in
    each state, m = 3 x states) -> (signatures (k, m), weights (n, k): each row >= 0, at most `influences` non-zero,
    summing to at most 1). Farthest-point start, then alternately each point's weights (greedy non-negative least
    squares) and the signatures (least squares)."""
    Y = np.asarray(targets, np.float64)
    n = len(Y)
    k = max(1, min(k, n))
    picks = [int(np.argmax(np.linalg.norm(Y, axis=1)))]
    d = np.minimum(np.linalg.norm(Y, axis=1), np.linalg.norm(Y - Y[picks[0]], axis=1))
    while len(picks) < k:
        nxt = int(np.argmax(d))
        if d[nxt] <= 1e-9:
            break
        picks.append(nxt)
        d = np.minimum(d, np.linalg.norm(Y - Y[nxt], axis=1))
    S = Y[picks].copy()
    W = np.zeros((n, len(S)))
    for _ in range(rounds):
        W = np.array([_weights(S, y, influences) for y in Y])
        used = W.sum(0) > 0
        A = W[:, used]
        S[used] = np.linalg.lstsq(A.T @ A + 1e-9 * np.eye(A.shape[1]), A.T @ Y, rcond=None)[0]
    W = np.array([_weights(S, y, influences) for y in Y])
    return S, W


def _nnls(A, y):
    """Non-negative least squares for a few columns (active set): x >= 0 minimising |A x - y|."""
    cols = list(range(A.shape[1]))
    while cols:
        x = np.linalg.lstsq(A[:, cols], y, rcond=None)[0]
        if (x >= 0).all():
            out = np.zeros(A.shape[1])
            out[cols] = x
            return out
        cols.pop(int(np.argmin(x)))
    return np.zeros(A.shape[1])


def _weights(S, y, influences):
    """A point's weights on signatures S (k, m) for its target y: greedy (the signature most along the residual),
    non-negative, at most `influences`, summing to at most 1."""
    w = np.zeros(len(S))
    if np.linalg.norm(y) <= 1e-12:
        return w
    chosen = []
    r = y.copy()
    norms = np.maximum(np.linalg.norm(S, axis=1), 1e-12)
    for _ in range(influences):
        score = (S @ r) / norms
        score[chosen] = -np.inf
        j = int(np.argmax(score))
        if score[j] <= 1e-12:
            break
        chosen.append(j)
        x = _nnls(S[chosen].T, y)
        r = y - S[chosen].T @ x
    if chosen:
        x = _nnls(S[chosen].T, y)
        if x.sum() > 1:
            x = x / x.sum()
        w[chosen] = x
    return w


def head_shapes(model, tp):
    """{(part, vertex index): positions (SHAPES, 3)} (TTT2 space) of the vertices of the model's head parts (its
    parts with SHAPES alternate shapes) in each shape, posed in the T-pose tp."""
    from . import body3, model3
    heads = [p.record for p in model.parts if p.present and p.shapes() >= SHAPES]
    out = collections.defaultdict(lambda: np.zeros((SHAPES, 3)))
    try:
        for i in range(SHAPES):
            for r in heads:
                model.set_shape(r, i)
            for p in body3.bind_polys(model, tp):
                if p.part in heads:
                    for k, v in enumerate(p.vidx):
                        out[(p.part, v)][i] = model3.AXES @ np.asarray(p.pos[k], np.float64)
    finally:
        for r in heads:
            model.set_shape(r, 0)
    return dict(out)


def morph_joints(bon):
    """The face joints that can carry a morph: the head's own children (not the jaw's) but the DRIVEN ones, JAW
    first."""
    names = skeleton3.names(bon)
    head = names[HEAD]
    out = [n for n in skeleton.FACE if n in names and bon['parent'][names[n]] == head and n not in DRIVEN]
    return [JAW] + [n for n in out if n != JAW] if JAW in out else out


def tekken3_rig(models, tp, bon, palettes=None, log=None):
    """The Tekken 3 look's rig (MorphRig) of his costumes' models (model3.Model, the T-pose tp of the first): every
    head vertex's displacements (the widest mouth, squeezed, shut) fitted by face joints' translations; with each
    costume's closed-eye palette (palettes: closed_eye_palette() per costume) also his eyes' closed-eye layer
    (eye_layers(): rig.layers[costume])."""
    states = (('mouth', MOUTH), ('squeeze', SQUEEZE), ('shut', SHUT))
    keys, Y = [], []
    for n, model in enumerate(models):
        for key, P in sorted(head_shapes(model, tp).items()):
            keys.append((n, key))
            Y.append(np.concatenate([P[s] - P[0] for _, s in states]))
    Y = np.array(Y) if Y else np.zeros((0, 9))
    moving = np.abs(Y).max(1) > MOVES if len(Y) else np.zeros(0, bool)
    joints = morph_joints(bon)
    k = min(JOINTS, len(joints) - (EYES if palettes else 0))       # (with the eyes' layers: a joint each left)
    S, W = fit_joints(Y[moving], k) if moving.any() else (np.zeros((0, 9)), np.zeros((0, 0)))
    order = list(range(len(S)))
    if len(S):
        # the jaw: the signature that drops the most in the mouth state, weighted by its points
        drop = -S[:, 1] * (W > 0).sum(0)
        jaw = int(np.argmax(drop))
        order = [jaw] + [j for j in order if j != jaw]
    names = [joints[i] for i in range(len(order))]
    sig = {names[i]: {s: S[j][3 * c:3 * c + 3] for c, (s, _) in enumerate(states)} for i, j in enumerate(order)}
    weights = [dict() for _ in models]
    mv = [kk for kk, m in zip(keys, moving) if m]
    for row, (n, key) in zip(W, mv):
        weights[n][key] = {names[i]: row[j] for i, j in enumerate(order) if row[j] > 0}
    rig = MorphRig(names, sig, weights)
    if len(S):
        err = np.linalg.norm((W @ S - Y[moving]).reshape(-1, 3), axis=1)
        rig.info = dict(points=int(moving.sum()), joints=len(names), rms=float(np.sqrt((err ** 2).mean())),
                        worst=float(err.max()), widest=float(np.abs(Y[:, :3]).max()))
        if log:
            log('face: %d head vertices of %d costumes on %d face joints (Tekken 3\'s mouth, squeezed and shut shapes '
                'as morphs: residual %.2f mm RMS, %.2f mm at most; the widest move %.0f mm)' % (
                    rig.info['points'], len(models), rig.info['joints'], rig.info['rms'], rig.info['worst'],
                    rig.info['widest']))
    rig.layers = [None] * len(models)
    if palettes and len(S):
        eye_layers(rig, models, tp, bon, palettes, log=log)
    return rig


# Tekken 3 draws his eyes' triangles with the closed-eye palette in the eye shapes (the program copies it over the
# eyes' palette row as it sets either: its fighter's palette without an image, all one dark colour): what of the eye
# shows above his closed lid is a dark line, not his eye. TTT2 cannot swap a palette, so the eye's triangles are
# copied with that palette (a layer, each eye's on a face joint the morph leaves free), shown EPS in front of the
# eye in the rig's own shut eye and hidden DEPTH inside his head otherwise.
LAYER_KEY = 'layer'                 # a layer corner's vertex key: (part, (LAYER_KEY, the eye vertex's index))
EYES = 2                            # face joints the morph leaves for the closed-eye layers (an eye each)
LOST = 0.25                         # the eyes' palette row: its triangles lose this share of their area or more


def closed_eye_palette(vram):
    """The fighter's closed-eye palette (model3.Vram: its one palette without an image), None without exactly one."""
    bare = getattr(vram, 'bare_palettes', [])
    return bare[0] if len(bare) == 1 else None


def _tri_area(q):
    return float(np.linalg.norm(np.cross(q[1] - q[0], q[2] - q[0]))) / 2


def eye_clut(model, tp):
    """The palette (the program's CLUT number) his eyes are drawn with: of the head parts' triangles, the palette
    whose triangles lose the most area from the neutral shape to the shut one (the eye folds under the lid; at
    least LOST of it), or None."""
    from . import body3, model3
    heads = [p.record for p in model.parts if p.present and p.shapes() >= SHAPES]
    if not heads:
        return None
    shapes = head_shapes(model, tp)
    mesh = model3.Mesh([p for p in body3.bind_polys(model, tp) if p.part in heads])
    area = collections.defaultdict(lambda: np.zeros(2))
    for t in mesh.triangles:
        for i, s in enumerate((0, SHUT)):
            area[mesh.pages[t.page][1]][i] += _tri_area([shapes[(t.part, c.vidx)][s] for c in t.corners])
    best, lost = None, 0.0
    for clut, (a0, a1) in sorted(area.items()):
        if a0 > 0 and a0 - a1 > lost and (a0 - a1) / a0 >= LOST:
            best, lost = clut, a0 - a1
    return best


def eye_layers(rig, models, tp, bon, palettes, log=None):
    """Adds his eyes' closed-eye layers to the Tekken 3 rig (changed in place): per costume rig.layers[n] = {'clut':
    the eyes' palette, 'palette': the closed-eye one, 'pos': {(part, vertex): its layer corner's bind place (TTT2
    space)}}, the layer corners' weights (each eye's on a face joint of its own the morph leaves free) and those
    joints' motions (the push, in the squeezed and shut states). Each eye's layer lies EPS of the eye's size outside
    the rig's own shut eye when shown; bind = shown less the push: DEPTH of the eye's size along its outward normal
    (the mean of its corners' normals)."""
    from . import body3, model3
    say = log or (lambda *a: None)
    spare = [j for j in morph_joints(bon) if j not in rig.joints]
    plans, sides_seen = [], collections.defaultdict(list)
    for n, (model, palette) in enumerate(zip(models, palettes)):
        clut = eye_clut(model, tp) if palette is not None else None
        if clut is None:
            plans.append(None)
            continue
        heads = [p.record for p in model.parts if p.present and p.shapes() >= SHAPES]
        shapes = head_shapes(model, tp)
        eye = [p for p in body3.bind_polys(model, tp) if p.part in heads and p.clut == clut]
        shown = {}
        for p in eye:
            for v in p.vidx:
                key = (p.part, v)
                shares = rig.weights[n].get(key, {})
                total = max(sum(shares.values()), 1.0)
                shown[key] = shapes[key][0] + sum((x / total * rig.sig[j]['shut'] for j, x in shares.items()),
                                                  np.zeros(3))
        sides = collections.defaultdict(list)
        for p in eye:
            sides[bool(np.mean([shown[(p.part, v)][0] for v in p.vidx]) >= 0)].append(p)
        for side, ps in sides.items():
            nrm = sum((model3.AXES @ np.asarray(x, np.float64) for p in ps for x in p.nrm), np.zeros(3))
            keys = sorted({(p.part, v) for p in ps for v in p.vidx})
            size = float(np.ptp(np.array([shapes[k][0] for k in keys]), 0).max())
            sides_seen[side].append((nrm, size))
            sides[side] = keys
        plans.append((clut, palette, shown, dict(sides)))
    if not sides_seen:
        say('face: no eye palette found: the eyes keep their palette when shut')
        return
    if len(spare) < len(sides_seen):
        say('face: no face joints left for the closed-eye layers: the eyes keep their palette when shut')
        return
    pushes = {}
    for (side, seen), joint in zip(sorted(sides_seen.items()), spare):
        nrm = sum((s[0] for s in seen), np.zeros(3))
        if np.linalg.norm(nrm) < 1e-9:
            say('face: an eye without normals: the eyes keep their palette when shut')
            return
        nrm = nrm / np.linalg.norm(nrm)
        size = max(s[1] for s in seen)
        pushes[side] = (joint, nrm, size)
    for n, plan in enumerate(plans):
        if plan is None:
            continue
        clut, palette, shown, sides = plan
        pos = {}
        for side, keys in sides.items():
            joint, nrm, size = pushes[side]
            for key in keys:
                pos[key] = shown[key] + EPS * size * nrm - DEPTH * size * nrm
                rig.weights[n][(key[0], (LAYER_KEY, key[1]))] = {joint: 1.0}
        rig.layers[n] = dict(clut=clut, palette=palette, pos=pos)
    for joint, nrm, size in pushes.values():
        rig.joints.append(joint)
        rig.sig[joint] = {'mouth': np.zeros(3), 'squeeze': DEPTH * size * nrm, 'shut': DEPTH * size * nrm}
    say('face: closed-eye layers on %s (%d eye corners, pushed %s mm when the eyes shut)' % (
        ', '.join(p[0] for p in pushes.values()), sum(len(layer['pos']) for layer in rig.layers if layer),
        '/'.join('%.0f' % (DEPTH * p[2]) for p in pushes.values())))


def eye_layer_polys(polys, layer):
    """The closed-eye layer's polygons: copies of the eyes' polygons (model3.Polygon of body3.bind_polys, drawn with
    layer['clut']) drawn with the closed-eye palette at the layer's places, their vertices keyed (LAYER_KEY, v)."""
    import copy
    from . import model3
    out = []
    for p in polys:
        if p.clut != layer['clut'] or any((p.part, v) not in layer['pos'] for v in p.vidx):
            continue
        q = copy.copy(p)
        q.clut = layer['palette']
        q.pos = np.array([model3.AXES.T @ layer['pos'][(p.part, v)] for v in p.vidx], np.asarray(p.pos).dtype)
        q.vidx = [(LAYER_KEY, v) for v in p.vidx]
        out.append(q)
    return out


def mouth_gap(model, tp):
    """How wide Tekken 3 opens his mouth (mm): the widest shape's upward move less its downward one."""
    d = np.array([P[MOUTH] - P[0] for P in head_shapes(model, tp).values()])
    return float(d[:, 1].max() - d[:, 1].min()) if len(d) else 0.0


class LookRig(Rig):
    """The 3DS look's rig: the jaw (JAW turns by `angle` radians at the widest mouth about the head's x axis through
    `hinge`), the eye layers ({(state, side): (joint, shift (3,))}: a pose showing the state moves the joint by
    shift); weights: {vertex: {joint: w}} (shares of the vertex's head weight), the same for both costumes."""

    def __init__(self, joints, hinge, angle, layers, weights):
        Rig.__init__(self, joints)
        self.hinge, self.angle, self.layers, self.weights = np.asarray(hinge, np.float64), angle, layers, weights

    def eye_layer(self, eyes):
        """The layer a pose's eye state shows ('squeeze': the calm closed eyes; one missing: the closest there is)."""
        want = {'squeeze': 'shut'}.get(eyes, eyes)
        have = {s for s, _ in self.layers}
        for s in (want, 'shut'):
            if s in have:
                return s
        return None

    def motion(self, shape, eyes=None):
        out = {j: (np.eye(3), np.zeros(3)) for j in self.joints}
        if 1 <= shape <= MOUTH and JAW in out:
            a = self.angle * shape / float(MOUTH)
            c, s = np.cos(a), np.sin(a)
            R = np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
            out[JAW] = (R, self.hinge - R @ self.hinge)
        state = self.eye_layer(eyes or self.eye_state(shape, False)) if (eyes or shape >= SQUEEZE) else None
        for (s, side), (joint, shift) in self.layers.items():
            if s == state:
                out[joint] = (np.eye(3), np.asarray(shift, np.float64))
        return out


def _edges(meshes):
    e = set()
    for f, _, tris, _ in meshes:
        for t in np.asarray(tris) + f:
            for a, b in ((0, 1), (1, 2), (2, 0)):
                e.add((min(t[a], t[b]), max(t[a], t[b])))
    return np.array(sorted(e), np.int64).reshape(-1, 2)


def jaw_weights(rebound, head_width):
    """Per vertex of the rebound look its share on the 3DS jaw bone, blended over the mesh near the mouth's corners
    (the partly jaw-weighted vertices farthest left and right): within CORNER x the head's width of a corner each
    vertex moves towards its neighbours' mean (strength fading with the distance), CORNER_STEPS times."""
    src = rebound.source
    w = np.zeros(len(rebound.pos))
    for v in range(len(src.bones)):
        for b, x in zip(src.bones[v], src.weights[v]):
            if b >= 0 and x > 0 and src.roles.get(b, (None,))[0] == 'jaw':
                w[v] += x
    part = (w > 0.02) & (w < 0.98)
    if not part.any():
        return w
    pos = rebound.pos
    corners = [pos[part][np.argmax(pos[part][:, 0])], pos[part][np.argmin(pos[part][:, 0])]]
    d = np.min([np.linalg.norm(pos - c, axis=1) for c in corners], axis=0)
    k = np.clip(1 - d / max(CORNER * head_width, 1e-6), 0, 1) ** 2
    E = _edges(rebound.meshes)
    group = look3ds.welds(pos)
    for _ in range(CORNER_STEPS):
        acc, cnt = np.zeros_like(w), np.zeros_like(w)
        np.add.at(acc, E[:, 0], w[E[:, 1]])
        np.add.at(cnt, E[:, 0], 1)
        np.add.at(acc, E[:, 1], w[E[:, 0]])
        np.add.at(cnt, E[:, 1], 1)
        avg = np.where(cnt > 0, acc / np.maximum(cnt, 1), w)
        w = w + 0.5 * k * (avg - w)
        w = look3ds.weld_mean(w[:, None], group)[:, 0]
    return w


def jaw_angle(pos, w, hinge, gap):
    """The jaw's turn (radians) that moves its front (the farthest forward vertex at least half on the jaw) `gap` mm."""
    on = w >= 0.5
    if not on.any() or gap <= 0:
        return 0.0
    tip = pos[on][np.argmax(pos[on][:, 2])]
    r = np.linalg.norm((tip - hinge)[1:])
    return float(2 * np.arcsin(np.clip(gap / max(2 * r, 1e-6), 0, 1)))


def eye_cells(image, uv):
    """The eye atlas's cells: image (h, w, 4) uint8 (row 0 at v = 0, the pack's UVs), uv (n, 2) the eye mesh's (in
    one cell) -> (cell size (du, dv), own cell (i, j), {state: (i, j)}) for the states 'shut' (closed, the arc sags),
    'win' (closed, the arc bulges), 'hurt' (half closed: the most skin of the cells with eye white and skin)."""
    lo, hi = uv.min(0), uv.max(0)
    size = []
    for a in range(2):
        s = 1.0
        while s / 2 >= hi[a] - lo[a] and np.floor(lo[a] / (s / 2)) == np.floor((hi[a] - 1e-9) / (s / 2)):
            s /= 2
        size.append(s)
    du, dv = size
    own = (int(np.floor(lo[0] / du)), int(np.floor(lo[1] / dv)))
    h, w = image.shape[:2]
    rgb = image[..., :3].astype(np.float64) / 255.0
    c = look3ds.hsv(rgb)
    skin = look3ds.skin_colour(image.reshape(-1, image.shape[-1]))
    states, halves = {}, []
    for i in range(int(round(1 / du))):
        for j in range(int(round(1 / dv))):
            if (i, j) == own:
                continue
            y0, y1 = int(round(j * dv * h)), int(round((j + 1) * dv * h))
            x0, x1 = int(round(i * du * w)), int(round((i + 1) * du * w))
            cell = c[y0:y1, x0:x1].reshape(-1, 3)
            if not len(cell):
                continue
            white = ((cell[:, 1] <= WHITE[0]) & (cell[:, 2] >= WHITE[1])).mean()
            hue = np.abs((cell[:, 0] - (skin[0] if skin is not None else 0) + 180) % 360 - 180)
            skinny = ((hue <= SKINLIKE) & (cell[:, 1] >= 0.3) & (cell[:, 2] >= 0.3)).mean() if skin is not None else 0
            dark = cell[:, 2] < DARK
            if skinny >= CLOSED_SKIN and white < WHITE_MIN and dark.sum() >= 8:
                yy, xx = np.nonzero(dark.reshape(y1 - y0, x1 - x0))
                a = np.polyfit(xx.astype(np.float64), yy.astype(np.float64), 2)[0]
                states.setdefault('win' if a > 0 else 'shut', (i, j))
            elif white >= WHITE_MIN and skinny > 0.15:
                halves.append((skinny, (i, j)))
    if halves:
        states['hurt'] = max(halves)[1]
    return (du, dv), own, states


def padded_atlas(image, cell, cells, pad=PAD):
    """The eye atlas re-laid for drawing at grazing angles: only `cells` [(i, j)] of image (h, w, 4) (cells `cell` =
    (du, dv) in UVs, row 0 at v = 0), each in a slot of its own, side by side, with a border `pad` x its side wide of
    its own edge texels repeated, the sides rounded up to powers of two (the rest the slots' edge texels): a sampler
    reading past a cell (a steep fold of the eye, anisotropic filtering) reads that cell's edge, not the next cell's
    picture. -> (image, {(i, j): (scale (2,), offset (2,))}: a UV in cell (i, j) becomes uv * scale + offset)."""
    h, w = image.shape[:2]
    cw, ch = int(round(cell[0] * w)), int(round(cell[1] * h))
    bw, bh = int(round(pad * cw)), int(round(pad * ch))
    sw, sh = cw + 2 * bw, ch + 2 * bh
    cells = list(dict.fromkeys(cells))
    W = 1 << int(np.ceil(np.log2(sw * len(cells))))
    H = 1 << int(np.ceil(np.log2(sh)))
    slots, maps = [], {}
    for k, (i, j) in enumerate(cells):
        x0, y0 = int(round(i * cell[0] * w)), int(round(j * cell[1] * h))
        slots.append(np.pad(image[y0:y0 + ch, x0:x0 + cw], ((bh, bh), (bw, bw), (0, 0)), mode='edge'))
        maps[(i, j)] = (np.array([w / float(W), h / float(H)]),
                        np.array([(k * sw + bw - x0) / float(W), (bh - y0) / float(H)]))
    row = np.concatenate(slots, 1)
    out = np.pad(row, ((0, H - sh), (0, W - row.shape[1]), (0, 0)), mode='edge')
    return out.astype(image.dtype), maps


def look_rig(rebound, images, bon, gap, log=None):
    """The 3DS look's rig (LookRig) of the rebound look (look3ds.rebind; images: its textures {name: RGBA}); gap: how
    wide Tekken 3 opens his mouth (mouth_gap). Adds the eye layers to the rebound's vertices and meshes, and re-lays
    the eye atlas (padded_atlas: images[name] replaced, the eye's UVs moved) when no other mesh uses it (in place)."""
    src = rebound.source
    names = skeleton3.names(bon)
    pos = rebound.pos
    width = float(pos[:, 0].max() - pos[:, 0].min())
    # the head's width: the vertices on the head's bones (the look's own; gloves3's come after them)
    on_head = np.array([any(b >= 0 and src.roles.get(b, ('body',))[0] in ('jaw', 'brow', 'upper face', 'head')
                            and x > 0 for b, x in zip(src.bones[v], src.weights[v])) for v in range(len(src.bones))])
    if on_head.any():
        width = float(pos[:len(on_head)][on_head][:, 0].max() - pos[:len(on_head)][on_head][:, 0].min())
    w = jaw_weights(rebound, width)
    s, t = rebound.maps['head']
    jaw_joint = src.joints.get(('jaw', None))
    weights = {}
    hinge, angle = np.zeros(3), 0.0
    if jaw_joint is not None and JAW in names and (w > 0).any():
        hinge = np.asarray(jaw_joint, np.float64) * s + t
        angle = jaw_angle(pos, w, hinge, gap)
        for v in np.nonzero(w > 1e-4)[0]:
            weights[int(v)] = {JAW: float(w[v])}
    layers = {}
    joints = [JAW] if angle else []
    eye = _eye_mesh(rebound)
    states, atlas = {}, None
    if eye is not None:
        f, count, tris, name = eye
        verts = np.arange(f, f + count)
        (du, dv), own, states = eye_cells(images[name], rebound.uv[verts])
        size = float(np.linalg.norm(pos[verts].max(0) - pos[verts].min(0))) / 2
        new_pos, new_nrm, new_uv, new_slots, new_meshes, sources = [], [], [], [], [], []
        first = len(pos)
        cell_of = [(verts, own)]                    # (vertices, their atlas cell)
        for state in LAYERS:
            if state not in states:
                continue
            ci, cj = states[state]
            off = np.array([(ci - own[0]) * du, (cj - own[1]) * dv])
            for side, sign in (('L', 1.0), ('R', -1.0)):
                sel = verts[np.sign(pos[verts, 0]) == sign]
                joint = LAYER_JOINTS[(state, side)]
                if not len(sel) or joint not in names:
                    continue
                n = rebound.nrm[sel].mean(0)
                n = n / max(np.linalg.norm(n), 1e-9)
                shift = DEPTH * size * n
                at = first + sum(len(x) for x in new_pos)
                local = {v: at + k for k, v in enumerate(sel)}
                new_pos.append(pos[sel] + EPS * size * rebound.nrm[sel] - shift)
                new_nrm.append(rebound.nrm[sel])
                new_uv.append(rebound.uv[sel] + off)
                new_slots.extend(dict(rebound.slots[v]) for v in sel)
                sources.append(sel)
                keep = [tr for tr in np.asarray(tris) + f if all(x in local for x in tr)]
                if keep:
                    new_meshes.append((at, len(sel), np.array([[local[x] - at for x in tr] for tr in keep]), name))
                for k in range(len(sel)):
                    weights[at + k] = {joint: 1.0}
                layers[(state, side)] = (joint, shift)
                joints.append(joint)
                cell_of.append((np.arange(at, at + len(sel)), (ci, cj)))
        if new_pos:
            rebound.pos = np.concatenate([pos] + new_pos)
            rebound.nrm = np.concatenate([rebound.nrm] + new_nrm)
            rebound.uv = np.concatenate([rebound.uv] + new_uv)
            rebound.slots = list(rebound.slots) + new_slots
            others = [m for m in rebound.meshes if m[3] == name and m is not eye]
            rebound.meshes = list(rebound.meshes) + new_meshes
            shares = getattr(rebound, 'shares', None)
            if shares is not None and len(shares) == first:
                rebound.shares = np.concatenate([shares] + [shares[sel] for sel in sources])
            if not others:                      # (the atlas is the eye's alone: re-laid with borders)
                images[name], maps = padded_atlas(images[name], (du, dv), [c for _, c in cell_of])
                uv = np.array(rebound.uv, np.float64)
                for vs, c in cell_of:
                    scale, offset = maps[c]
                    uv[vs] = uv[vs] * scale + offset
                rebound.uv = uv.astype(np.asarray(rebound.uv).dtype)
                atlas = images[name].shape[1::-1]
    rig = LookRig(joints, hinge, angle, layers, weights)
    rig.info = dict(angle=float(np.degrees(angle)), gap=gap, cells=states, layers=sorted(layers), atlas=atlas)
    rebound.face = rig
    if log:
        log('face: the 3DS jaw on %s (%d vertices, its corners blended over %.0f mm), open %.1f degrees at the widest '
            '(Tekken 3\'s mouth %.0f mm); eye layers %s from the eye atlas\'s cells %s' % (
                JAW, sum(1 for v in weights.values() if JAW in v), CORNER * width, np.degrees(angle), gap,
                ', '.join('%s %s' % k for k in sorted(layers)) or 'none', states))
        if atlas:
            log('face: the eye atlas re-laid as %d x %d: its %d cells in use, each with a border of its own edge' % (
                atlas[0], atlas[1], len(set(states.values())) + 1))
    return rig


def _eye_mesh(rebound):
    """The look's eye mesh: the smallest mesh with a texture of its own (not the first mesh's, nor gloves3's)."""
    body = rebound.meshes[0][3]
    own = getattr(rebound, 'own', {})
    others = [m for m in rebound.meshes if m[3] != body and m[3] not in own]
    return min(others, key=lambda m: m[1]) if others else None


def reweigh(bones, weights, rig, head_bone, names, vertices=None):
    """Skin weights (n, 4) bones and weights moved from the head bone to the rig's face joints: a vertex's share w of
    joint j takes w x its head weight (rig.weights: {vertex: {joint: w}}; vertices: the row of each key, default the
    keys themselves). At most 4 bones a vertex (the smallest dropped, the rest scaled to 1)."""
    bones, weights = np.array(bones), np.array(weights, np.float64)
    for key, shares in rig.items():
        v = key if vertices is None else vertices.get(key)
        if v is None:
            continue
        cur = collections.defaultdict(float)
        for b, x in zip(bones[v], weights[v]):
            if x > 0:
                cur[int(b)] += x
        h = cur.get(head_bone, 0.0)
        if h <= 0:
            continue
        total = sum(shares.values())
        for j, x in shares.items():
            cur[names[j]] += h * x / max(total, 1.0)
        cur[head_bone] = h * (1 - min(total, 1.0))
        top = sorted(((b, x) for b, x in cur.items() if x > 1e-6), key=lambda kv: -kv[1])[:4]
        s = sum(x for _, x in top)
        bones[v] = [b for b, _ in top] + [top[0][0]] * (4 - len(top))
        weights[v] = [x / s for _, x in top] + [0.0] * (4 - len(top))
    return bones, weights


def reweigh_corner(w, rig_weights, key, head_bone, names):
    """body3's corner weights {bone: w} with the head bone's share moved to the face joints (rig_weights[key])."""
    shares = rig_weights.get(key)
    h = w.get(head_bone, 0.0)
    if not shares or h <= 0:
        return w
    out = dict(w)
    total = sum(shares.values())
    for j, x in shares.items():
        out[names[j]] = out.get(names[j], 0.0) + h * x / max(total, 1.0)
    out[head_bone] = h * (1 - min(total, 1.0))
    top = sorted(((b, x) for b, x in out.items() if x > 1e-6), key=lambda kv: -kv[1])[:4]
    s = sum(x for _, x in top)
    return {b: x / s for b, x in top}


def reroot(bon, head):
    """The skeleton (bone dict, changed in place and returned) with the face's root joint (HEAD, the face joints'
    parent) a child of the bone his head is skinned to (`head`, the head slot's), at the same bind place. In the
    donor's skeleton it hangs on the head's assist bone, which the game keeps at its bind offset from the neck's assist
    while it turns it as the head turns [P: bone matrices read in a fight], so with his head bowed a face skinned to
    it slid over his head: his eyelids beside his eyes, his jaw out of his face. Under his head's bone it moves with
    his head. The bind (every bone's world place, so every skin) is unchanged; no body bone (the ones the hit and hurt
    points use) moves."""
    names = skeleton3.names(bon)
    if HEAD not in names or head not in names:
        return bon
    i, h = names[HEAD], names[head]
    if bon['parent'][i] == h or h > i:
        return bon
    W = bone.world_matrices(bon)
    L = np.linalg.inv(W[h]) @ W[i]
    bon['parent'][i] = h
    bon['t'][i] = L[:3, 3]
    bon['r'][i] = bone.euler_xyz_from_matrix(L[:3, :3])
    return bon


# ------------------------------------------------------------------------------------------------ the animations
def channel_values(rig, bon, poses, extras):
    """A face animation's values (frames, CHANNELS, 3) of poses [(shape, eye state)] a frame: each face joint's local
    translation and rotation (axis_angles) for its rig motion (the bind where the rig has none); extras (frames or 1,
    CHANNELS - EXTRA, 3): the other channels."""
    names = skeleton3.names(bon)
    W = bone.world_matrices(bon)
    H = W[names[HEAD]]
    Hi = np.linalg.inv(H)
    F = len(poses)
    vals = np.zeros((F, cface.CHANNELS, 3))
    cache = {}
    motions = []
    for p in poses:
        if p not in cache:
            cache[p] = rig.motion(*p)
        motions.append(cache[p])
    for k, name in enumerate(skeleton.FACE):
        if name not in names:
            continue
        i = names[name]
        L = np.eye(4)
        L[:3, :3] = bone.matrix_from_euler_xyz(np.asarray(bon['r'][i], np.float64))
        L[:3, 3] = bon['t'][i]
        parent = bon['parent'][i]
        on_head = parent == names[HEAD]
        Rs, ts = [], []
        for m in motions:
            if name in m and on_head:
                G = np.eye(4)
                G[:3, :3], G[:3, 3] = m[name]
                La = Hi @ G @ H @ L
            else:
                La = L
            Rs.append(La[:3, :3])
            ts.append(La[:3, 3])
        vals[:, 2 * k] = ts
        vals[:, 2 * k + 1] = animation.axis_angles(np.array(Rs))
    ex = np.asarray(extras, np.float64)
    vals[:, EXTRA:] = ex if len(ex) == F else np.repeat(ex[:1], F, 0)
    return vals


def library_poses(frames, table, closure, hurt_eyes='hurt'):
    """The library's poses a frame: neutral, but BLINK's eyes shut where the donor's lids are half closed or more,
    CLOSED's shut, the HIT expressions' hurt eyes (without the table: shut wherever the donor's lids are)."""
    if table is None:
        return [(0, 'shut' if c >= HALF else None) for c in closure[:frames]]
    poses = [(0, None)] * frames
    for k, (s, e, _) in enumerate(table):
        if k == BLINK:
            for f in range(s, min(e + 1, frames)):
                poses[f] = (0, 'shut' if closure[f] >= HALF else None)
        elif k == CLOSED:
            for f in range(s, min(e + 1, frames)):
                poses[f] = (0, 'shut')
        elif k in HIT:
            for f in range(s + HURT_EDGE[0], min(e - HURT_EDGE[1] + 1, frames)):
                poses[f] = (0, hurt_eyes)
    return poses


def voice_poses(closure):
    """The poses of a face the game plays with his voice (closure: the donor's lids a frame, from the library's
    neutral face: lid_closure): neutral, but the knock-out's (the donor's lids still shut on its last frame: they stay
    shut) shuts his eyes where the donor's lids are half closed or more."""
    if not len(closure) or closure[-1] < HALF:
        return [(0, None)] * len(closure)
    return [(0, 'shut' if c >= HALF else None) for c in closure]


def rebuild(moveset, pack, rig, bon, rpx, timelines=None, log=None):
    """The moveset (bytes) and motion pack with every face animation made for the rig, and the timelines' face
    animations added to the pack's face MOTA (numbered as Timelines.rows numbered them)."""
    motas = face_motas(moveset, pack)
    start, endian, entries, anims = motas['moveset']
    lib = animation.decode(anims[entries[LIBRARY]], endian)['values'].astype(np.float64)
    table = expression_table(rpx, len(lib)) if rpx is not None else None
    closed = lib[table[CLOSED][0]] if table is not None and CLOSED < len(table) else lib[np.argmax(
        lid_closure(lib, lib[0]))]
    descriptors = animation.header(anims[entries[LIBRARY]], endian)['descriptors']
    made = 0
    out = {}
    for where, (st, e, ents, ans) in motas.items():
        new = []
        for a in ans:
            h = animation.header(a, e)
            if not cface._is_face(h):
                new.append(a)
                continue
            v = animation.decode(a, e)['values'].astype(np.float64)
            closure = lid_closure(v, closed)
            if where == 'moveset' and a is ans[entries[LIBRARY]]:
                poses = library_poses(len(v), table, closure)
            elif where == 'moveset':            # (the faces the game plays with his voice)
                poses = voice_poses(lid_closure(np.concatenate([lib[:1], v]), closed)[1:])
            else:                               # (the donor's poses': neutral)
                poses = [(0, None)] * len(v)
            new.append(animation.encode_compressed(h['descriptors'], channel_values(rig, bon, poses, v[:, EXTRA:])))
            made += 1
        ents = list(ents)
        if where == 'pack' and timelines is not None:
            first = len(ents)
            if timelines.first != first:
                raise ValueError('the face animations were numbered from %d, the pack has %d' % (timelines.first,
                                                                                                 first))
            for shapes, win in timelines.anims:
                poses = [(s, 'win' if (win and s in (SQUEEZE, SHUT)) else None) for s in shapes]
                new.append(animation.encode_compressed(descriptors, channel_values(rig, bon, poses, lib[:1, EXTRA:])))
                ents.append(len(new) - 1)
        container = moveset if where == 'moveset' else pack
        out[where] = cface._mota(container[st:st + 0x14], ents, new)
    moveset = cface._with_mota(moveset, cface.MOTBIN_SLOT, out['moveset'])
    items = [pack[o:o + s] for o, s in motion.pack_items(pack)]
    items[cface.PACK_ITEM] = out['pack']
    pack = motion.build_pack(items)
    if log:
        log('face: %d face animations made for his face (the expressions %s), %d of his own from Tekken 3\'s moves' % (
            made, 'found in the executable' if table is not None else 'NOT found: the donor\'s closed lids kept',
            len(timelines.anims) if timelines is not None else 0))
    return moveset, pack
