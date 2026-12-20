"""A Tekken 3 fighter's voice as convert/voice.py's clips (kinds {(category, size): [(name, rate, int16 [channels,
samples])]}, kiai(), damage(), pick()), for voice.build to put into the donor's sound bank layout. Everything is read
from the player's disc image at import time; nothing of it is stored.

Where it is. A fighter costume slot's voice bank is a PlayStation VAB in two pieces: its header (VH) is the slot's
file B (bns.slot_entry(slot, 'voice_header')) and its samples (VB) are part 2 of the slot's container, file C. The
header, little-endian:

    0x00    'pBAV', u32 version, u32 bank id, u32 size of VH + VB, u16, u16 PROGRAMS, u16 TONES, u16 VAGS,
            u8 master volume, u8 master pan, u8, u8, u32
    0x20    128 program records of 16 bytes {u8 tones, u8 volume, u8 priority, u8 mode, u8 pan, ...}
    0x820   PROGRAMS x 16 tone records of 32 bytes: {u8 priority, u8 mode, u8 volume, u8 pan, u8 CENTRE note, u8 SHIFT
            (fine tune, 1/128 semitone), u8 lowest note, u8 highest note, u8 vibrato width, u8 vibrato time,
            u8 portamento width, u8 portamento time, u8 pitch bend min, u8 pitch bend max, u8, u8, u16 ADSR 1,
            u16 ADSR 2, s16 program, s16 VAG (1-based: 0 = no tone here), ...}
    then    256 u16: each VAG's size / 8 (entry 0 unused)
The VB holds the VAGs back to back. A VAG is SPU ADPCM: 16-byte blocks {u8 shift | filter << 4, u8 flags (1 end,
2 repeat, 4 loop start), 14 bytes = 28 four-bit samples, low nibble first}. Each sample: the nibble (signed) << 12
>> shift, plus the filter's prediction (s1 * F0 + s2 * F1 + 32) >> 6 from the last two samples (FILTERS), clamped to
16 bits; shifts above 12 act as 9 and filters above 4 as 0 (the hardware's treatment of reserved values). A VAG ends
with the first block whose end flag is set.

At what rate. The program plays a voice entry w (below) through the sound library's key-on with the note
NOTE_BASE + (w & 0xF) and fine tune 0 (0x800753A4 -> key-on 0x800885C0); the library turns note, fine tune and the
tone's centre and shift into the sound chip's pitch (0x80089444):
    s = (fine + shift) >> 3 (rounded towards zero), a = 1 and s -= 16 when s >= 16, else a = 0
    c = note + 60 - centre + a;  pitch = PITCHES[(c % 12) * 16 + s] shifted left by c / 12 - 5 (or right when that
    is negative; / and % truncate towards zero as in C)
with the library's table of 192 u16 PITCHES (read from the player's program). The chip plays pitch 0x1000 at 44100
samples a second, so a voice's rate is 44100 * pitch / 4096. (The phase-1 estimate from the continuous formula was
0.2 % off: the library quantises the fine tune to sixteenths of a semitone.) The tones' envelopes (ADSR) attack at
once and hold full level: the samples are the sound.

Which clip is what. The program's voice table (exe.voice_lists, by the fighter's voice record: importer3.voice_record,
not always his moveset id) lists per sound type the entries the fighter says: a move's sound value 0x2000 | n says
type-2 entry n (exe.py), so type 2 = the attack shouts in the moves' numbering [P]; type 4 is played at random when
the victim's state flag +0xDE is set at a hit (0x80040E88) [G-strong: the KO scream]; type 3 = the damage voices, type
5 = the intro and win lines [G]. An entry's low six bits are the tone (program << 4 | tone), bits 14-15 the bank: 3 =
the fighter's own (OWN_BANK); entries of another bank (a shared sound) are left out. Tones in no list (the phase-1
survey found one) are decoded but given no kind.

The clips are band-limited to the voices' own rate and resampled (resample(): Fourier interpolation) to OUT_RATE
before voice.build resamples them again (linearly) to its bank rate, so that the 8 kHz voices keep no images of their
spectrum in the treble.

Written for this project from public format notes and the program's own code (no third-party code).
"""
import os
import struct

