"""3DS sound archives (ctr/sound.py): made-up CSAR, CWSD, CWAR, CWAV and CGRP files built here, the DSP ADPCM, IMA
ADPCM and PCM decoders on hand-worked frames and on the repo's own DSP ADPCM encoder, and the archive's look-ups.

    python3 -m unittest discover tools/characters/tests -p 'test_ctr_sound.py'
"""
import io
import os
import struct
import sys
import unittest
import wave as wavefile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

from ttt2char import InputError                     # noqa: E402
from ttt2char.ctr import sound as S                 # noqa: E402
from ttt2char.ttt2 import dsp                       # noqa: E402

NONE = 0xFFFFFFFF


def pad(b, to=0x20):
    return b + b'\0' * (-len(b) % to)


def ref(kind, offset):
    return struct.pack('<HHi', kind, 0, offset)


def sized(kind, offset, size):
    return struct.pack('<HHiI', kind, 0, offset, size)


def container(magic, blocks, version=0x02000000, mark=b'\xff\xfe'):
    """A file of the family: header (0x40) + blocks [(block magic, kind, body)], each padded to 0x20."""
    head_size = 0x40
    parts, at, entries = [], head_size, []
    for bmagic, kind, body in blocks:
        b = pad(bmagic + struct.pack('<I', 8 + len(pad(body))) + pad(body))
        entries.append(struct.pack('<HHiI', kind, 0, at, len(b)))
        parts.append(b)
        at += len(b)
    head = magic + mark + struct.pack('<HIIHH', head_size, version, at, len(blocks), 0) + b''.join(entries)
    return pad(head, head_size)[:head_size] + b''.join(parts)


def table(kind, records, start=None):
    """A reference table followed by its records: u32 count, refs from the table's start."""
    at = 4 + 8 * len(records)
    refs, body = [], b''
    for r in records:
        refs.append(ref(kind, at + len(body)))
        body += pad(r, 4)
    return struct.pack('<I', len(records)) + b''.join(refs) + body


def cwav(channels, encoding=S.DSP_ADPCM, rate=32000, frames=None, loops=0, loop_start=0, states=None):
    """channels: [bytes] (the coded samples); states: per channel ('dsp', coefs, ps, h1, h2) / ('ima', pred, idx) /
    None."""
    n = len(channels)
    states = states or [None] * n
    data, places = b'', []
    for c in channels:
        places.append(len(data))
        data += pad(c)
    infos, tail = [], b''
    first_info = 20 + 4 + 8 * n                     # (positions from the INFO body)
    tail_at = first_info + 20 * n
    for k, st in enumerate(states):
        me = first_info + 20 * k
        if st is None:
            sref = struct.pack('<HHi', 0, 0, -1)
        else:
            if st[0] == 'dsp':
                _, coefs, ps, h1, h2 = st
                flat = [v for pair in coefs for v in pair]
                blob = struct.pack('<16h7H', *flat, ps, h1 & 0xFFFF, h2 & 0xFFFF, ps, 0, 0, 0)
                kind = S.DSP_STATE
            else:
                _, pred, idx = st
                blob = struct.pack('<hBBhBB', pred, idx, 0, pred, idx, 0)
                kind = S.IMA_STATE
            sref = ref(kind, tail_at + len(tail) - me)
            tail += pad(blob, 4)
        infos.append(ref(S.BYTES, places[k]) + sref + b'\0' * 4)
    table_ = struct.pack('<I', n) + b''.join(ref(0x7100, 4 + 8 * n + 20 * k) for k in range(n))
    info = struct.pack('<BBHIIII', encoding, loops, 0, rate, loop_start, frames, 0) + table_ + b''.join(infos) + tail
    return container(b'CWAV', [(b'INFO', 0x7000, info), (b'DATA', 0x7001, data)], version=0x02010000)


def cwar(waves):
    body, places = b'', []
    for w in waves:
        places.append((len(body), len(w)))
        body += pad(w)
    info = struct.pack('<I', len(waves)) + b''.join(sized(S.BYTES, o, s) for o, s in places)
    return container(b'CWAR', [(b'INFO', 0x6800, info), (b'FILE', 0x6801, body)], version=0x01000000)


