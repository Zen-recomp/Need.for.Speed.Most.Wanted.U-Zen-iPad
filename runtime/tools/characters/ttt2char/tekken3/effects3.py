"""The Tekken 3 fighter's effects in TTT2 (tekken3/importer3.breath calls these): Tekken 3's own effect pictures are
not converted, TTT2's own looks are borrowed from the fighters that have them (convert/effects.py copies the files).

* His breath's look: the beam of a TTT2 fighter's move (importer3.breath) is drawn by the item-database effects of the
  fighter who breathes: the beam effect (BEAM_EFFECT) and, for a fire beam, the fire it puts along its line and on
  the man it burns (other ids of that fighter's database). look_effects gives the pack every effect file the look
  fighter's own folder has but its own flash (id 0, every fighter's own), under the ids its database maps them to.
* His unblockables' look: TTT2 shows its own unblockables coming by the fighter's own effect (item database id 0, the
  donor's in his pack) flashing on parts of his body through the start-up (property FLASH_PROP on a body part, a
  flash every so many frames, hopping over the body: TTT2's own moves do so). flashes gives each of his Tekken 3
  unblockables such rows: from the start to just before the hit, every FLASH_STEP frames, on his chest and the
  parts he hits with, in turn; a move that Tekken 3 flashes itself (T3_FLASHES rows: a spark at a part, hitting or
  not) gets Tekken 3's frames and parts.
* His gas's look: the moves hitting with the definition's TEKKEN3['gas_part'] blow a TTT2 fighter's gas cloud
  (TEKKEN3['gas_look']: that fighter's own effect files but its flash, look_effects) from the body part
  TEKKEN3['gas_at'] on their first active frame (the frame Tekken 3 plays the move's second sound and hits; gas).
  TTT2 draws that fighter's cloud with its beam, from its head; his comes from where the definition says, so it is
  started by a move property (EFFECT_PROP) there, its copied files changed to start by themselves (AUTOSTART: a
  beam's effects wait for the beam) in his level facing frame (convert/particles.LEVEL_MARK: the runtime gives the
  effect his facing, so the cloud drifts ahead of him, at the opponent, however his hips are turned).
"""
import struct

from ..convert import effects as fx, itemdb, tagsystem, weapons
from ..ttt2 import alo, animation, bxml
from ..ttt2.archive import key_of

OWN_FLASH = 0                           # every fighter's own effect (item database id 0: eff_koyuu00)
FLASH_PROP = 0x801d                     # a move property: the fighter's own effect (id 0) on body part `value`
EFFECT_PARTS = 21                       # body parts TTT2 places effects on (its skeleton's first bones)
# when his unblockables flash (our own timing): from frame FLASH_FIRST every FLASH_STEP frames up to FLASH_LEAD
# frames before the first active frame (one flash at least), each on the next of: his chest (CHEST), then the body
# parts his hit box names (a still point: its bone's parent, the definition's TEKKEN3['points'])
FLASH_FIRST, FLASH_STEP, FLASH_LEAD = 1, 10, 4
CHEST = 1                               # MUNE1 (ttt2/animation.py BODY_BONES)
# Tekken 3's own flash: a move property of these types puts a spark at the model part its value names at its frame
# (Tekken 3's property handler, 0x800458B0: type 6 the fighter's own kind of spark, type 7 the opponent's; both
# through 0x80076B58), on the striking part before some moves hit and through some build-ups: his own flash there
T3_FLASH = 6
T3_FLASHES = (T3_FLASH, 7)
EFFECT_PROP = 0x801f                    # a move property: effect id (value & 0xFF) of the item database at body part
                                        # value >> 8
AUTOSTART = (132, 4)                    # effect file root s16: the effect starts by itself (0: it waits for a signal,
                                        # as a beam's do; convert/particles.ROOT_AUTOSTART)