import numpy as np

from . import anim3, bns

MAGIC = b'pBAV'
HEAD = 0x20
PROGRAM_RECORDS, PROGRAM_SIZE = 128, 16
TONES_PER_PROGRAM, TONE_SIZE = 16, 32
VAG_SIZES = 256
TONE = struct.Struct('<8B8BHHhh8x')
FILTERS = ((0, 0), (60, 0), (115, -52), (98, -55), (122, -60))
BLOCK = 16
END = 1                                 # block flags
SPU_RATE = 44100                        # samples a second at pitch 0x1000
PITCH_ONE = 0x1000
PITCHES = 0x8009ACE0                    # the sound library's note -> pitch table (192 u16) in the program
PITCH_STEPS = 192
NOTE_AT = 0x800754EC                    # an add of an immediate: the note a voice tone is keyed at (+ its tone)
VOICE_PART = 2                          # the slot container's part with the samples (VB)
OWN_BANK = 0xC000                       # voice entry bits 14-15: the fighter's own bank
TONE_BITS = 0x3F
SHOUT, DAMAGE, KO, LINES = 2, 3, 4, 5   # voice table sound types
OUT_RATE = 32000
PAD = 64                                # zero samples on each side while resampling (the transform is periodic)


class VabError(ValueError):
    """The voice bank is not a VAB of the layout above, or is cut short."""


class Tone:
    """A tone record: program, index (in its program), record (program * 16 + index), volume, pan, centre, shift,
    low / high (the notes it answers), adsr (ADSR 1, ADSR 2), vag (1-based)."""

    def __init__(self, program, index, fields):
        self.program, self.index, self.record = program, index, program * TONES_PER_PROGRAM + index
        (_, _, self.volume, self.pan, self.centre, self.shift, self.low, self.high) = fields[:8]
        self.adsr = fields[16:18]
        self.vag = fields[19]

    def __repr__(self):
        return '<tone %d: VAG %d, centre %d + %d/128, notes %d..%d>' % (
            self.record, self.vag, self.centre, self.shift, self.low, self.high)


class Vab:
    """A VAB from its header (VH) and samples (VB): version, programs, tones [Tone] (those with a VAG), sizes (each
    VAG's bytes), vag(n) -> bytes of VAG n (1-based)."""

    def __init__(self, header, body):
        header = bytes(header)
        if len(header) < HEAD or header[:4] != MAGIC:
            raise VabError('not a PlayStation voice bank (VAB header)')
        self.version, self.id, self.total, _, self.programs, tone_count, vags = struct.unpack_from('<3I4H', header, 4)
        tones_at = HEAD + PROGRAM_RECORDS * PROGRAM_SIZE
        sizes_at = tones_at + self.programs * TONES_PER_PROGRAM * TONE_SIZE
        if not 0 < self.programs <= PROGRAM_RECORDS or vags >= VAG_SIZES or len(header) < sizes_at + 2 * VAG_SIZES:
            raise VabError('the voice bank header is cut short or damaged (%d programs, %d VAGs, %d bytes)'
                           % (self.programs, vags, len(header)))
        self.tones = []
        for p in range(self.programs):
            for t in range(TONES_PER_PROGRAM):
                fields = TONE.unpack_from(header, tones_at + (p * TONES_PER_PROGRAM + t) * TONE_SIZE)
                if fields[19] > 0:
                    self.tones.append(Tone(p, t, fields))
        self.sizes = [8 * v for v in struct.unpack_from('<%dH' % VAG_SIZES, header, sizes_at)[1:vags + 1]]
        self.body = bytes(body)
        if sum(self.sizes) > len(self.body):
            raise VabError('the voice samples (%d bytes) are shorter than the header says (%d)'
                           % (len(self.body), sum(self.sizes)))
        if any(t.vag > len(self.sizes) for t in self.tones):
            raise VabError('a tone names a VAG the bank does not have')
        self.starts = [sum(self.sizes[:k]) for k in range(len(self.sizes))]

    def vag(self, n):
        return self.body[self.starts[n - 1]:self.starts[n - 1] + self.sizes[n - 1]]

    def tone(self, record):
        """The tone of record number `record` (program * 16 + index), or None."""
        return next((t for t in self.tones if t.record == record), None)