def cwsd(waves, entries):
    """waves: [(archive item id, number)]; entries: [(pan, pitch, [notes])]."""
    wave_table = struct.pack('<I', len(waves)) + b''.join(struct.pack('<II', a, n) for a, n in waves)
    records = []
    for pan, pitch, notes in entries:
        info = struct.pack('<IIf', 0b11, pan, pitch)
        tracks = struct.pack('<I', 0)
        notes_ = table(0x4902, [struct.pack('<II', w, 0) for w in notes])
        at_info = 24
        at_tracks = at_info + len(info)
        at_notes = at_tracks + len(tracks)
        records.append(ref(0x4901, at_info) + ref(0x0101, at_tracks) + ref(0x0101, at_notes) + info + tracks + notes_)
    entry_table = table(0x4900, records)
    at_waves = 16
    at_entries = at_waves + len(wave_table)
    info = ref(0x0100, at_waves) + ref(0x0101, at_entries) + wave_table + entry_table
    return container(b'CWSD', [(b'INFO', 0x6800, info)], version=0x01000000)


def cgrp(files, items):
    info = table(0x7900, [struct.pack('<I', f) + sized(0, -1, NONE) for f in files])
    infx = table(0x7901, [struct.pack('<II', i, 0) for i in items])
    return container(b'CGRP', [(b'INFO', 0x7800, info), (b'FILE', 0x7801, b''), (b'INFX', 0x7802, infx)],
                     version=0x01010000)


def option_words(values):
    """flags + one u32 per set bit, from {bit: value}."""
    flags = sum(1 << b for b in values)
    return struct.pack('<I', flags) + b''.join(struct.pack('<I', values[b]) for b in sorted(values))


def csar(strings, sounds, sets, archives, groups, players, files):
    """sounds: [(file, player id, volume, kind, entry, string)]; sets: [(first, last, [files], string)];
    archives: [file]; groups: [(file, string)]; players: [(most, heap, string)]; files: [bytes | str (an outside
    path) | None (in a group only)]."""
    # STRG
    blob, srefs = b'', []
    for s in strings:
        srefs.append((len(blob), len(s) + 1))
        blob += s.encode() + b'\0'
    stab = struct.pack('<I', len(strings)) + b''.join(sized(S.STRING, 4 + 12 * len(strings) + o, n)
                                                     for o, n in srefs) + pad(blob, 4)
    tree = struct.pack('<II', 0, len(strings)) + b''.join(
        struct.pack('<HHIIII', 1, 0, NONE, NONE, k, item) for k, item in enumerate(
            [S.item_id(S.SOUND, k) for k in range(len(strings))]))
    strg = ref(S.STRING_TABLE, 16) + ref(S.NAME_TREE, 16 + len(stab)) + stab + tree
    # FILE
    file_body, places = b'', []
    for f in files:
        if isinstance(f, (bytes, bytearray)):
            places.append((len(file_body), len(f)))
            file_body += pad(f)
        else:
            places.append(f)
    # INFO records
    sound_records = []
    for file_, player, volume, kind, entry, string in sounds:
        head = struct.pack('<IIBBH', file_, player, volume, 0, 0)
        opts = option_words({0: string} if string is not None else {})
        detail_at = 20 + len(opts)
        detail = struct.pack('<III', entry, 1, 0) if kind == S.WAVE_SOUND else struct.pack('<III', 0, 0, 0)
        sound_records.append(head + ref(kind, detail_at) + opts + detail)
    set_records = []
    for first, last, set_files, string in sets:
        opts = option_words({0: string})
        files_at = 24 + len(opts)
        ft = struct.pack('<I', len(set_files)) + b''.join(struct.pack('<I', f) for f in set_files)
        detail_at = files_at + len(ft)
        set_records.append(struct.pack('<II', S.item_id(S.SOUND, first), S.item_id(S.SOUND, last))
                           + ref(0x0100, files_at) + ref(0x2205, detail_at) + opts + ft + b'\0' * 12)
    archive_records = [struct.pack('<III', f, 0, 0) for f in archives]
    group_records = [struct.pack('<I', f) + option_words({0: s}) for f, s in groups]
    player_records = [struct.pack('<I', most) + option_words({0: s, 1: heap}) for most, heap, s in players]
    file_records = []
    for p in places:
        if isinstance(p, tuple):
            file_records.append(ref(S.INSIDE, 12) + b'\0' * 4 + sized(S.BYTES, p[0], p[1]))
        elif p is None:
            file_records.append(ref(S.INSIDE, 12) + b'\0' * 4 + sized(S.BYTES, -1, NONE))
        else:
            file_records.append(ref(S.OUTSIDE, 12) + b'\0' * 4 + p.encode() + b'\0')
    tables = [(S.SOUNDS, table(0x2200, sound_records)), (S.SETS, table(0x2204, set_records)),
              (S.BANKS, table(0x2206, [])), (S.ARCHIVES, table(0x2207, archive_records)),
              (S.GROUPS, table(0x2208, group_records)), (S.PLAYERS, table(0x2209, player_records)),
              (S.FILES, table(0x220A, file_records)), (0x220B, b'\0' * 16)]
    at, refs, body = 64, [], b''
    for kind, t in tables:
        refs.append(ref(kind, at + len(body)))
        body += pad(t, 4)
    info = b''.join(refs) + body
    return container(b'CSAR', [(b'STRG', 0x2000, strg), (b'INFO', 0x2001, info), (b'FILE', 0x2002, file_body)])