def effect_map(db):
    """{effect id: [(bare name, bone name)]} of a database's character effect Instance (cmn_eff_default)."""
    out = {}
    info = bxml.parse(db)[0]
    for inst in info['children']:
        if dict(inst['attrs']).get('label') != itemdb.EFFECT_INSTANCE:
            continue
        for c in inst['children']:
            if c['tag'] != 'EffectParameters':
                continue
            for p in c['children']:
                a = dict(p['attrs'])
                out.setdefault(int(a.get('id', -1)), []).append((a.get('effect'), a.get('bone')))
    return out


def look_effects(archives, code, skip=(OWN_FLASH,)):
    """The effects TTT2 fighter `code` draws its own moves' looks with: {effect id: [(effect file path, bone or
    None)]} for every id of its database (`<code>.xml`) but `skip` whose file is in its own folder
    (`<code>/alo/<name>.alo`), with the bone its database names (None: the move's body part)."""
    db = archives.read_name('%s.xml' % code)
    out = {}
    for effect_id, entries in effect_map(db).items():
        if effect_id in skip:
            continue
        for name, bone in entries:
            path = '%s/alo/%s.alo' % (code, name)
            if name and '/' not in name and archives.has(key_of(path)):
                out.setdefault(effect_id, []).append((path, None if bone in (None, itemdb.ANY_BONE) else bone))
    return out


def body_part(bone_name):
    """A TTT2 body bone's number (its index in the skeletons' first bones, ttt2/animation.py), or None."""
    channel = bone_name[:-4] if bone_name.endswith('_jnt') else bone_name
    if channel not in animation.BODY_CHANNELS:
        return None
    part = animation.BODY_BONES[animation.BODY_CHANNELS.index(channel)]
    return part if 0 <= part < EFFECT_PARTS else None


def hit_parts(hitbox, points):
    """The body parts a TTT2 hit box (4 location bytes) strikes with, in order, each once: a body part's location is
    its number; a still point's (weapons.POINT_LOCATION + slot) is its bone's parent's (points: the definition's
    TEKKEN3['points'], {bone: (parent, slots)}); others none."""
    out = []
    for code in hitbox:
        part = code if 0 < code < EFFECT_PARTS else None
        for parent, slots in points.values():
            if code in [weapons.POINT_LOCATION + s for s in slots]:
                part = body_part(parent)
        if part is not None and part not in out:
            out.append(part)
    return out


def flash_rows(first_active, parts):
    """The flash rows of an unblockable whose first active frame is `first_active`, hitting with body parts `parts`
    (FLASH_FIRST, FLASH_STEP, FLASH_LEAD; CHEST first)."""
    path = [CHEST] + [p for p in parts if p != CHEST]
    last = max(FLASH_FIRST, (first_active or 0) - FLASH_LEAD)
    return [dict(frame=f, id=FLASH_PROP, value=path[k % len(path)])
            for k, f in enumerate(range(FLASH_FIRST, last + 1, FLASH_STEP))]


def own_flash_rows(t3_rows, points):
    """Tekken 3's own flashes of a move (t3_rows: its property rows (frame, type, value) of T3_FLASHES types, the
    value a model part) as TTT2 flash rows: the part's hit location (moveset3.hit_location), a still point's its
    bone's parent (hit_parts), others his chest."""
    from . import moveset3
    out = []
    for frame, _, value in t3_rows:
        code = moveset3.hit_location(value)
        parts = hit_parts(bytes([code]), points) if code is not None else []
        out.append(dict(frame=max(1, frame), id=FLASH_PROP, value=parts[0] if parts else CHEST))
    return out