def decode_adpcm(data):
    """SPU ADPCM bytes -> int16 samples (numpy), up to and with the first block that has the end flag."""
    data = bytes(data)
    out = []
    s1 = s2 = 0
    for k in range(0, len(data) - BLOCK + 1, BLOCK):
        shift, f = data[k] & 15, data[k] >> 4
        if shift > 12:
            shift = 9
        f0, f1 = FILTERS[f] if f < len(FILTERS) else FILTERS[0]
        for j in range(28):
            nib = (data[k + 2 + (j >> 1)] >> (4 * (j & 1))) & 15
            v = ((nib - 16 if nib >= 8 else nib) << 12) >> shift
            v += (s1 * f0 + s2 * f1 + 32) >> 6
            v = -32768 if v < -32768 else 32767 if v > 32767 else v
            out.append(v)
            s2, s1 = s1, v
        if data[k + 1] & END:
            break
    return np.array(out, np.int16)


def pitch(table, note, fine, centre, shift):
    """The sound chip's pitch for a tone keyed at `note` with fine tune `fine` (see the module's text); table: the
    library's PITCH_STEPS pitches."""
    s = fine + shift
    s = -((-s) >> 3) if s < 0 else s >> 3              # (C's division by 8)
    a = 0
    if s >= 16:
        a, s = 1, s - 16
    c = note + 60 - centre + a
    q = int(c / 12)
    r = c - 12 * q
    p = table[(r * 16 + s) % PITCH_STEPS]
    t = q - 5
    return (p << t if t > 0 else p >> -t) & 0xFFFF


def rate_of(p):
    """Samples a second at pitch p."""
    return SPU_RATE * p / PITCH_ONE


class Sound:
    """What the program says about playing voices: its pitch table and the note a voice tone is keyed at (+ the
    tone's index). from_exe reads them from the player's program (exe.Exe)."""

    def __init__(self, table, note_base):
        self.table, self.note_base = list(table), note_base

    @classmethod
    def from_exe(cls, exe):
        return cls(exe.array('H', PITCHES, PITCH_STEPS),
                   anim3.immediate(exe, NOTE_AT, anim3.OP_ADDIU))

    def rate(self, tone):
        """The rate a voice tone plays at (samples a second, not rounded)."""
        return rate_of(pitch(self.table, self.note_base + tone.index, 0, tone.centre, tone.shift))


