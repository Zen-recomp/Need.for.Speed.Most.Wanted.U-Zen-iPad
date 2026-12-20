"""Imports a Tekken 3 fighter (Gon) from the player's PlayStation disc image of Tekken 3 (Europe) into a character
pack.

importer.run hands a fighter over here when its definition names a TEKKEN3_CODE (characters.game_of). Tekken 3's
formats are its own, so its model, skeleton, clips and moveset are rebuilt for TTT2 (this package's modules); the
pack's other files come from the donor (the definition's DONOR) as for every added fighter. The steps, in order:

    open       the copy (disc.open_copy: only the pinned pressing; anything else is refused with what to choose)
    place      the pack's place (pack.choose_slot: its own, else the first free) -> select id, motion row, cell
    model      his model and textures (model3) on the pack skeleton (skeleton3.build: the donor's bones moved onto
               his joints), as NUD/NUT (body3), both costumes (the 1P and the 2P look), the donor's springs re-tuned
               for his tail, and his still hit points (points(): tail tip, snout, breath)
    pictures   his select screen portrait and name graphic from the disc (pictures3), renders of his model for the
               costume chooser (render()) through convert/art.py
    voice      his Tekken 3 voice bank (voice3) in the donor's sound bank layout (convert/voice.py)
    3DS look   optional (look3ds: the player's 3DS game of him given): that game's model and textures on his skeleton
               for both costumes (and the chooser's renders of them), its voice in his Tekken 3 voice's places, its
               picture of him as his portrait (art3ds: all of him on the select, VS and loading screens, his head
               close up in the grid cells, team bars, rank plates and fight HUD); any other file, or none, leaves
               every step above as it is
    moveset    his moveset grafted onto the donor's (moveset3.Graft3), his clips (motion3) for every animation it
               plays; his breath drawn with a TTT2 fighter's beam (breath())
    commands   his command list in Practice: his own Tekken 3 list's names, read from the disc (names3), walked
               through the converted moveset (convert/movelist_rows.py)
    outfits    his two costumes as the costume chooser's outfits (the definition's OUTFITS)
    pack       the pack (pack.write), with a copy of its pictures (source/) so that what the packs share is made
               again without the disc image; his body (character.ini body: BODY's size and height)
    shared     what the packs share (importer._shared), unless the caller makes it once after several fighters

Only the disc image is read (nothing is written to it); nothing of the game is kept in this project.

Written for this project (no third-party code).
"""
import os
import time
import types

import numpy as np

from .. import InputError, pack, shared, source as sources
from ..characters import CHARACTERS, definition, game_of
from ..convert import art, chains, effects as fx, itemdb, model as cmodel, movelist_rows, namecall, outfits, \
    tagsystem, tiger, voice, weapons
from ..ttt2 import bone, motbin, nut
from ..ttt2.archive import key_of, member_key

# the beam the breath is drawn with: the item database's effect BEAM_EFFECT (every TTT2 database names it
# eff_koyuu_beam00), and the extra move properties that start it (its kind; its record, a pushback with its extras)
# and end it (convert/tagsystem.py reads and writes the property lists)
BEAM_EFFECT = 100
BEAM_LOOK = '%s/alo/eff_koyuu_beam00.alo'
BEAM_KIND, BEAM_RECORD, BEAM_END = 0x8145, 0x8146, 0x8147
POINT_CODE = weapons.POINT_LOCATION             # the hit location of a held item's point slot 0 (70)
# the costume renders' pose: the first frame of this animation of his [moves3 key], where he stands upright with his
# feet under him: much narrower than his stance, so he can stand tall in the chooser's tall and narrow pictures
RENDER_ANIMATION = 'o041'
RENDER_HEIGHT = 900                             # pixels of a costume render (art.py scales it down)
FRONT_BAND = 0.02                               # the snout's front: the head's corners this share of its depth
                                                # behind its frontmost
POINT_PARTS = 18                    # hit parts from here are places past his model's joints (moveset3.POINTS)
FIT_NEAR = 30.0                     # mm: a baked hit point this near a slot is on that slot, not a fitted part's
RENDER_TURN = -0.25                             # radians about the vertical: his left side a little to the viewer
CHOOSER_MARGIN = 4                              # pixels the costume chooser's picture keeps free each side


def _steps(log):
    start = time.time()
    return lambda text: log('%5.1f s  %s' % (time.time() - start, text))


# ------------------------------------------------------------------------------------------------ the source
class Source:
    """What the TTT2 side asks a fighter's source (source.py) for, from the copy of Tekken 3: its pictures
    (picture(), pictures3; renders: the costume chooser's, given once the model is made) and its voice clips
    (clips(), voice3)."""

    game = 'tekken3'
    NAME = 'Tekken 3'

    def __init__(self, t3, d=None, look=None):
        self.t3, self._d = t3, d
        self._pictures = self._clips = None
        self.renders = {}
        self.look = look                    # look3ds.Look: his voice has its 3DS game's waves (None: Tekken 3's)
        self.art = None                     # art3ds.open_art: his 'portrait' and head close-up from his 3DS game
        #                                     (None: Tekken 3's portrait for both)

    def __repr__(self):
        return '<Tekken 3 source %r>' % (getattr(self.t3, 'path', self.t3),)

    def _spec(self, d=None):
        return (d or self._d).TEKKEN3

    def pictures(self, d=None):
        if self._pictures is None:
            from . import pictures3
            spec = self._spec(d)
            self._pictures = pictures3.Pictures(self.t3, spec['cell'], spec['slots'][0], renders=self.renders)
        return self._pictures

    def picture(self, key):
        if self.art is not None:
            from . import pictures3
            name, box = pictures3.parse(key)
            if name == 'portrait':
                art = self.art.portrait
                return pictures3.crop(art, box) if box is not None else art.copy()
        return self.pictures().picture(key)

    def own_bust(self):
        """His head close-up for the small faces (convert/art.py OWN_BUST) from his 3DS game, or None (Tekken 3's
        portrait frames them, as the definition's ART says)."""
        return None if self.art is None else self.art.bust.copy()

    def clips(self, d, log=None):
        """His voice clips (voice3.clips), decoded once (shared/'s name calls ask again)."""
        if self._clips is None:
            from . import voice3
            from . import look3ds
            spec = self._spec(d)
            record = voice_record(d, look3ds.voiced(self.look, d))
            self._clips = voice3.clips(self.t3, spec['slots'][0], record, d.CODE, log)
            if self.look is not None:
                self._clips = look3ds.clips(self._clips, self.look, d, log)
        return self._clips


