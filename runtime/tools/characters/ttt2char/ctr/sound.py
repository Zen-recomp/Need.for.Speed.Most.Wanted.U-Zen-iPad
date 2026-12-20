"""The 3DS sound archive (CSAR, '.bcsar', NintendoWare CTR sound) read in place: its sounds, sound sets, players,
groups, wave archives (CWAR) and waves (CWAV), decoded to 16-bit PCM. Sequences, banks and streams are listed but
not played. Nothing is stored: the archive is the player's own file, read at import time.

Common layout (every file of the family; byte order by the mark at 0x04: FF FE = little-endian, the 3DS's):
    header  magic (4), u16 byte order mark 0xFEFF, u16 header size, u32 version, u32 file size, u16 block count,
            u16, then per block {u16 kind, u16, s32 offset from the file's start, u32 size}
    block   magic (4), u32 size, then its body; offsets inside a block are from its body (block + 8)
    ref     {u16 kind, u16, s32 offset}: offset -1 (or kind 0 with offset -1) = none
    sized   {u16 kind, u16, s32 offset, u32 size}
    table   u32 count, then count refs (or sized refs), each offset from the table's start
    item id kind << 24 | index: 1 sound, 2 sound set, 3 bank, 4 player, 5 wave archive, 6 group
    flags   a u32 of option bits, then one u32 per set bit in bit order (bit 0: the item's string number)

CSAR blocks:
    STRG (0x2000)   ref 0x2400 -> sized ref table (kind 0x1F01) of NUL-terminated names; ref 0x2401 -> a name
                    search tree {u32 root, u32 count, count x {u16 leaf, u16 bit, u32 left, u32 right, u32 string
                    number, u32 item id}}; an archive may have no STRG (no names)
    INFO (0x2001)   8 refs to tables: 0x2100 sounds, 0x2104 sound sets, 0x2101 banks, 0x2103 wave archives,
                    0x2105 groups, 0x2102 players, 0x2106 files, 0x220B the archive's player settings
    FILE (0x2002)   the files the INFO's file table points into
    sound (0x2200)          u32 file, u32 player id, u8 volume (127 = unity), u8 remote filter, u16, ref detail
                            (0x2201 stream, 0x2202 wave sound, 0x2203 sequence), flags
    wave sound (0x2202)     u32 index of its entry in the file (a CWSD), u32 tracks, flags
    sound set (0x2204)      u32 first sound id, u32 last sound id, ref 0x0100 -> {u32 count, u32 file ids}, ref
                            detail, flags
    wave archive (0x2207)   u32 file, u8 loaded wave by wave, 3 bytes, flags
    group (0x2208)          u32 file, flags          player (0x2209)  u32 most sounds at once, flags (bit 1 heap)
    file (0x220A)           ref 0x220C -> sized ref 0x1F00 into the FILE block's body (-1: in no block), or ref
                            0x220D -> a NUL-terminated path (an outside file, a stream)
CWSD (wave sounds of a set): INFO (0x6800) {ref 0x0100 -> waves {u32 count, count x (u32 wave archive id, u32 wave
    number)}, ref 0x0101 -> table of entries (0x4900) {ref 0x4901 -> info {flags: bit 0 (u8 pan, u8 surround pan),
    bit 1 f32 pitch, bit 8 send offset, bit 9 envelope offset}, ref 0x0101 -> tracks (0x4903) {ref 0x0101 -> note
    events (0x4904) {f32 position, f32 length, u32 note, u32}}, ref 0x0101 -> notes (0x4902) {u32 wave (into the
    waves), flags}}}
CWAR (a wave archive): INFO (0x6800) {u32 count, count x sized ref 0x1F00 into the FILE (0x6801) block's body}
CWAV (a wave): INFO (0x7000) {u8 encoding (0 PCM8, 1 PCM16, 2 DSP ADPCM, 3 IMA ADPCM), u8 loops, u16, u32 sample
    rate, u32 loop start, u32 loop end (= the sample count), u32, table 0x7100 -> channels {ref 0x1F00 -> samples in
    the DATA (0x7001) block's body, ref 0x0300 DSP ADPCM / 0x0301 IMA ADPCM / none -> codec state, u32}}
    DSP ADPCM state: s16 coefficients[16] (8 pairs), u16 predictor/scale, s16 history 1, s16 history 2, then the same
    three at the loop start. 8-byte frames: a header byte (pair << 4 | scale) and 14 four-bit codes, high half first;
    sample = clamp16((code << scale << 11) + c1 * h1 + c2 * h2 + 1024 >> 11).
    IMA ADPCM state: s16 predictor, u8 step index, u8, then the same at the loop start. Four-bit codes, low half
    first, with the IMA step and index tables.
CGRP (a group): INFO (0x7800) {table 0x7900 -> {u32 file id, sized ref into its FILE (0x7801) block (-1: not in it)}},
    INFX (0x7802) {table 0x7901 -> {u32 item id, u32 load flags}}.

Written for this project from the files' structure (no third-party code). Standard library and numpy.
"""
import hashlib
import struct