def flashes(c, unblockable, points, log=print):
    """Gives his moves their flashes (c: the run Graft3; unblockable: the Tekken 3 hit type) after their own extra
    properties: a move with Tekken 3 flash rows (T3_FLASHES; hitting or not) Tekken 3's own (own_flash_rows), every
    other unblockable that hits TTT2's start-up flashes (flash_rows). -> the number of moves given flashes."""
    done = own = 0
    for ref, i in sorted(c.moves().items(), key=lambda kv: kv[1]):
        move = c.T['moves'][i]
        t3_rows = [p for p in c.f.props(ref) if p[1] in T3_FLASHES]
        if not t3_rows and (c.f.move(ref).hit_type != unblockable or not move['hitlevel'] & 0xFFFF):
            continue
        if t3_rows:
            rows = own_flash_rows(t3_rows, points)
            own += 1
        else:
            rows = flash_rows(move['first_active'], hit_parts(move['hitbox'], points))
        props = [dict(p) for p in tagsystem.props(c.T, move['extraprops'])] if move['extraprops'] is not None else []
        props = [p for p in props if (p['id'] or p['frame']) and p['id'] != FLASH_PROP]
        move['extraprops'] = tagsystem.write(c.T, 'extra_move_properties', props + rows + [dict(frame=0, id=0, value=0)])
        done += 1
    log('flashes: %d moves flash his own effect (%d as Tekken 3 flashes them, the other unblockables through their '
        'start-up)' % (done, own))
    return done


def started_level(data):
    """An effect file (ALO bytes) that starts by itself (AUTOSTART) in the fighter's level facing frame at its body
    part (convert/particles.LEVEL_MARK), else as it was."""
    from ..convert.particles import LEVEL_MARK
    doc = alo.read(data)
    raw = bytearray(doc['root']['raw'])
    struct.pack_into('>h', raw, *AUTOSTART)
    struct.pack_into('>I', raw, *LEVEL_MARK)
    doc['root']['raw'] = bytes(raw)
    return alo.write(doc)


def gas_rows(first_active, part, ids):
    """The rows starting his gas: each effect id at body part `part` on the move's first active frame."""
    return [dict(frame=max(1, first_active or 1), id=EFFECT_PROP, value=part << 8 | k) for k in sorted(ids)]


def gas(c, archives, d, log=print):
    """His gas moves (the moves whose hit parts name TEKKEN3['gas_part']) blow the gas look of TTT2 fighter
    TEKKEN3['gas_look'] (its own effects but its flash: look_effects) from body bone TEKKEN3['gas_at'] on their first
    active frame (gas_rows; c: the run Graft3, its moves' rows written after their others). -> ({pack file: bytes},
    {effect id: [(bare name, bone)]} for the item database): the effect files (started_level) and the ids naming
    them."""
    code, part = d.TEKKEN3.get('gas_look'), d.TEKKEN3.get('gas_part')
    if not code or part is None:
        return {}, {}
    moves = [(ref, i) for ref, i in sorted(c.moves().items(), key=lambda kv: kv[1]) if part in (c.f.hit_parts(ref) or ())]
    bone = body_part(d.TEKKEN3.get('gas_at', ''))
    looks = look_effects(archives, code)
    if not moves or bone is None or not looks:
        log('gas: %d moves, body part %s, %d effects of %s: no gas drawn' % (len(moves), bone, len(looks), code))
        return {}, {}
    files, named, _ = fx.copy_files(archives, d.DONOR, [], looks)
    files = {path: started_level(data) if path.endswith('.alo') else data for path, data in files.items()}
    for _, i in moves:
        move = c.T['moves'][i]
        props = [dict(p) for p in tagsystem.props(c.T, move['extraprops'])] if move['extraprops'] is not None else []
        props = [p for p in props if (p['id'] or p['frame'])]
        rows = gas_rows(move['first_active'], bone, named)
        move['extraprops'] = tagsystem.write(c.T, 'extra_move_properties', props + rows + [dict(frame=0, id=0, value=0)])
    log('gas: %d moves (%s) blow %s\'s effect ids %s (%d files) from body part %d on their first active frame' % (
        len(moves), ', '.join(str(ref) for ref, _ in moves), code, ', '.join(str(k) for k in sorted(named)),
        len(files), bone))
    return files, named