def dsp_frame(pair, scale, codes):
    """One 8-byte DSP ADPCM frame of 14 signed codes."""
    c = [v & 15 for v in codes] + [0] * (14 - len(codes))
    return bytes([pair << 4 | scale]) + bytes(c[2 * k] << 4 | c[2 * k + 1] for k in range(7))


COEFS = [(2048, 0)] + [(0, 0)] * 7          # pair 0: the last sample as it is (11-bit fixed point 1.0)


class DspTest(unittest.TestCase):

    def test_history_carries(self):
        out = S.decode_dsp(dsp_frame(0, 0, [0] * 14), COEFS, 14, h1=100)
        self.assertEqual(list(out), [100] * 14)

    def test_code_scale(self):
        out = S.decode_dsp(dsp_frame(0, 2, [1] * 14), COEFS, 14)
        self.assertEqual(list(out), [4 * (k + 1) for k in range(14)])
        out = S.decode_dsp(dsp_frame(0, 0, [-8, 7]), COEFS, 2)
        self.assertEqual(list(out), [-8, -1])

    def test_second_coefficient_and_clamp(self):
        coefs = [(0, 2048)] + [(0, 0)] * 7          # the sample before the last
        out = S.decode_dsp(dsp_frame(0, 0, [0, 0, 0]), coefs, 3, h1=5, h2=9)
        self.assertEqual(list(out), [9, 5, 9])
        out = S.decode_dsp(dsp_frame(0, 11, [7, -8]), COEFS, 2)
        self.assertEqual(list(out), [14336, -2048])
        out = S.decode_dsp(dsp_frame(0, 12, [7, 7]), COEFS, 2)
        self.assertEqual(list(out), [28672, 32767])

    def test_count_cuts_and_frames_follow(self):
        data = dsp_frame(0, 0, [1] * 14) + dsp_frame(0, 0, [2] * 14)
        out = S.decode_dsp(data, COEFS, 16)
        self.assertEqual(len(out), 16)
        self.assertEqual(int(out[13]), 14)
        self.assertEqual(int(out[15]), 18)

    def test_against_repo_encoder(self):
        t = np.arange(14 * 40)
        x = (8000 * np.sin(t / 7.0) + 3000 * np.sin(t / 2.3)).astype(np.int16)
        coefs = dsp.coefficients(x)
        data = dsp.encode(x, coefs)
        ours = S.decode_dsp(data, coefs, len(x))
        np.testing.assert_array_equal(ours, dsp.decode(data, coefs, len(x)))
        self.assertLess(np.abs(ours.astype(int) - x).mean(), 200)


class ImaTest(unittest.TestCase):

    def test_steps_low_half_first(self):
        # code 4 (+step 7) -> 7, index 2; code 12 (-(9 >> 3) - 9) -> -3
        self.assertEqual(list(S.decode_ima(bytes([0xC4]), 2)), [7, -3])

    def test_start_state_and_clamp(self):
        out = S.decode_ima(bytes([0x77]), 2, predictor=32000, index=88)
        self.assertEqual(list(out), [32767, 32767])
        out = S.decode_ima(bytes([0x00]), 1, predictor=-5, index=200)
        self.assertEqual(int(out[0]), -5 + (32767 >> 3))