import numpy as np

from .. import InputError

NONE = -1
# item kinds (item id >> 24)
SOUND, SOUND_SET, BANK, PLAYER, WAVE_ARCHIVE, GROUP = 1, 2, 3, 4, 5, 6
# reference kinds
STRING_TABLE, NAME_TREE, STRING = 0x2400, 0x2401, 0x1F01
BYTES = 0x1F00
SOUNDS, SETS, BANKS, ARCHIVES, GROUPS, PLAYERS, FILES = 0x2100, 0x2104, 0x2101, 0x2103, 0x2105, 0x2102, 0x2106
STREAM_SOUND, WAVE_SOUND, SEQUENCE_SOUND = 0x2201, 0x2202, 0x2203
INSIDE, OUTSIDE = 0x220C, 0x220D
DSP_STATE, IMA_STATE = 0x0300, 0x0301
# wave encodings
PCM8, PCM16, DSP_ADPCM, IMA_ADPCM = 0, 1, 2, 3
ENCODINGS = {PCM8: 'PCM8', PCM16: 'PCM16', DSP_ADPCM: 'DSP ADPCM', IMA_ADPCM: 'IMA ADPCM'}
UNITY = 127                                         # a sound's volume byte at gain 1
DSP_FRAME, DSP_SAMPLES = 8, 14
IMA_STEPS = (7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88,
             97, 107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658,
             724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660,
             4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818,
             18500, 20350, 22385, 24623, 27086, 29794, 32767)
IMA_INDEX = (-1, -1, -1, -1, 2, 4, 6, 8)


class SoundError(InputError):
    """The data is not a 3DS sound file of the layout above, or is cut short."""


class _File:
    """One file of the family: magic, byte order, version, blocks {kind: (offset, size)}; reads at absolute
    positions."""

    def __init__(self, data, magic):
        self.data = data = memoryview(data if isinstance(data, (bytes, bytearray, memoryview)) else bytes(data))
        if len(data) < 0x14 or bytes(data[:4]) != magic:
            raise SoundError('not a 3DS %s file' % magic.decode('ascii'))
        mark = bytes(data[4:6])
        if mark == b'\xff\xfe':
            self.order = '<'
        elif mark == b'\xfe\xff':
            self.order = '>'
        else:
            raise SoundError('a %s file with a byte order mark of %s' % (magic.decode('ascii'), mark.hex()))
        self.magic = magic
        _, self.header_size, self.version, self.size, count = self.unpack('HHIIH', 4)
        # (a file's and its last block's sizes may count alignment padding the archive does not store: reads past
        # the bytes there are refused when they happen)
        self.blocks = {}
        for k in range(count):
            kind, _, offset, size = self.unpack('HHiI', 0x14 + 12 * k)
            if offset < 0 or offset + 8 > len(data):
                raise SoundError('a %s block lies outside the file' % magic.decode('ascii'))
            self.blocks[kind] = (offset, size)

    def unpack(self, fmt, at):
        try:
            return struct.unpack_from(self.order + fmt, self.data, at)
        except struct.error:
            raise SoundError('the %s file is cut short at %#x' % (self.magic.decode('ascii'), at)) from None

    def u32(self, at):
        return self.unpack('I', at)[0]

    def body(self, kind):
        """The position of block `kind`'s body (after its magic and size), or None."""
        found = self.blocks.get(kind)
        return None if found is None else found[0] + 8

    def ref(self, at):
        """The reference at `at`: (kind, offset as stored; NONE = none)."""
        kind, _, offset = self.unpack('HHi', at)
        return kind, offset

    def table(self, at, sized=False):
        """The reference table at `at`: [(kind, absolute position or None, size or None)]."""
        count = self.u32(at)
        step = 12 if sized else 8
        if count > (len(self.data) - at) // step:
            raise SoundError('a %s table of %d entries runs out of the file' % (self.magic.decode('ascii'), count))
        out = []
        for k in range(count):
            if sized:
                kind, _, offset, size = self.unpack('HHiI', at + 4 + step * k)
            else:
                (kind, _, offset), size = self.unpack('HHi', at + 4 + step * k), None
            out.append((kind, None if offset == NONE else at + offset, size))
        return out

    def options(self, at):
        """The option flags at `at` -> ({bit: u32 value}, the position after them)."""
        flags = self.u32(at)
        values, p = {}, at + 4
        for bit in range(32):
            if flags >> bit & 1:
                values[bit] = self.u32(p)
                p += 4
        return values, p