def voice_record(d, voiced=False):
    """His Tekken 3 voice table record (exe.voice_lists' index: the program reads a fighter's voices by it, not
    always his moveset id): the definition's TEKKEN3 'voice_record' (his 'fid' when it names none); with his 3DS
    look's voice (voiced: look3ds.voiced) the LOOK_3DS 'voice_record' when it names one (the record that look's
    clips were picked against)."""
    spec = d.TEKKEN3
    record = spec.get('voice_record', spec['fid'])
    if voiced:
        record = (getattr(d, 'LOOK_3DS', None) or {}).get('voice_record', record)
    return record


def open_source(path, d=None):
    """A Source of the Tekken 3 copy at `path` for fighter d (default: the Tekken 3 fighter the importer knows; shared/
    reads a fighter's pictures from it when its pack keeps no copy of them)."""
    from . import disc
    if d is None:
        d = next(definition(n) for n in CHARACTERS if game_of(definition(n)) == 'tekken3')
    return Source(disc.open_copy(path), d)


# ------------------------------------------------------------------------------------------------ the fighter
class Fighter:
    """A Tekken 3 fighter's files for definition d from the copy t3: his costumes' models and textures
    (models[k], vrams[k]: model3.Model, model3.Vram per costume slot), his animations (anim3.Animations: his moveset's
    and the common file's) and the program's constants (anim3 / model3)."""

    def __init__(self, t3, d):
        from . import anim3, bns, model3
        spec = d.TEKKEN3
        self.ac, self.mc = anim3.Constants.from_exe(t3.exe), model3.Constants.from_exe(t3.exe)
        self.models, self.vrams = [], []
        for slot in spec['slots']:
            self.models.append(model3.Model(t3.bns(bns.slot_entry(slot, 'model')), self.mc))
            textures = bns.item(t3.bns(bns.slot_entry(slot, 'container')), 0)
            if textures is None:
                raise InputError('Tekken 3\'s costume slot %d has no textures: %s' % (slot, t3.title()))
            self.vrams.append(model3.Vram(model3.tims(textures), self.mc))
        self.animations = anim3.Animations(anim3.records(t3.bns(bns.MOVESET_COPIES + spec['fid']), self.ac),
                                           anim3.records(t3.bns(bns.COMMON_MOVES), self.ac))


def templates_of(archives, d):
    """The definition's material templates (convert/model.py load_templates), a (pack key, member) source as that
    pack member's key."""
    named = {kind: ((member_key(*src) if isinstance(src, tuple) else src), mesh, poly)
             for kind, (src, mesh, poly) in d.TEMPLATES.items()}
    return cmodel.load_templates(archives, named, d.TEMPLATE_TEXTURES)


def fitted_point(f, model, animations, constants, part, near=FIT_NEAR, levels=None):
    """Where Tekken 3 hits with hit part `part` (a place past his model's joints the program bakes into the moves'
    hit shapes: moves3 DFile.hit_points), as a point rigid to one of his model's slots: every baked point of his own
    moves whose only such part is `part`, farther than `near` mm from each slot at its frame (the move's frame n is
    its clip's frame n - 1, the model turned half round), put in each slot's frame; the slot whose offsets agree best
    (the smallest median distance from their median) carries it at their median.
    f: moves3.Fighter; model: model3.Model; animations: anim3.Animations; constants: anim3.Constants; levels: the
    hit types counted (default: every attack). -> (slot, offset (game space, 3), spread, points) or None."""
    from . import moves3
    levels = levels or (moves3.HIGH, moves3.MID, moves3.LOW, moves3.SPECIAL_MID, moves3.UNBLOCKABLE)
    rest = model.rest_rotations()
    sp = model.scale_percent / 100.0
    turned = np.array([-1.0, 1.0, -1.0])
    found = []
    for i, m in enumerate(f.own.moves):
        ref = moves3.Ref(False, i)
        if m.hit_type not in levels or not m.first_active:
            continue
        if sorted({p for p in f.hit_parts(ref) if p >= POINT_PARTS}) != [part]:
            continue
        frames = f.hit_points(ref)
        if not frames:
            continue
        an = animations[f.anim_ref(ref)]
        for n, pts in enumerate(frames):
            pose = an.local(min(max(m.first_active + n - 1, 0), max(an.frames, 1) - 1), constants)
            local = dict(pose.local)
            local.update(rest)
            world = model.fk(local, root=(np.eye(3), np.asarray(pose.root, np.float64) * sp))
            for p in pts:
                q = np.asarray(p, np.float64) * turned
                if min(np.linalg.norm(t - q) for _, t in world.values()) > near:
                    found.append((q, world))
    if not found:
        return None
    best = None
    for slot in found[0][1]:
        offsets = np.array([w[slot][0].T @ (q - w[slot][1]) for q, w in found])
        middle = np.median(offsets, 0)
        spread = float(np.median(np.linalg.norm(offsets - middle, axis=1)))
        if best is None or spread < best[2]:
            best = (slot, middle, spread, len(found))
    return best


def fitted_points(t3, fighter, d, log=print):
    """The definition's TEKKEN3['fit'] {point slot: hit part}: each slot where his own Tekken 3 moves hit with that part
    (fitted_point on his costume 1 model) -> {point slot: (model slot, offset)} for points()."""
    from . import bns, moves3
    fits = d.TEKKEN3.get('fit') or {}
    if not fits:
        return {}
    f = moves3.Fighter(moves3.DFile(t3.bns(bns.MOVESET_COPIES + d.TEKKEN3['fid'])),
                       moves3.DFile(t3.bns(bns.COMMON_MOVES)), t3.exe, d.TEKKEN3['cell'], fighter.animations)
    out = {}
    for s, part in sorted(fits.items()):
        r = fitted_point(f, fighter.models[0], fighter.animations, fighter.ac, part)
        if r is None:
            log('hit point slot %d: no baked points of part %d to fit it to (kept)' % (s, part))
            continue
        slot, offset, spread, n = r
        out[s] = (slot, offset)
        log('hit point slot %d: fitted to %d Tekken 3 points of part %d on model slot %d (spread %.0f mm)'
            % (s, n, part, slot, spread))
    return out