class WaveTest(unittest.TestCase):

    def test_dsp_mono(self):
        data = dsp_frame(0, 2, [1] * 14) + dsp_frame(0, 0, [0] * 14)
        w = S.Wave(cwav([data], frames=20, states=[('dsp', COEFS, 0x02, 0, 0)]))
        self.assertEqual((w.encoding, w.rate, w.frames, len(w.channels)), (S.DSP_ADPCM, 32000, 20, 1))
        rate, a = w.decode()
        self.assertEqual((rate, a.shape), (32000, (1, 20)))
        self.assertEqual(list(a[0, :14]), [4 * (k + 1) for k in range(14)])
        self.assertEqual(list(a[0, 14:]), [56] * 6)

    def test_dsp_history_from_state(self):
        w = S.Wave(cwav([dsp_frame(0, 0, [0] * 14)], frames=3, states=[('dsp', COEFS, 0, -300, 7)]))
        self.assertEqual(list(w.decode()[1][0]), [-300] * 3)

    def test_stereo_pcm16(self):
        left = np.array([1, -2, 30000], '<i2').tobytes()
        right = np.array([-32768, 5, 0], '<i2').tobytes()
        w = S.Wave(cwav([left, right], encoding=S.PCM16, rate=22050, frames=3))
        rate, a = w.decode()
        self.assertEqual(rate, 22050)
        self.assertEqual(a.tolist(), [[1, -2, 30000], [-32768, 5, 0]])

    def test_pcm8(self):
        w = S.Wave(cwav([bytes([0x80, 0x7F, 0x00, 0x01])], encoding=S.PCM8, frames=4))
        self.assertEqual(w.decode()[1][0].tolist(), [-32768, 32512, 0, 256])

    def test_ima(self):
        w = S.Wave(cwav([bytes([0xC4])], encoding=S.IMA_ADPCM, frames=2, states=[('ima', 0, 0)]))
        self.assertEqual(w.decode()[1][0].tolist(), [7, -3])

    def test_refusals(self):
        good = cwav([dsp_frame(0, 0, [0] * 14)], frames=14, states=[('dsp', COEFS, 0, 0, 0)])
        with self.assertRaises(S.SoundError):
            S.Wave(b'CWAX' + good[4:])
        with self.assertRaises(S.SoundError):
            S.Wave(good[:4] + b'\x00\x00' + good[6:])
        with self.assertRaises(S.SoundError):          # an ADPCM channel needs its codec state
            S.Wave(cwav([dsp_frame(0, 0, [0] * 14)], frames=14))
        with self.assertRaises(S.SoundError):          # unknown encoding
            S.Wave(cwav([b'\0' * 32], encoding=9, frames=4))
        with self.assertRaises(S.SoundError):          # samples cut short
            S.Wave(cwav([b'\0' * 2], encoding=S.PCM16, frames=40))
        self.assertTrue(issubclass(S.SoundError, InputError))

    def test_wav_bytes(self):
        a = np.array([[1, 2, 3], [-1, -2, -3]], np.int16)
        f = wavefile.open(io.BytesIO(S.wav_bytes(a, 16000.4)))
        self.assertEqual((f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getnframes()), (2, 2, 16000, 3))
        self.assertEqual(np.frombuffer(f.readframes(3), '<i2').tolist(), [1, -1, 2, -2, 3, -3])
        f = wavefile.open(io.BytesIO(S.wav_bytes(np.array([5, 6], np.int16), 8000)))
        self.assertEqual(f.getnchannels(), 1)


def sample_archive():
    """A made-up archive: sounds 0 (a stream), 1 and 2 (wave sounds of set 0, entries 1 and 0), file 0 = the set's
    CWSD, file 1 = its CWAR (2 waves), file 2 = a group's CGRP, file 3 outside, file 4 in a group only."""
    w0 = cwav([dsp_frame(0, 1, [1] * 14)], frames=14, states=[('dsp', COEFS, 0x01, 0, 0)])
    w1 = cwav([np.array([7, 8, 9, 10], '<i2').tobytes()], encoding=S.PCM16, rate=44100, frames=4)
    sd = cwsd([(S.item_id(S.WAVE_ARCHIVE, 0), 0), (S.item_id(S.WAVE_ARCHIVE, 0), 1)],
              [(64, 1.0, [0]), (20, 1.5, [1])])
    grp = cgrp([0, 1], [S.item_id(S.SOUND_SET, 0)])
    strings = ['music', 'shout', 'step', 'set', 'group', 'player']
    return csar(strings,
                sounds=[(3, S.item_id(S.PLAYER, 0), 127, S.STREAM_SOUND, 0, 0),
                        (0, S.item_id(S.PLAYER, 0), 170, S.WAVE_SOUND, 1, 1),
                        (0, S.item_id(S.PLAYER, 0), 90, S.WAVE_SOUND, 0, 2)],
                sets=[(1, 2, [0, 1], 3)], archives=[1], groups=[(2, 4)], players=[(1, 4096, 5)],
                files=[sd, cwar([w0, w1]), grp, 'stream/a.bcstm', None]), (w0, w1)