def item_kind(item):
    return item >> 24


def item_index(item):
    return item & 0xFFFFFF


def item_id(kind, index):
    return kind << 24 | index


class Sound:
    """A sound of the archive: index, file, player (item id), volume (byte; UNITY = 1), kind ('wave', 'stream',
    'sequence' or None), entry (a wave sound's entry in its CWSD), string (its name's number or None), options."""
    __slots__ = ('index', 'file', 'player', 'volume', 'kind', 'entry', 'string', 'options')

    def __repr__(self):
        return '<sound %d: %s, file %d, entry %s, volume %d>' % (self.index, self.kind, self.file, self.entry,
                                                                  self.volume)


class SoundSet:
    """A sound set: index, first / last (sound indices, inclusive), files (file ids: its CWSD, ...), string."""
    __slots__ = ('index', 'first', 'last', 'files', 'string')

    def sounds(self):
        return range(self.first, self.last + 1)


class Archive:
    """A CSAR: sounds [Sound], sets [SoundSet], archives [file id of each wave archive], groups [file id],
    players [(most sounds, heap size, string)], files [('inside', position, size) | ('outside', path) |
    ('group', None, None)], strings [name] (empty without STRG), named {string number: item id}.
    Reading: file(n) -> bytes, waves_of(sound) -> [WaveRef], wave(archive, number) -> CWAV bytes, decode(sound) ->
    [(rate, int16 [channels, samples])]."""

    def __init__(self, data):
        f = self.f = _File(data, b'CSAR')
        self.strings, self.named = [], {}
        strg = f.body(0x2000)
        if strg is not None:
            self._strings(strg)
        info = f.body(0x2001)
        self.file_block = f.body(0x2002)
        if info is None or self.file_block is None:
            raise SoundError('the sound archive has no INFO or FILE block')
        tables = {}
        for k in range(8):
            kind, offset = f.ref(info + 8 * k)
            if offset != NONE:
                tables[kind] = info + offset
        self.sounds = [self._sound(k, p) for k, (_, p, _) in enumerate(self._rows(tables, SOUNDS))]
        self.sets = [self._set(k, p) for k, (_, p, _) in enumerate(self._rows(tables, SETS))]
        self.banks = len(self._rows(tables, BANKS))
        self.archives = [f.u32(p) for _, p, _ in self._rows(tables, ARCHIVES)]
        self.groups = [f.u32(p) for _, p, _ in self._rows(tables, GROUPS)]
        self.group_strings = [f.options(p + 4)[0].get(0) for _, p, _ in self._rows(tables, GROUPS)]
        self.players = []
        for _, p, _ in self._rows(tables, PLAYERS):
            values, _ = f.options(p + 4)
            self.players.append((f.u32(p), values.get(1, 0), values.get(0)))
        self.files = [self._file(p) for _, p, _ in self._rows(tables, FILES)]
        self._cwsd, self._cwar = {}, {}

    def _rows(self, tables, kind):
        at = tables.get(kind)
        return [] if at is None else self.f.table(at)

    def _strings(self, strg):
        f = self.f
        for k in range(2):
            kind, offset = f.ref(strg + 8 * k)
            if offset == NONE:
                continue
            at = strg + offset
            if kind == STRING_TABLE:
                for _, p, size in f.table(at, sized=True):
                    self.strings.append(bytes(f.data[p:p + size]).split(b'\0')[0].decode('latin-1')
                                        if p is not None else '')
            elif kind == NAME_TREE:
                _, count = f.unpack('II', at)
                for n in range(count):
                    leaf, _, _, _, string, item = f.unpack('HHIIII', at + 8 + 20 * n)
                    if leaf & 1:
                        self.named[string] = item

    def _sound(self, index, p):
        f, s = self.f, Sound()
        s.index = index
        s.file, s.player, s.volume = f.unpack('IIB', p)
        kind, offset = f.ref(p + 12)
        s.options, _ = f.options(p + 20)
        s.string = s.options.get(0)
        s.kind = {WAVE_SOUND: 'wave', STREAM_SOUND: 'stream', SEQUENCE_SOUND: 'sequence'}.get(kind)
        s.entry = f.u32(p + offset) if kind == WAVE_SOUND and offset != NONE else None
        return s

    def _set(self, index, p):
        f, s = self.f, SoundSet()
        s.index = index
        first, last = f.unpack('II', p)
        s.first, s.last = item_index(first), item_index(last)
        _, offset = f.ref(p + 8)
        s.files = [] if offset == NONE else list(f.unpack('%dI' % f.u32(p + offset), p + offset + 4))
        s.string = f.options(p + 24)[0].get(0)
        return s

    def _file(self, p):
        f = self.f
        kind, offset = f.ref(p)
        if offset == NONE:
            return ('group', None, None)
        if kind == INSIDE:
            _, _, where, size = f.unpack('HHiI', p + offset)
            if where == NONE:
                return ('group', None, None)
            return ('inside', self.file_block + where, size)
        if kind == OUTSIDE:
            end = bytes(f.data[p + offset:p + offset + 512]).split(b'\0')[0]
            return ('outside', end.decode('latin-1'), None)
        return ('group', None, None)

    # names (research only: the importer finds sounds by hash, never by name)
    def name(self, string):
        return self.strings[string] if string is not None and 0 <= string < len(self.strings) else None

    def file(self, n):
        """File n's bytes (None for an outside file or one only in a group)."""
        kind, where, size = self.files[n]
        if kind != 'inside':
            return None
        if where + size > len(self.f.data):
            raise SoundError('file %d of the sound archive lies outside it' % n)
        return self.f.data[where:where + size]

    def set_of(self, sound):
        """The sound set holding sound index `sound`, or None."""
        return next((s for s in self.sets if s.first <= sound <= s.last), None)

    def wave_sounds(self, n):
        if n not in self._cwsd:
            data = self.file(n)
            if data is None:
                raise SoundError('file %d of the sound archive is not in it' % n)
            self._cwsd[n] = WaveSounds(data)
        return self._cwsd[n]

    def wave_archive(self, index):
        if index not in self._cwar:
            data = self.file(self.archives[index])
            if data is None:
                raise SoundError('wave archive %d is not in the sound archive' % index)
            self._cwar[index] = WaveArchive(data)
        return self._cwar[index]

    def waves_of(self, sound):
        """The waves wave sound `sound` (index) plays: [WaveRef] (empty for other kinds)."""
        s = self.sounds[sound]
        if s.kind != 'wave':
            return []
        entry = self.wave_sounds(s.file).entries[s.entry]
        out = []
        for note in entry.notes:
            archive, number = self.wave_sounds(s.file).waves[note]
            out.append(WaveRef(item_index(archive), number, entry.pitch, entry.pan, s.volume))
        return out

    def wave(self, archive, number):
        """The CWAV bytes of wave `number` of wave archive `archive` (index)."""
        return self.wave_archive(archive).wave(number)

    def decode(self, sound):
        """Wave sound `sound`'s waves as played (the entry's pitch is not applied): [(rate, int16 [ch, samples])]."""
        return [Wave(self.wave(w.archive, w.number)).decode() for w in self.waves_of(sound)]

    def group_items(self, group):
        """Group `group`'s (index) items (item ids) and files, from its CGRP: ([item ids], [file ids])."""
        data = self.file(self.groups[group])
        return ([], []) if data is None else Group(data).contents()