def points(skel, tp, model, d, log=print, fitted=None):
    """His skeleton (bone dict) with his still hit points (the definition's TEKKEN3['points']: {name: (parent bone,
    slots)}): slots 0 and 3 at the tail's tip as he stands (tp: skeleton3's T-pose: its tail nodes), slot 1 at the
    front of his snout (the middle of the head's frontmost corners), slot 2 TEKKEN3['breath_reach'] mm of TTT2's
    world ahead of it. fitted: {point slot: (model slot, offset in its frame)} (fitted_point's) puts a slot where
    Tekken 3 hits with it instead (in the T-pose: the model slot's place and turn; slot 2 then ahead of slot 1's).
    -> (skeleton, [still bone numbers and their points' numbers] for the spring file, {slot: position})."""
    from . import body3, model3, skeleton3
    world = bone.world_matrices(skel)
    scale = float(skel['scale'])
    head = [p for p in body3.bind_polys(model, tp) if p.slot == skeleton3.HEAD]
    if not head:
        raise ValueError('the model has no head part (slot %d)' % skeleton3.HEAD)
    corners = np.concatenate([np.asarray(p.pos, np.float64) @ model3.AXES.T for p in head])
    depth = corners[:, 2].max() - corners[:, 2].min()
    front = corners[corners[:, 2] >= corners[:, 2].max() - FRONT_BAND * depth].mean(0)    # (both sides alike)
    tip = np.asarray(tp.tail[-1], np.float64)
    reach = float(d.TEKKEN3.get('breath_reach', 0)) / scale
    at = {0: tip, 3: tip, 1: front}
    for s, (slot, offset) in (fitted or {}).items():
        r, t = tp.world[slot]
        at[s] = model3.AXES @ (np.asarray(t, np.float64) + np.asarray(r, np.float64) @ np.asarray(offset, np.float64))
        log('hit point slot %d: where Tekken 3 hits with it, (%s) in the T-pose (the snout front: %s)' % (
            s, ', '.join('%.0f' % v for v in at[s]), ', '.join('%.0f' % v for v in front)))
    at[2] = at[1] + np.array([0.0, 0.0, reach])
    numbers = []
    for name, (parent, slots) in d.TEKKEN3['points'].items():
        up = weapons.parent_index(skel, parent)
        skel, _, number, used = weapons.append_tekken8(
            skel, dict(bone=name, parent=parent), world[up],
            [(POINT_CODE + s, s, at[s]) for s in slots])
        numbers += [number] + used
        world = bone.world_matrices(skel)
    log('hit points: tail tip (%s), snout front (%s), breath %.0f mm ahead (pack units, scale %.4f)' % (
        ', '.join('%.0f' % v for v in tip), ', '.join('%.0f' % v for v in front), reach * scale, scale))
    return skel, numbers, at


def spring_file(archives, d, skel, numbers):
    """The fighter's .mop: the donor's springs re-tuned for his tail (skeleton3.springs) with still entries for the
    hit points' bones (numbers), copied from the spring template's (convert/chains.py)."""
    from . import skeleton3
    donor_mop = archives.read_name(d.DONOR + '.mop')
    donor_bon = bone.read(archives.read_name(d.DONOR + '.bon'))
    template = archives.read_name(tiger.SPRING_TEMPLATE[0] + '.mop')
    mop = skeleton3.springs(donor_mop, donor_bon, skel)
    return chains.spring_file(mop, template, numbers, template=tiger.SPRING_TEMPLATE[1], links=False)


# ------------------------------------------------------------------------------------------------ the renders
def render(model, vram, local=None, root=None, height=RENDER_HEIGHT, turn=RENDER_TURN):
    """A picture of the model (model3.Model, posed by local {slot: 3x3} and root (R, T): its fk's) textured from vram
    (model3.Vram), on a transparent background: an (H, W, 4) uint8 array, lit from the front, seen from the front a
    little turned (orthographic). Colour 0 of a texture (the PlayStation's transparent texel) is left out."""
    from . import model3
    polys = model.build(model.fk(local, root))
    c, s = np.cos(turn), np.sin(turn)
    view = np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]]) @ model3.AXES
    tris = []
    for p in polys:
        pos = np.asarray(p.pos, np.float64) @ view.T
        nrm = np.asarray(p.nrm, np.float64) @ view.T
        for tri in model3.corners(p):
            idx = list(tri)
            tris.append((pos[idx], nrm[idx], np.asarray(p.uv, np.float64)[idx], (p.tpage, p.clut)))
    if not tris:
        return np.zeros((1, 1, 4), np.uint8)
    every = np.concatenate([t[0] for t in tris])
    lo, hi = every.min(0), every.max(0)
    k = (height - 8) / max(hi[1] - lo[1], 1e-6)
    W, H = int(np.ceil((hi[0] - lo[0]) * k)) + 8, height
    img = np.zeros((H, W, 4), np.float64)
    depth = np.full((H, W), -np.inf)
    light = np.array([0.3, 0.5, 0.8])
    light /= np.linalg.norm(light)
    pages = {}
    for pos, nrm, uv, page in tris:
        if page not in pages:
            pages[page] = vram.page(*page)
        tex = pages[page]
        sx = (pos[:, 0] - lo[0]) * k + 4
        sy = (hi[1] - pos[:, 1]) * k + 4
        x0, x1 = max(int(np.floor(sx.min())), 0), min(int(np.ceil(sx.max())), W - 1)
        y0, y1 = max(int(np.floor(sy.min())), 0), min(int(np.ceil(sy.max())), H - 1)
        if x0 > x1 or y0 > y1:
            continue
        den = (sy[1] - sy[2]) * (sx[0] - sx[2]) + (sx[2] - sx[1]) * (sy[0] - sy[2])
        if abs(den) < 1e-9:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        w0 = ((sy[1] - sy[2]) * (gx - sx[2]) + (sx[2] - sx[1]) * (gy - sy[2])) / den
        w1 = ((sy[2] - sy[0]) * (gx - sx[2]) + (sx[0] - sx[2]) * (gy - sy[2])) / den
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not inside.any():
            continue
        ys, xs = np.nonzero(inside)
        ww = np.stack([w0[inside], w1[inside], w2[inside]], 1)
        z = ww @ pos[:, 2]
        near = z > depth[y0 + ys, x0 + xs]
        if not near.any():
            continue
        ys, xs, ww, z = ys[near], xs[near], ww[near], z[near]
        t = ww @ uv
        u = np.clip(np.floor(t[:, 0]).astype(int), 0, tex.shape[1] - 1)
        v = np.clip(np.floor(t[:, 1]).astype(int), 0, tex.shape[0] - 1)
        colour = tex[v, u].astype(np.float64)
        keep = colour[:, 3] > 0
        if not keep.any():
            continue
        ys, xs, ww, z, colour = ys[keep], xs[keep], ww[keep], z[keep], colour[keep]
        n = ww @ nrm
        if not np.abs(nrm).sum():
            face = np.cross(pos[1] - pos[0], pos[2] - pos[0])
            n = np.tile(face / max(np.linalg.norm(face), 1e-9), (len(ww), 1))
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
        shade = 0.55 + 0.45 * np.abs(n @ light)
        depth[y0 + ys, x0 + xs] = z
        img[y0 + ys, x0 + xs, :3] = colour[:, :3] * shade[:, None]
        img[y0 + ys, x0 + xs, 3] = 255.0
    return np.clip(img, 0, 255).astype(np.uint8)