class ArchiveTest(unittest.TestCase):

    def setUp(self):
        data, self.waves = sample_archive()
        self.a = S.Archive(data)

    def test_tables(self):
        a = self.a
        self.assertEqual(len(a.sounds), 3)
        self.assertEqual([s.kind for s in a.sounds], ['stream', 'wave', 'wave'])
        self.assertEqual([s.entry for s in a.sounds], [None, 1, 0])
        self.assertEqual([s.volume for s in a.sounds], [127, 170, 90])
        self.assertEqual([a.name(s.string) for s in a.sounds], ['music', 'shout', 'step'])
        self.assertEqual(a.sounds[1].player, S.item_id(S.PLAYER, 0))
        self.assertEqual([(s.first, s.last, s.files, a.name(s.string)) for s in a.sets], [(1, 2, [0, 1], 'set')])
        self.assertEqual(list(a.sets[0].sounds()), [1, 2])
        self.assertEqual(a.archives, [1])
        self.assertEqual(a.groups, [2])
        self.assertEqual([a.name(s) for s in a.group_strings], ['group'])
        self.assertEqual(a.players, [(1, 4096, 5)])
        self.assertEqual(a.banks, 0)
        self.assertEqual([f[0] for f in a.files], ['inside', 'inside', 'inside', 'outside', 'group'])
        self.assertEqual(a.files[3][1], 'stream/a.bcstm')
        self.assertEqual(a.named[1], S.item_id(S.SOUND, 1))
        self.assertIsNone(a.file(3))
        self.assertIsNone(a.file(4))
        self.assertIs(a.set_of(2), a.sets[0])
        self.assertIsNone(a.set_of(0))

    def test_waves_of_and_decode(self):
        a = self.a
        self.assertEqual(a.waves_of(0), [])
        (w,) = a.waves_of(1)
        self.assertEqual((w.archive, w.number, w.pitch, w.pan, w.volume), (0, 1, 1.5, 20, 170))
        (w,) = a.waves_of(2)
        self.assertEqual((w.archive, w.number, w.pitch, w.pan, w.volume), (0, 0, 1.0, 64, 90))
        self.assertEqual(bytes(a.wave(0, 1)), self.waves[1])
        self.assertEqual(S.digest(a.wave(0, 0)), S.digest(self.waves[0]))
        ((rate, x),) = a.decode(1)
        self.assertEqual((rate, x.tolist()), (44100, [[7, 8, 9, 10]]))
        ((rate, x),) = a.decode(2)
        self.assertEqual(x[0].tolist(), [2 * (k + 1) for k in range(14)])

    def test_group(self):
        self.assertEqual(self.a.group_items(0), ([S.item_id(S.SOUND_SET, 0)], [0, 1]))

    def test_padding_not_stored(self):
        # a file whose header (and last block) count alignment padding the archive does not store reads the same
        data = cgrp([5], [S.item_id(S.SOUND_SET, 3)])
        self.assertEqual(S.Group(data[:-4]).contents(), ([S.item_id(S.SOUND_SET, 3)], [5]))

    def test_refusals(self):
        data, _ = sample_archive()
        with self.assertRaises(S.SoundError):
            S.Archive(b'CSAX' + data[4:])
        with self.assertRaises(S.SoundError):
            S.Archive(data[:0x30])
        with self.assertRaises(S.SoundError):
            S.Archive(data[:0x80])

    def test_digest(self):
        self.assertEqual(S.digest(b'abc'), 'ba7816bf8f01cfea')
        self.assertEqual(len(S.digest(b'')), 16)


class FindTest(unittest.TestCase):

    def test_find_archives_by_magic(self):
        files = {'/a.bin': b'xxxx', '/s/b.bcsar': b'CSAR....', '/c': b'CS', '/d': b'CSARzz'}

        class Win:
            def __init__(self, data):
                self.data = data

            def read(self, at, n):
                return self.data[at:at + n]

        class Entry:
            def __init__(self, size):
                self.size = size

        class Rom:
            def paths(self):
                return sorted(files)

            def entry(self, p):
                return Entry(len(files[p]))

            def window(self, p):
                return Win(files[p])

        self.assertEqual(S.find_archives(Rom()), ['/d', '/s/b.bcsar'])


if __name__ == '__main__':
    unittest.main()