class WaveRef:
    """A wave a sound plays: archive (wave archive index), number (in it), pitch (the entry's, 1.0 = as stored),
    pan (0..127, 64 = centre), volume (the sound's byte)."""
    __slots__ = ('archive', 'number', 'pitch', 'pan', 'volume')

    def __init__(self, archive, number, pitch, pan, volume):
        self.archive, self.number, self.pitch, self.pan, self.volume = archive, number, pitch, pan, volume

    def __repr__(self):
        return '<wave %d/%d pitch %.3f pan %d volume %d>' % (self.archive, self.number, self.pitch, self.pan,
                                                              self.volume)


class WaveSoundEntry:
    """One entry of a CWSD: pan, pitch, notes [index into its waves]."""
    __slots__ = ('pan', 'pitch', 'notes')


class WaveSounds:
    """A CWSD: waves [(wave archive item id, wave number)], entries [WaveSoundEntry]."""

    def __init__(self, data):
        f = _File(data, b'CWSD')
        info = f.body(0x6800)
        if info is None:
            raise SoundError('a wave sound file without its INFO block')
        self.waves, self.entries = [], []
        kind, offset = f.ref(info)
        if offset != NONE:
            at = info + offset
            count = f.u32(at)
            self.waves = [f.unpack('II', at + 4 + 8 * k) for k in range(count)]
        kind, offset = f.ref(info + 8)
        if offset == NONE:
            return
        for _, p, _ in f.table(info + offset):
            e = WaveSoundEntry()
            e.pan, e.pitch, e.notes = 64, 1.0, []
            if p is None:
                self.entries.append(e)
                continue
            _, o = f.ref(p)
            if o != NONE:
                values, _ = f.options(p + o)
                if 0 in values:
                    e.pan = values[0] & 0xFF
                if 1 in values:
                    e.pitch = struct.unpack('<f', struct.pack('<I', values[1]))[0]
            _, o = f.ref(p + 16)
            if o != NONE:
                for _, q, _ in f.table(p + o):
                    if q is not None:
                        e.notes.append(f.u32(q))
            self.entries.append(e)