def resample(a, rate, to):
    """int16 [channels, samples] at `rate` -> int16 at `to`, by Fourier interpolation (band-limited)."""
    a = np.asarray(a)
    if rate == to or not a.shape[1]:
        return np.ascontiguousarray(a, np.int16)
    x = np.pad(a.astype(np.float64), ((0, 0), (PAD, PAD)))
    n = x.shape[1]
    m = max(1, int(round(n * to / rate)))
    spectrum = np.fft.rfft(x, axis=1)
    out = np.zeros((x.shape[0], m // 2 + 1), complex)
    k = min(spectrum.shape[1], out.shape[1])
    out[:, :k] = spectrum[:, :k]
    if m < n and m % 2 == 0:
        out[:, -1] = out[:, -1].real                 # (the new Nyquist bin of a shortened signal)
    y = np.fft.irfft(out, m, axis=1) * (m / n)
    start = int(round(PAD * to / rate))
    y = y[:, start:start + int(round(a.shape[1] * to / rate))]
    return np.clip(np.round(y), -32768, 32767).astype(np.int16)


def shout_count(lists):
    """How many shouts the voice table's lists {type: [entries]} give the fighter: its own bank's type-2 entries (a
    move's shout n is the n-th; TTT2 plays nothing for a shout past the list)."""
    return sum(1 for entry in lists.get(SHOUT, ()) if entry & OWN_BANK == OWN_BANK)


def kinds_of(lists):
    """The voice table's lists {type: [entries]} -> {(category, size): [tone records]} in convert/voice.py's kinds,
    and the entries left out (another bank's). Shouts are medium ones (a move's shout n is the n-th)."""
    which = {SHOUT: ('atk', 'm'), DAMAGE: ('dmg', 'm'), KO: ('ko', None), LINES: ('intro', None)}
    kinds, left = {}, []
    for t, key in which.items():
        for entry in lists.get(t, ()):
            if entry & OWN_BANK != OWN_BANK:
                left.append(entry)
                continue
            kinds.setdefault(key, []).append(entry & TONE_BITS)
    if ('intro', None) in kinds:
        kinds[('win', None)] = list(kinds[('intro', None)])
    return kinds, left


class _Kinds:
    """convert/voice.py's clip interface over `kinds`."""

    def kiai(self):
        """The shouts in the moves' numbering (a move's shout n is the n-th): short, medium, long, then `org`."""
        return [c for size in 'sml' for c in self.kinds.get(('atk', size), [])] + self.kinds.get(('org', None), [])

    def damage(self, sizes):
        return [c for size in sizes for c in self.kinds.get(('dmg', size), [])]

    def pick(self, kind, counter):
        """The next clip of a kind (round robin), falling back to the nearest size."""
        cat, size = kind
        order = [size] + [s for s in ('m', 's', 'l', None) if s != size] if cat in ('atk', 'dmg') else [size]
        for s in order:
            found = self.kinds.get((cat, s))
            if found:
                k = counter.get((cat, s), 0)
                counter[(cat, s)] = k + 1
                return found[k % len(found)]
        return None


class Clips(_Kinds):
    """A fighter's Tekken 3 voice: every tone of its bank decoded (clips: [(name, rate, int16 [1, samples])] at
    out_rate, or as the game plays them when out_rate is None; names '<code>_t3_NN' with NN the tone record; native:
    {record: the rate the game plays it at}), and kinds by the voice table's lists (kinds_of). vab: Vab; sound:
    Sound; lists: exe.voice_lists' {type: entries}."""

    def __init__(self, vab, sound, lists, code, log=None, out_rate=OUT_RATE):
        self.clips, self.native, self.by_record = [], {}, {}
        for tone in vab.tones:
            rate = sound.rate(tone)
            samples = decode_adpcm(vab.vag(tone.vag))[None, :]
            clip = ('%s_t3_%02d' % (code, tone.record), out_rate if out_rate else rate,
                    resample(samples, rate, out_rate) if out_rate else samples)
            self.clips.append(clip)
            self.native[tone.record] = rate
            self.by_record[tone.record] = clip
        records, self.left_out = kinds_of(lists)
        self.shouts_listed = shout_count(lists)         # (the moves' shout numbers: kiai() should hold this many)
        self.kinds, missing = {}, []
        for key, found in records.items():
            picked = []
            for r in found:
                if r in self.by_record:
                    picked.append(self.by_record[r])
                else:
                    missing.append(r)
            if picked:
                self.kinds[key] = picked
        self.unused = sorted(set(self.by_record) - {r for found in records.values() for r in found})
        if log:
            seconds = sum(c[2].shape[1] / c[1] for c in self.clips)
            rates = sorted({round(r, 2) for r in self.native.values()})
            log('%d clips (%.1f s of audio, played at %s Hz): %s%s%s' % (
                len(self.clips), seconds, ', '.join('%.2f' % r for r in rates),
                ', '.join('%d %s' % (len(self.kinds.get(key, ())), name) for name, key in (
                    ('shouts', ('atk', 'm')), ('damage voices', ('dmg', 'm')), ('KO screams', ('ko', None)),
                    ('intro and win lines', ('intro', None)))),
                '; %d tone(s) in no list' % len(self.unused) if self.unused else '',
                '; %d entries of another bank and %d of tones the bank lacks left out' % (
                    len(self.left_out), len(missing)) if self.left_out or missing else ''))


FRAMES_PER_SECOND = 60          # his moves' frames (Tekken 3's and TTT2's)
CUT_FADE = 0.005                # seconds a cut copy fades out over (no click at the cut)
CUT_KINDS = {SHOUT: ('atk', 'm'), DAMAGE: ('dmg', 'm')}     # the voice table types a cut copy is made of


class Cut(_Kinds):
    """A voice (Clips or one with its interface) with cut copies of some of its clips after its shouts. Tekken 3
    gives a fighter one voice channel (0x800753A4: channel 6 + the player): a voice he starts stops the one still
    playing; TTT2 plays both on (mixed), so a move whose voices follow each other closer than a clip lasts says a
    copy of that clip cut where the next starts (moveset3's one_voice). cuts: [(type, k, frames)] in shout order: the
    k-th clip of the voice table's type (SHOUT or DAMAGE: its own bank's entries in list order, kinds_of) for its
    first `frames` frames (faded out over CUT_FADE); the i-th is shout (shouts_listed + i). The shouts are padded to
    shouts_listed first (a moment of silence) so that the numbers hold."""

    def __init__(self, base, cuts, code):
        self.base, self.native = base, getattr(base, 'native', {})
        self.kinds = {key: list(found) for key, found in base.kinds.items()}
        self.shouts_listed = listed = getattr(base, 'shouts_listed', len(base.kinds.get(CUT_KINDS[SHOUT], ())))
        shouts = self.kinds.setdefault(CUT_KINDS[SHOUT], [])
        while len(shouts) < listed:
            shouts.append(('%s_none_%d' % (code, len(shouts)), OUT_RATE, np.zeros((1, 32), np.int16)))
        del shouts[listed:]
        self.cuts = []
        for i, (t, k, frames) in enumerate(cuts):
            found = base.kinds.get(CUT_KINDS.get(t), [])
            if not 0 <= k < len(found) or frames < 1:
                raise ValueError('no clip %d of voice type %d to cut (%d frames)' % (k, t, frames))
            name, rate, a = found[k]
            n = min(a.shape[1], int(round(frames * rate / FRAMES_PER_SECOND)))
            y = a[:, :n].astype(np.float64)
            fade = min(n, int(round(CUT_FADE * rate)))
            if fade:
                y[:, n - fade:] *= np.linspace(1, 0, fade)
            shouts.append(('%s_cut%d' % (name, i), rate, np.round(y).astype(np.int16)))
            self.cuts.append((t, k, frames))
        seen, self.clips = set(), []
        for c in (c for found in self.kinds.values() for c in found):
            if id(c) not in seen:
                seen.add(id(c))
                self.clips.append(c)


def bank(t3, slot):
    """The voice bank of costume slot `slot` of the copy t3 (disc.Tekken3): Vab."""
    header = t3.bns(bns.slot_entry(slot, 'voice_header'))
    if not header:
        raise VabError('costume slot %d has no voice bank' % slot)
    body = bns.item(t3.bns(bns.slot_entry(slot, 'container')), VOICE_PART)
    if body is None:
        raise VabError('costume slot %d has no voice samples' % slot)
    return Vab(header, body)


def clips(t3, slot, record, code, log=None):
    """The fighter's voice for voice.build from the copy t3 (disc.Tekken3): costume slot `slot`'s bank, the kinds by
    the voice table's record `record` (the program's, read now; importer3.voice_record) -> Clips."""
    from . import exe as program
    return Clips(bank(t3, slot), Sound.from_exe(t3.exe), program.voice_lists(t3.exe, record), code, log)


def write_wavs(clips_, folder):
    """Saves the clips as 16-bit WAVE files (name.wav) in `folder` (for listening; never in a pack), at their rate
    rounded to whole Hz (Clips(..., out_rate=None) keeps the samples and rates the game plays)."""
    import wave
    os.makedirs(folder, exist_ok=True)
    for name, rate, a in clips_.clips:
        with wave.open(os.path.join(folder, name + '.wav'), 'wb') as f:
            f.setnchannels(a.shape[0])
            f.setsampwidth(2)
            f.setframerate(int(round(rate)))
            f.writeframes(np.ascontiguousarray(a.T, '<i2').tobytes())