def chooser_size(archives, rpx):
    """(w, h) of the costume chooser's pictures (the title's first one: art.costume_previews makes his like it)."""
    for sid in range(art.SELECT_IDS):
        key = rpx.u32(art.COSTUME_PREVIEWS + 4 * sid)
        if archives.has(key):
            texture = nut.read(archives.read(key))['textures'][0]
            return texture['w'], texture['h']
    return None


def fit_chooser(img, room, margin=CHOOSER_MARGIN):
    """A render (H, W, 4 uint8, transparent background) made so that art.costume_previews shows all of him in a
    chooser picture of size room (w, h): it scales the fighter (cut to his opaque pixels, art.cut_out) to
    art.COSTUME_HEIGHT of h whatever his width, and he is about as wide as tall. So the cut is made as tall as his
    width needs: a pixel of alpha art.CUT_ALPHA (black, 3%: nothing to see once scaled down) that far above him,
    rows added on top when the render has not got them; his feet stay on the chooser's floor."""
    if room is None:
        return img
    ys, xs = np.nonzero(img[..., 3] >= art.CUT_ALPHA)
    if not len(ys):
        return img
    w, h = room
    fw, fh = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
    need = int(np.ceil(fw * art.COSTUME_HEIGHT * h / max(w - 2 * margin, 1)))
    if need <= fh:
        return img
    top = ys.min() - (need - fh)
    out = np.concatenate([np.zeros((max(0, -top),) + img.shape[1:], img.dtype), img], 0)
    out[max(0, top), (xs.min() + xs.max()) // 2] = (0, 0, 0, art.CUT_ALPHA)
    return out


def costume_renders(fighter, log=print, room=None):
    """{'costume<n>': render} of each costume in RENDER_ANIMATION's first frame, for pictures3; room:
    the chooser's picture size (chooser_size), the renders fitted to it (fit_chooser)."""
    from . import anim3
    out = {}
    pose = None
    try:
        pose = fighter.animations[anim3.AnimRef.from_key(RENDER_ANIMATION)].local(0, fighter.ac)
    except (KeyError, IndexError, ValueError) as error:
        log('WARNING: no pose for the costume pictures (%s): they show the model as it is bound' % error)
    for n, (model, vram) in enumerate(zip(fighter.models, fighter.vrams)):
        local, root = None, None
        if pose is not None:
            local = dict(pose.local)
            local.update(model.rest_rotations())
            root = (np.eye(3), np.zeros(3))
        out['costume%d' % (n + 1)] = fit_chooser(render(model, vram, local, root), room)
    return out


# ------------------------------------------------------------------------------------------------ the breath
def breath(c, archives, ttt2, d, frames_of=None, log=print):
    """His breath moves (the moves whose hit parts name TEKKEN3['breath_part']): they hit along the line from his
    snout (point slot 1) to the breath's reach (slot 2), and the beam of the definition's TEKKEN3['breath_look'] (a
    TTT2 fighter's code, motion row and move) is drawn from their first active frame for TEKKEN3['breath_frames']
    frames (at most to the end of the move's clip: frames_of(move index), None: not known): that move's beam rows
    (its kind, its beam record copied with its extras) on his move. c: the run Graft3; ttt2: {motion row:
    motbin.read}. Also his moves' flashes (effects3.flashes: his unblockables' start-up, Tekken 3's own).
    -> ({pack file: bytes}, {effect id: [(bare name, bone)]} for the item database): the beam's look."""
    from . import effects3
    look = d.TEKKEN3.get('breath_look')
    part = d.TEKKEN3.get('breath_part')
    moves = [(ref, i) for ref, i in sorted(c.moves().items(), key=lambda kv: kv[1])
             if part is not None and part in (c.f.hit_parts(ref) or ())]
    head, reach = POINT_CODE + 1, POINT_CODE + 2
    for _, i in moves:
        c.T['moves'][i]['hitbox'] = bytes([reach, head, 0, 0])
    log('breath: %d moves hit from his snout to the breath\'s reach (%s)' % (
        len(moves), ', '.join(str(ref) for ref, _ in moves)))
    # his unblockables' start-up look (effects3.flashes: TTT2's own unblockables flash the fighter's effect)
    from . import moves3
    effects3.flashes(c, moves3.UNBLOCKABLE, d.TEKKEN3['points'], log=log)
    files, named = _breath_beam(c, archives, ttt2, d, look, moves, frames_of, log)
    # his gas (effects3.gas: a TTT2 fighter's gas cloud blown from his body)
    gas_files, gas_named = effects3.gas(c, archives, d, log=log)
    for path, data in gas_files.items():
        if files.get(path, data) != data:
            log('WARNING: %s is both the breath\'s and the gas\'s, different: the gas\'s kept' % path)
    files.update(gas_files)
    named.update(gas_named)
    return files, named


def _breath_beam(c, archives, ttt2, d, look, moves, frames_of, log):
    """breath()'s beam on his breath moves -> ({pack file: bytes}, {effect id: [(bare name, bone)]})."""
    from . import effects3
    if not look or not moves:
        return {}, {}
    code, row = look[:2]
    other = ttt2.get(row) or motbin.read(archives.entry('data006', row))
    if len(look) > 2:
        j = next((k for k in range(len(other.tables['moves'])) if other.move_name(k) == look[2]), None)
    else:
        j = standing_beam(other)
    name = '-' if j is None else other.move_name(j)
    rows = [] if j is None else [dict(p) for p in tagsystem.props(other.tables, other.tables['moves'][j]['extraprops'])]
    kind = next((p['value'] for p in rows if p['id'] == BEAM_KIND), None)
    record = next((p['value'] for p in rows if p['id'] == BEAM_RECORD), None)
    if kind is None or record is None:
        log('WARNING: %s\'s %s has no beam: his breath is not drawn' % (code, name))
        return {}, {}
    pb = dict(other.tables['pushbacks'][record])
    extras = [dict(e) for e in other.tables['pushback_extras'][pb['extradata']:pb['extradata'] + pb['loops']]]
    pb['extradata'] = len(c.T['pushback_extras'])
    c.T['pushback_extras'] += extras
    if len(c.T['pushback_extras']) % 2:
        c.T['pushback_extras'].append({'value': 0})
    mine = len(c.T['pushbacks'])
    c.T['pushbacks'].append(pb)
    for _, i in moves:
        move = c.T['moves'][i]
        props = [dict(p) for p in tagsystem.props(c.T, move['extraprops'])] if move['extraprops'] is not None else []
        props = [p for p in props if p['id'] or p['frame']]
        first = move['first_active'] or 1
        last = max(move['last_active'] or first, first + int(d.TEKKEN3.get('breath_frames', 0)))
        length = frames_of(i) if frames_of else None
        if length:
            last = max(first, min(last, length - 1))
        props += [dict(frame=first, id=BEAM_KIND, value=kind), dict(frame=first, id=BEAM_RECORD, value=mine),
                  dict(frame=last, id=BEAM_END, value=0)]
        move['extraprops'] = tagsystem.write(c.T, 'extra_move_properties', props + [dict(frame=0, id=0, value=0)])
    # the beam's effect and the look fighter's other effects (a fire beam draws its fire along the line and on the
    # man it burns with that fighter's fire effects: without them only the beam's hit shows)
    looks = effects3.look_effects(archives, code)
    looks[BEAM_EFFECT] = [(BEAM_LOOK % code, None)]
    files, named, _ = fx.copy_files(archives, d.DONOR, [], looks, models=True)
    if BEAM_EFFECT not in named:
        log('WARNING: the game has no %s: his breath is not drawn' % (BEAM_LOOK % code))
        return {}, {}
    log('breath drawn with %s\'s beam (%s: kind %d, record %d with %d extras; effect ids %s, %d files)' % (
        code, name, kind, record, len(extras), ', '.join(str(k) for k in sorted(named)), len(files)))
    return files, named


def standing_beam(other):
    """The move of a TTT2 moveset (motbin.read) whose beam the breath borrows: a move with beam rows (BEAM_KIND and
    BEAM_RECORD) that hits (a first active frame) and whose beam record does not carry the fighter along (duration
    0: a breath from where he stands, not a beam flown with); else the first beam move that hits; or None."""
    found = []
    for k, mv in enumerate(other.tables['moves']):
        if mv.get('extraprops') is None or not mv.get('first_active'):
            continue
        rows = {p['id']: p['value'] for p in tagsystem.props(other.tables, mv['extraprops'])}
        if BEAM_KIND in rows and BEAM_RECORD in rows:
            record = other.tables['pushbacks'][rows[BEAM_RECORD]]
            found.append((record['duration'] != 0, k))
    return min(found)[1] if found else None


def clip_frames(c, fighter):
    """frames_of(move index) -> the frame count of the clip the move of the run Graft3 c plays (his own: an anim_keys
    key's animation), or None (the donor's, or a pose part)."""
    from . import anim3, motion3

    def frames_of(i):
        k = c.T['moves'][i]['anim'] - moveset3_anim_base(c)
        if not 0 <= k < len(c.anim_keys) or isinstance(c.anim_keys[k], tuple):
            return None
        try:
            # (a move with travel plays its own clip of the animation: 'key@travel', motion3.velocity_key)
            return fighter.animations[anim3.AnimRef.from_key(motion3.split_key(c.anim_keys[k])[0])].frames
        except (KeyError, IndexError, ValueError):
            return None
    return frames_of


def moveset3_anim_base(c):
    """The TTT2 animation id of the first of his clips in the run Graft3 c's pack (moveset3: 0x4000 | the donor
    pack's count + k)."""
    from . import moveset3
    return moveset3.ANIM_PACK | c.pack0_count


# ------------------------------------------------------------------------------------------------ command list
def command_list(c, d, names, moves, log=print):
    """His command list (MVLT bytes) from the converted moveset (moves: its bytes; c: the Graft3 that made it): the
    definition's COMMANDS (Tekken 3 move keys with the number of his list's entry whose name they show, or titles)
    named from his own list on the disc (names: names3.MoveList), walked through its rows; or None."""
    from .moves3 import Ref
    if not getattr(d, 'COMMANDS', None):
        return None
    texts = {i: text for i, text, _ in names.names()}
    index = c.moves()
    commands = []
    for x in d.COMMANDS:
        if isinstance(x, str):
            commands.append(x)
            continue
        key, entry = x[0], x[1]
        if entry not in texts:
            log('command list: his list has no entry %d (for %s): left out' % (entry, key))
            continue
        commands.append((key, texts[entry]) + tuple(x[2:]))

    def index_of(key):
        ref = Ref(key[0] == 'c', int(key[1:]))
        return index.get(ref)
    m = motbin.read(moves)
    entries = movelist_rows.entries_of(commands, index_of, log=log)
    # (the bound icon on the entries reaching a move of MOVESET['bounds'], as every added fighter's list has)
    from ..convert import move_overrides
    return movelist_rows.convert(m.tables, m.aliases, entries, log=log, bounds=move_overrides.command_bounds(c))


# ------------------------------------------------------------------------------------------------ the pack
def body_values(size):
    """The definition's BODY as character.ini's numbers: S (a number) or (S, H) (his size and his height, each 0.25 ..
    4: title/giant_body.cpp) -> the tuple to write, or None (a man's, a giant's size alone (pack.character_ini
    writes it) or not such a value)."""
    values = tuple(size) if isinstance(size, (tuple, list)) else (size,)
    if not 1 <= len(values) <= 2 or any(type(v) not in (int, float) or not 0.25 <= v <= 4 for v in values):
        return None
    if values[0] > 1 or all(v == 1 for v in values) or (len(values) == 1 and values[0] == 1):
        return None
    return values


def with_body(target, d, exe=None):
    """Adds the definition's BODY to the pack's character.ini when it is below a man's (pack.character_ini writes a
    giant's only): `body = S` or `body = S H` (body_values); BODY 'tekken3' = Tekken 3's own rules for him
    (title/giant_body.cpp): `small = 1` (highs pass over him on his feet) and, with the player's EXE (exe: exe.Exe),
    `hurt` = his 14 hurt cylinders against a man's, each his radius over the one most select-grid cells share
    (the radii table: a pointer per cell to 14 s16, EXE 0x8003F02C; the title keeps its own 14 in the same order).
    The file is replaced whole."""
    body = getattr(d, 'BODY', None)
    if body == 'tekken3':
        add = ['small = 1\n']
        try:
            table, cells, count = 0x80096FB8, 22, 14
            rows = exe.array('I', table, cells) if exe is not None else []
            man = max(set(rows), key=rows.count) if rows else None
            his, theirs = (exe.array('h', rows[d.TEKKEN3['cell']], count), exe.array('h', man, count)) if rows else ((), ())
            if len(his) == count and all(r > 0 for r in his + theirs):
                add.append('hurt = %s\n' % ' '.join('%.3g' % (a / b) for a, b in zip(his, theirs)))
        except (ValueError, IndexError, KeyError):
            pass
        key = 'small ='
    else:
        values = body_values(body)
        if values is None:
            return
        add, key = ['body = %s\n' % ' '.join('%g' % v for v in values)], 'body ='
    path = os.path.join(target, 'character.ini')
    with open(path, encoding='utf-8') as f:
        text = f.read()
    if key in text:
        return
    lines = text.splitlines(True)
    at = next((n for n, line in enumerate(lines) if line.startswith('outfits =')), len(lines))
    lines[at:at] = add
    part = path + '.part'
    with open(part, 'w', encoding='utf-8', newline='') as f:
        f.write(''.join(lines))
    os.replace(part, path)


def outfit_files(source, archives, rpx, d, slot, bodies, bon, mop, xml, log=print):
    """His costumes as the chooser's outfits (the definition's OUTFITS, one per costume): {pack file: bytes} with each
    outfit's complete body (its .nud/.nut with its own texture ids, the skeleton, springs and item database) and the
    chooser's pictures (art/costumes.nut, one per outfit, from the costume renders). bodies: [(nud, nut)]."""
    files, previews = {}, []
    for i, (code, (mesh, textures)) in enumerate(zip(d.OUTFITS, bodies)):
        mesh, textures = outfits.relocate(mesh, textures,
                                          0x10500000 + (slot * outfits.TEXTURE_STRIDE + i) * 0x1000)
        files.update({code + '.nud': mesh, code + '.nut': textures, code + '.bon': bon, code + '.xml': xml,
                      code + '.mop': mop})
        look = types.SimpleNamespace(**{k: v for k, v in vars(d).items() if k.isupper()})
        look.ART = dict(d.ART, costume='costume%d' % (i + 1))
        picture = art.costume_previews(source, archives, rpx, look, slot)
        if picture is None:
            raise ValueError('no costume chooser picture of costume %d' % (i + 1))
        texture = nut.read(picture)['textures'][0]
        texture['gidx'] += 128 + slot * outfits.TEXTURE_STRIDE + i
        texture.pop('ext', None)
        previews.append(texture)
    files[art.COSTUME_FILE] = nut.write(previews)
    log('%d outfits (%s): his Tekken 3 costumes, each a complete body, with the chooser\'s pictures'
        % (len(previews), ' '.join(d.OUTFITS)))
    return files


def phases_of(look3ds, progress):
    """The importer.Phases of his import (about the seconds each part takes: his clips most, then his model, his voice
    banks, his moveset; the 3DS look's image read when given)."""
    from .. import importer
    return importer.Phases(progress, [('reading', 'reading', 1)] + ([('look', 'reading', 1)] if look3ds else []) + [
        ('model', 'model', 8), ('pictures', 'pictures', 6), ('voice', 'voice', 1), ('moveset', 'moves', 6),
        ('banks', 'voice', 7), ('clips', 'moves', 22), ('effects', 'moves', 1), ('outfits', 'outfits', 1),
        ('writing', 'writing', 1)])


def run(name, path, game, out=None, log=print, make_shared=True, tekken7=None, tekken8=None, files=None, look3ds=None,
        progress=None):
    """Imports Tekken 3 fighter `name` from the copy at `path` (the disc image the player gave) -> the pack's folder.
    make_shared: also remake what the packs share (shared/; tekken7 / tekken8 / files: the other games, for packs
    that keep no copy of their pictures, as importer.make_shared takes them). look3ds: the player's 3DS game image
    for his other look (tekken3/look3ds.py; None, or a file that is not the one known: his Tekken 3 look).
    progress(done, total, part[, at, of]): how far it is, as it goes (importer.Phases), or None."""
    from .. import importer
    from . import body3, disc, motion3, moveset3, names3, skeleton3
    d = definition(name)
    path = sources.tekken3_copy(path)
    game = importer.ttt2_folder(game)
    out = pack.output_folder(out)
    step = _steps(log)
    phases = phases_of(look3ds, progress)

    def sub(s):
        log('         ' + s.strip())

    phases('reading')
    step('reading Tekken 3 (%s) and Tekken Tag Tournament 2 (%s)' % (path, game))
    t3 = disc.open_copy(path)
    try:
        sub(t3.title())
        archives = importer._archives(game)
        if not archives.has(key_of(d.DONOR + '.xml')):
            raise InputError('%s has no %s files: is it the Wii U game\'s folder?' % (game, d.DONOR))
        slot = pack.choose_slot(out, d.CODE)
        if slot is None:
            raise InputError('the game has room for %d added fighters and %s holds them already: delete one\'s '
                             'folder first' % (pack.MAX_FIGHTERS, out))
        pack.target_of(out, d)          # (where the pack goes can take it: checked before the converting)
        place = pack.place(slot)
        rpx = importer._rpx(game)
        if any(p['code'] == d.CODE and not p['current'] for p in pack.installed(out)):
            step('%s\'s pack in %s was made by an older importer: it is replaced whole (place %d kept)'
                 % (d.NAME, out, slot))
        source = Source(t3, d)
        look = None
        if look3ds:
            from . import look3ds as looks
            phases('look')
            step('3DS look: %s\'s model, textures and voice from %s' % (d.NAME, look3ds))
            look = source.look = looks.open_look(look3ds, d, log=sub)
            if look is not None:
                from . import art3ds
                source.art = art3ds.open_art(look3ds, d, log=sub)

        phases('model')
        step('model: %s (place %d), both Tekken 3 costumes' % (d.NAME, slot))
        fighter = Fighter(t3, d)
        donor_bon = bone.read(archives.read_name(d.DONOR + '.bon'))
        skel, tp = skeleton3.build(fighter.models[0], donor_bon)
        skel, numbers, _ = points(skel, tp, fighter.models[0], d, log=sub, fitted=fitted_points(t3, fighter, d, sub))
        from . import face3
        skel = face3.reroot(skel, skeleton3.SLOT_BONE[skeleton3.HEAD])     # (his face moves with his head)
        bon = bone.write(skel)
        mop = spring_file(archives, d, skel, numbers)
        templates = templates_of(archives, d)
        first = cmodel.GIDX_BASE + cmodel.SLOT_GIDX * slot
        bodies, made = [], None
        if look is not None:
            from . import gloves3, shell3
            gloves = gloves3.find(archives, d.LOOK_3DS.get('gloves'), log=sub)
            shell = shell3.find(archives, d.LOOK_3DS.get('shell'), log=sub)
            bodies, made = looks.bodies(look, fighter, skel, tp, templates, d.CODE, first, log=sub, gloves=gloves,
                                        shell=shell)
        face_rig = made.rebound.face if made is not None else face3.tekken3_rig(
            fighter.models, tp, skel, palettes=[face3.closed_eye_palette(v) for v in fighter.vrams], log=sub)
        for n, (model, vram) in enumerate(zip(fighter.models, fighter.vrams) if made is None else ()):
            mesh, textures, info = body3.convert(model, vram, skel, tp, templates, code=d.CODE,
                                                 first=first + n * body3.COSTUME_GIDX, log=sub,
                                                 face_weights=face_rig.weights[n],
                                                 face_layer=getattr(face_rig, 'layers', [None] * (n + 1))[n])
            bodies.append((mesh, textures))
            sub('costume %d: %s' % (n + 1, info))
        nud_bytes, nut_bytes = bodies[0]
        donor_xml = archives.read_name(d.DONOR + '.xml')
        effect_files, _, _ = fx.copy_files(archives, d.DONOR, itemdb.effect_names(donor_xml), {}, log=sub)

        phases('pictures')
        step('pictures: %s\'s %s for the loading and VS screens, renders of his model for the costume chooser'
             % (d.NAME, 'Tekken 3 portrait and name' if source.art is None else '3DS portrait and Tekken 3 name'))
        if made is not None:
            source.renders.update(looks.costume_renders(made, fighter, tp, room=chooser_size(archives, rpx), log=sub))
        else:
            source.renders.update(costume_renders(fighter, log=sub, room=chooser_size(archives, rpx)))
        pictures = art.pack_files(source, archives, rpx, d, slot, log=sub)

        phases('voice')
        step('voice: %s\'s Tekken 3 voice (his sound banks are made after his moveset: its cut voices)' % d.NAME)
        try:
            clips = source.clips(d, sub)
            if ('name', None) not in clips.kinds:      # his name call: joined from TTT2's (convert/namecall.py)
                made = namecall.made_call(d, archives)
                if made is not None:
                    clips.kinds[('name', None)] = [made]
                    sub('name call: joined from TTT2\'s calls %s' % ' and '.join(
                        code for code, _ in (d.NAME_CALL_JOIN['start'], d.NAME_CALL_JOIN['end'])))
            vlist = voice.voice_list(rpx, d.DONOR)
            donor_banks = {w: archives.raw(key_of('%s_%s.nus3bank' % (w, d.DONOR)))
                           for w in ('se_Chr', 'se_Dwi', 'rm_Dst', 'rm_Dwi')}
        except KeyError as error:
            raise InputError('%s has no %s voice files (%s): is it the Wii U game\'s folder?' % (game, d.DONOR, error))

        phases('moveset')
        step('moveset: %s\'s Tekken 3 moveset grafted onto %s\'s (motion row %d; rules learnt from the fighters both '
             'games have)' % (d.NAME, d.DONOR, place['row']))
        rows = set(moveset3.PAIRS.values()) | {d.DONOR_ROW, 13, d.TEKKEN3['breath_look'][1]}
        ttt2 = {row: motbin.read(archives.entry('data006', row)) for row in range(58)}
        tag_states = tagsystem.TagStates([ttt2[row] for row in range(58)])
        ttt2 = {row: ttt2[row] for row in sorted(rows)}
        voiced = look is not None and looks.voiced(look, d)            # (the 3DS look's own shouts: its moveset's)
        c = moveset3.converter(t3, ttt2, archives.entry('data005', d.DONOR_ROW), d, place['row'],
                               d.TEKKEN3['cell'], fighter.animations, tag_states=tag_states,
                               voice_record=voice_record(d, voiced), log=sub)
        c.look_voice = voiced
        c.voice_clips = None if c.look_voice else clips                 # (Tekken 3's one voice channel: cut copies)
        c.face = face3.Timelines(c.f, face3.pack_face_count(archives.entry('data005', d.DONOR_ROW)),
                                 wins=face3.win_refs(c.f, [c.f.target(g) for g in moveset3.WINS]), victims=c.victims,
                                 length=lambda ref: fighter.animations[c.f.anim_ref(ref)].frames)
        c.run()
        beams, named = breath(c, archives, ttt2, d, frames_of=clip_frames(c, fighter), log=sub)
        phases('banks')
        step('voice banks: %s\'s voice in %s\'s sound banks' % (d.NAME, d.DONOR))
        if c.voice_cuts:
            from . import voice3
            said = voice3.Cut(clips, sorted(c.voice_cuts, key=c.voice_cuts.get), d.CODE)
            sub('%d cut copies of his clips (each cut where his next voice starts), after his %d shouts (Tekken 3\'s '
                'one voice channel: moveset3 one_voice)' % (len(c.voice_cuts), said.shouts_listed))
        else:
            said = clips
        # (the clips the donor's poses stream: no subtitles of his own to show for them, Tekken 3 has no text)
        banks, lines, wins, voice_extra, sound_extra, _streams = voice.build(said, donor_banks, d.CODE, vlist, slot)
        merged, chr_tones = voice.merge(banks.pop('se_Chr_%s.nus3bank' % d.CODE),
                                        banks.pop('se_Dwi_%s.nus3bank' % d.CODE))
        banks['se_Chr_%s.nus3bank' % d.CODE] = merged
        lines.append('se_Chr_%s: with se_Dwi_%s\'s tones after its %d (one bank in a match), %d KB'
                     % (d.CODE, d.CODE, chr_tones, len(merged) // 1024))
        for line in lines:
            sub(line)
        keys = sorted({k[1] if isinstance(k, tuple) else k for k in c.anim_keys})
        phases('clips')
        step('clips: %d Tekken 3 animations on his pack skeleton' % len(keys))
        conv = motion3.Converter(fighter.models[0], fighter.animations, fighter.ac, skel, tp)
        travel, mixed = motion3.velocities(c.f, c.moves())
        made = motion3.convert(conv, keys, velocities=travel, victims=motion3.anim_keys(c.f, c.victims),
                               progress=lambda i, n: phases('clips', i, n, counted=False))
        sub('travel Tekken 3 gives moves in code: in %d clips of their own (key@travel) and %d plain clips'
            % (len([k for k in keys if motion3.split_key(k)[1] is not None]), len([k for k in keys if k in travel])))
        moves, motions = c.write(lambda key: made[key])
        for line in c.summary():
            sub(line)
        moves, motions = face3.rebuild(moves, motions, face_rig, skel, rpx, c.face, log=sub)

        phases('effects')
        step('effects: %s\'s generic moves\' (%s\'s) and his breath\'s look' % (d.NAME, d.DONOR))
        xml = itemdb.body_only(donor_xml, named or None)
        effect_files = fx.still_named(effect_files, itemdb.effect_files_named(xml))
        effect_files.update(beams)

        step('command list: his own Tekken 3 list\'s names from the disc')
        mvl = None
        try:
            mvl = command_list(c, d, names3.read(t3, d.TEKKEN3['slots'][0], sub), moves, log=sub)
        except (ValueError, KeyError, IndexError, InputError) as error:
            sub('WARNING: the command list could not be made (%s): Practice shows %s\'s' % (error, d.DONOR))
        if mvl is None:
            sub('no command list of %s\'s own: Practice shows %s\'s' % (d.NAME, d.DONOR))

        phases('outfits')
        step('outfits: his two Tekken 3 costumes for the costume chooser')
        outfit_codes = []
        contents = {'.xml': xml, '.nud': nud_bytes, '.nut': nut_bytes, '.bon': bon, '.mop': mop, '.moveset': moves,
                    '.motion': motions}
        contents.update(banks)
        contents.update(pictures)
        contents.update(shared.source_files(source, d, clips))      # (so that shared/ is made again without it)
        contents.update(effect_files)
        if mvl is not None:
            contents['.mvl'] = mvl
        if getattr(d, 'OUTFITS', ()):
            contents.update(outfit_files(source, archives, rpx, d, slot, bodies, bon, mop, xml, log=sub))
            outfit_codes = list(d.OUTFITS)
        phases('writing')
        target = pack.write(out, d, contents, slot, chr_tones=chr_tones, voice_extra=voice_extra,
                            sound_extra=sound_extra, weapons=weapons.of_skeleton(skel), outfits=outfit_codes,
                            subtitle_languages=sources.SUBTITLE_LANGUAGES,   # (Tekken 3 has no subtitles: none missing)
                            look='3ds' if look is not None else 'tekken3')
        with_body(pack.target_of(out, d), d, t3.exe)
        step('wrote %s' % target)

        if make_shared:
            importer._shared(sources.Sources(tekken7, tekken8, files, opened=[source], tekken3=path), archives, rpx,
                             out, log, step)
        return target
    finally:
        t3.close()