class WaveArchive:
    """A CWAR: count, wave(n) -> CWAV bytes."""

    def __init__(self, data):
        f = self.f = _File(data, b'CWAR')
        info, body = f.body(0x6800), f.body(0x6801)
        if info is None or body is None:
            raise SoundError('a wave archive without its INFO or FILE block')
        self.places = []                    # (this table's offsets are from the FILE block's body)
        count = f.u32(info)
        if count > (len(f.data) - info) // 12:
            raise SoundError('a wave archive table of %d entries runs out of the file' % count)
        for k in range(count):
            _, _, offset, size = f.unpack('HHiI', info + 4 + 12 * k)
            self.places.append(None if offset == NONE else (body + offset, size))
        self.count = count

    def wave(self, n):
        place = self.places[n]
        if place is None:
            raise SoundError('wave %d of a wave archive is not in it' % n)
        at, size = place
        if at + size > len(self.f.data):
            raise SoundError('wave %d of a wave archive lies outside it' % n)
        return self.f.data[at:at + size]


class Channel:
    """A wave's channel: samples (bytes), state (DSP: (coefficients [(c1, c2)] x 8, predictor/scale, h1, h2,
    loop predictor/scale, loop h1, loop h2); IMA: (predictor, index, loop predictor, loop index); None)."""
    __slots__ = ('samples', 'state')


class Wave:
    """A CWAV: encoding, loops, rate, loop_start, frames (samples per channel), channels [Channel]; decode()."""

    def __init__(self, data):
        f = _File(data, b'CWAV')
        info, body = f.body(0x7000), f.body(0x7001)
        if info is None or body is None:
            raise SoundError('a wave without its INFO or DATA block')
        self.order = f.order
        self.encoding, self.loops, _, self.rate, self.loop_start, self.frames = f.unpack('BBHIII', info)
        if self.encoding not in ENCODINGS:
            raise SoundError('a wave of unknown encoding %d' % self.encoding)
        self.channels = []
        for _, p, _ in f.table(info + 20):
            c = Channel()
            _, offset = f.ref(p)
            start = body + offset
            c.samples = bytes(f.data[start:start + self.data_size()])
            if len(c.samples) < self.data_size():
                raise SoundError('a wave channel is cut short (%d of %d bytes)' % (len(c.samples), self.data_size()))
            kind, offset = f.ref(p + 8)
            c.state = None
            if offset != NONE and kind == DSP_STATE:
                v = f.unpack('16h7H', p + offset)
                c.state = (tuple(zip(v[0:16:2], v[1:16:2])), v[16] & 0xFF, _s16(v[17]), _s16(v[18]), v[19] & 0xFF,
                           _s16(v[20]), _s16(v[21]))
            elif offset != NONE and kind == IMA_STATE:
                v = f.unpack('hBBhBB', p + offset)
                c.state = (v[0], v[1], v[3], v[4])
            if self.encoding in (DSP_ADPCM, IMA_ADPCM) and c.state is None:
                raise SoundError('an ADPCM wave channel without its codec state')
            self.channels.append(c)

    def data_size(self):
        n = self.frames
        if self.encoding == PCM8:
            return n
        if self.encoding == PCM16:
            return 2 * n
        if self.encoding == DSP_ADPCM:
            return (n + DSP_SAMPLES - 1) // DSP_SAMPLES * DSP_FRAME
        return (n + 1) // 2

    def decode(self):
        """(rate, int16 [channels, frames])."""
        out = []
        for c in self.channels:
            if self.encoding == PCM8:
                a = np.frombuffer(c.samples, np.int8).astype(np.int16) << 8
            elif self.encoding == PCM16:
                a = np.frombuffer(c.samples, np.dtype(self.order + 'i2')).astype(np.int16)
            elif self.encoding == DSP_ADPCM:
                coefs, _, h1, h2 = c.state[:4]
                a = decode_dsp(c.samples, coefs, self.frames, h1, h2)
            else:
                a = decode_ima(c.samples, self.frames, c.state[0], c.state[1])
            out.append(a[:self.frames])
        return self.rate, np.stack(out) if out else np.zeros((0, 0), np.int16)


class Group:
    """A CGRP: contents() -> ([item ids], [file ids])."""

    def __init__(self, data):
        self.f = _File(data, b'CGRP')

    def contents(self):
        f = self.f
        files, items = [], []
        info, infx = f.body(0x7800), f.body(0x7802)
        if info is not None:
            files = [f.u32(p) for _, p, _ in f.table(info) if p is not None]
        if infx is not None:
            items = [f.u32(p) for _, p, _ in f.table(infx) if p is not None]
        return items, files


def _s16(v):
    return v - 0x10000 if v >= 0x8000 else v


def _clamp16(v):
    return -32768 if v < -32768 else 32767 if v > 32767 else v


def decode_dsp(data, coefs, count, h1=0, h2=0):
    """DSP ADPCM bytes -> int16 [count] (8-byte frames, see the module's text); coefs: 8 (c1, c2) pairs."""
    out = np.zeros(count, np.int16)
    n = 0
    for f in range(0, len(data) - DSP_FRAME + 1, DSP_FRAME):
        head = data[f]
        c1, c2 = coefs[(head >> 4) & 7]
        scale = head & 15
        for b in data[f + 1:f + DSP_FRAME]:
            for code in (b >> 4, b & 15):
                if n >= count:
                    return out
                code = code - 16 if code >= 8 else code
                v = _clamp16((((code << scale) << 11) + c1 * h1 + c2 * h2 + 1024) >> 11)
                out[n] = v
                n += 1
                h2, h1 = h1, v
    return out


def decode_ima(data, count, predictor=0, index=0):
    """IMA ADPCM bytes (low half first) -> int16 [count], from the given predictor and step index."""
    out = np.zeros(count, np.int16)
    index = min(max(index, 0), len(IMA_STEPS) - 1)
    n = 0
    for b in data:
        for code in (b & 15, b >> 4):
            if n >= count:
                return out
            step = IMA_STEPS[index]
            diff = step >> 3
            if code & 1:
                diff += step >> 2
            if code & 2:
                diff += step >> 1
            if code & 4:
                diff += step
            predictor = _clamp16(predictor - diff if code & 8 else predictor + diff)
            index = min(max(index + IMA_INDEX[code & 7], 0), len(IMA_STEPS) - 1)
            out[n] = predictor
            n += 1
    return out


def wav_bytes(a, rate):
    """int16 [channels, samples] -> a 16-bit PCM RIFF WAVE file's bytes (rate rounded to whole Hz)."""
    a = np.asarray(a, np.int16)
    if a.ndim == 1:
        a = a[None, :]
    frames = np.ascontiguousarray(a.T).astype('<i2').tobytes()
    channels, rate = a.shape[0], int(round(rate))
    head = struct.pack('<4sI4s4sIHHIIHH4sI', b'RIFF', 36 + len(frames), b'WAVE', b'fmt ', 16, 1, channels, rate,
                       rate * channels * 2, channels * 2, 16, b'data', len(frames))
    return head + frames


def digest(data):
    """A wave's (or file's) identity: the first 16 hex digits of the SHA-256 of its bytes."""
    return hashlib.sha256(bytes(data)).hexdigest()[:16]


def find_archives(romfs):
    """The RomFS paths (ctr/container.py RomFS) whose files are sound archives (start with 'CSAR')."""
    return [p for p in romfs.paths() if romfs.entry(p).size >= 4 and romfs.window(p).read(0, 4) == b'CSAR']
