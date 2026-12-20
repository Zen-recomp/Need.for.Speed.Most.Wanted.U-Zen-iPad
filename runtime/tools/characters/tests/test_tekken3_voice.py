"""Tekken 3 voices (tekken3/voice3.py): a made-up voice bank (VAB), SPU ADPCM blocks of each filter, the sound
library's pitch rule, the kinds from a made-up voice table, and the clips convert/voice.py takes.

    python3 -m unittest discover tools/characters/tests -p 'test_tekken3_voice.py'
"""
import os
import struct
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

from ttt2char.tekken3 import bns, exe as X, voice3 as V     # noqa: E402
import test_tekken3_exe as TE                               # noqa: E402

TABLE = [1000 + k for k in range(V.PITCH_STEPS)]            # a made-up pitch table


def block(nibbles, shift=0, filt=0, flags=0):
    """One 16-byte ADPCM block of 28 signed nibbles (fewer: zeros after)."""
    n = [v & 15 for v in nibbles] + [0] * (28 - len(nibbles))
    return bytes([shift | filt << 4, flags]) + bytes(n[2 * j] | n[2 * j + 1] << 4 for j in range(14))


def vab(tones, vags, programs=1):
    """(VH, VB) of a made-up bank: tones = [(program, index, centre, shift, vag)], vags = [bytes]."""
    head = bytearray(V.HEAD + V.PROGRAM_RECORDS * V.PROGRAM_SIZE + programs * 16 * V.TONE_SIZE + 2 * V.VAG_SIZES)
    head[:4] = V.MAGIC
    struct.pack_into('<3I4H', head, 4, 7, 0, len(head) + sum(map(len, vags)), 0, programs, len(tones), len(vags))
    at = V.HEAD + V.PROGRAM_RECORDS * V.PROGRAM_SIZE
    for program, index, centre, shift, vag in tones:
        o = at + (program * 16 + index) * V.TONE_SIZE
        note = 50 + index
        head[o:o + V.TONE_SIZE] = V.TONE.pack(0, 0, 100, 64, centre, shift, note, note, *([0] * 8),
                                              0x80FF, 0x5FC3, program, vag)
    sizes = at + programs * 16 * V.TONE_SIZE
    for k, v in enumerate(vags):
        struct.pack_into('<H', head, sizes + 2 * (k + 1), len(v) // 8)
    return bytes(head), b''.join(vags)


class Adpcm(unittest.TestCase):
    def test_filter_0_and_clamp(self):
        out = V.decode_adpcm(block([1, -1, 7, -8, 0]) + block([0], flags=V.END))
        self.assertEqual(out[:5].tolist(), [4096, -4096, 28672, -32768, 0])
        self.assertEqual(len(out), 56)

    def test_filters_predict_from_the_last_two(self):
        data = block([2] * 28) + block([], shift=12, filt=1) + block([], shift=12, filt=2, flags=V.END)
        out = V.decode_adpcm(data).tolist()
        self.assertEqual(out[27], 8192)
        self.assertEqual(out[28:30], [7680, 7200])                  # (8192 * 60 + 32) >> 6, then of 7680
        s1, s2 = out[55], out[54]
        self.assertEqual(out[56], (s1 * 115 - s2 * 52 + 32) >> 6)
        self.assertEqual(out[56], (s1 * 115 - s2 * 52 + 32) // 64)

    def test_filter_3_and_4(self):
        for filt, (f0, f1) in ((3, (98, -55)), (4, (122, -60))):
            out = V.decode_adpcm(block([3] * 28) + block([1], shift=10, filt=filt, flags=V.END)).tolist()
            s1, s2 = out[27], out[26]
            self.assertEqual(out[28], (1 << 12 >> 10) + ((s1 * f0 + s2 * f1 + 32) >> 6))

    def test_reserved_values(self):
        self.assertEqual(V.decode_adpcm(block([1], shift=13, flags=V.END))[0], 8)      # shift 13 acts as 9
        out = V.decode_adpcm(block([4] * 28) + block([0], filt=6, flags=V.END))
        self.assertEqual(out[28], 0)                                                     # filter 6 acts as 0

    def test_stops_at_the_end_flag(self):
        out = V.decode_adpcm(block([1], flags=V.END) + block([5]))
        self.assertEqual(len(out), 28)
        self.assertEqual(len(V.decode_adpcm(block([1]) + block([2]) + b'\0' * 5)), 56)  # (a cut block is not read)


class Pitch(unittest.TestCase):
    def test_note_at_the_centre(self):
        self.assertEqual(V.pitch(TABLE, 60, 0, 60, 0), 1000)
        self.assertEqual(V.pitch(TABLE, 72, 0, 60, 0), 2000)                 # an octave up: doubled
        self.assertEqual(V.pitch(TABLE, 48, 0, 60, 0), 500)

    def test_fine_tune_in_sixteenths(self):
        self.assertEqual(V.pitch(TABLE, 60, 0, 90, 50), (1000 + 6 * 16 + 6) >> 3)    # 30 below, shift 50 // 8 = 6
        self.assertEqual(V.pitch(TABLE, 60, 7, 60, 0), 1000)                          # under a sixteenth: nothing
        self.assertEqual(V.pitch(TABLE, 60, 8, 60, 0), 1001)

    def test_fine_tune_carries_a_semitone(self):
        self.assertEqual(V.pitch(TABLE, 60, 8, 60, 127), V.pitch(TABLE, 61, 0, 60, 0))  # (8 + 127) >> 3 = 16

    def test_rate(self):
        self.assertEqual(V.rate_of(0x1000), 44100)
        self.assertAlmostEqual(V.rate_of(0x800), 22050)

    def test_from_exe(self):
        f = TE.FakeExe(size=0x90000)
        f.put(V.PITCHES, '%dH' % V.PITCH_STEPS, *TABLE)
        f.put(V.NOTE_AT, 'I', 0x09 << 26 | 7 << 21 | 2 << 16 | 33)
        sound = V.Sound.from_exe(f.exe())
        self.assertEqual((sound.table, sound.note_base), (TABLE, 33))
        tone = V.Tone(0, 3, (0, 0, 100, 64, 36, 0, 0, 0) + (0,) * 8 + (0, 0, 0, 1))
        self.assertAlmostEqual(sound.rate(tone), V.rate_of(1000))            # keyed at 33 + 3 = its centre

    def test_from_another_program(self):
        f = TE.FakeExe(size=0x90000)
        with self.assertRaises(ValueError):
            V.Sound.from_exe(f.exe())


class Bank(unittest.TestCase):
    def setUp(self):
        self.vags = [block([1, 2, 3], flags=V.END), block([4] * 28) + block([-4], flags=V.END), block([7], flags=1)]
        self.head, self.body = vab([(0, 0, 60, 0, 1), (0, 2, 62, 0, 2), (1, 1, 61, 0, 3)], self.vags, programs=2)

    def test_parse(self):
        v = V.Vab(self.head, self.body)
        self.assertEqual((v.version, v.programs, len(v.tones), v.sizes), (7, 2, 3, [16, 32, 16]))
        self.assertEqual([(t.record, t.vag, t.centre, t.low) for t in v.tones], [(0, 1, 60, 50), (2, 2, 62, 52),
                                                                                 (17, 3, 61, 51)])
        self.assertEqual(v.vag(2), self.vags[1])
        self.assertIs(v.tone(17), v.tones[2])
        self.assertIsNone(v.tone(1))

    def test_refused(self):
        with self.assertRaises(V.VabError):
            V.Vab(b'VABp' + self.head[4:], self.body)
        with self.assertRaises(V.VabError):
            V.Vab(self.head[:1000], self.body)
        with self.assertRaises(V.VabError):
            V.Vab(self.head, self.body[:-1])

    def test_kinds(self):
        lists = {2: [0xD846, 0xC007, 0x4005], 3: [0xC002], 4: [0xC001], 5: [0xC00B, 0xC00C]}
        kinds, left = V.kinds_of(lists)
        self.assertEqual(kinds, {('atk', 'm'): [6, 7], ('dmg', 'm'): [2], ('ko', None): [1],
                                 ('intro', None): [11, 12], ('win', None): [11, 12]})
        self.assertEqual(left, [0x4005])

    def test_clips(self):
        sound = V.Sound(TABLE, 50)
        lines = []
        c = V.Clips(V.Vab(self.head, self.body), sound, {2: [0xC002, 0xC000], 3: [0xC011], 4: [0xC005]}, 'abc',
                    log=lines.append, out_rate=None)
        self.assertEqual([n for n, _, _ in c.clips], ['abc_t3_00', 'abc_t3_02', 'abc_t3_17'])
        self.assertEqual([n for n, _, _ in c.kiai()], ['abc_t3_02', 'abc_t3_00'])      # shout n = entry n
        self.assertEqual([n for n, _, _ in c.damage('sml')], ['abc_t3_17'])
        self.assertNotIn(('ko', None), c.kinds)                                        # (no tone 5)
        self.assertEqual(c.unused, [])
        self.assertAlmostEqual(c.native[0], V.rate_of(V.pitch(TABLE, 50, 0, 60, 0)))
        self.assertEqual(c.clips[0][2].tolist(), [[4096, 8192, 12288] + [0] * 25])
        self.assertTrue(lines and 'shouts' in lines[0])
        counter = {}
        self.assertEqual(c.pick(('atk', 's'), counter)[0], 'abc_t3_02')                # nearest size
        self.assertEqual(c.pick(('atk', 's'), counter)[0], 'abc_t3_00')

    def test_clips_resampled(self):
        c = V.Clips(V.Vab(self.head, self.body), V.Sound(TABLE, 50), {}, 'abc', out_rate=24000)
        for name, rate, a in c.clips:
            self.assertEqual(rate, 24000)
            record = int(name[-2:])
            self.assertEqual(a.shape[1], round(28 * (2 if record == 2 else 1) * 24000 / c.native[record]))
        self.assertEqual(c.unused, [0, 2, 17])

    def test_from_the_copy(self):
        container = _container([b'tex', b'fx', self.body, b'snd', b'list'])
        slot, fid = 5, 3
        f = TE.FakeExe(size=0x90000)
        f.put(V.PITCHES, '%dH' % V.PITCH_STEPS, *TABLE)
        f.put(V.NOTE_AT, 'I', 0x09 << 26 | 7 << 21 | 2 << 16 | 50)
        lists = 0x80080000
        f.put(X.VOICES + X.VOICE_RECORD * fid, 'I', lists)
        f.put(lists, '4h3H', 2, 0, 1, 0, 0xC000, 0xC002, 0xC011)

        class Copy:
            exe = f.exe()

            def bns(self, n):
                return {bns.slot_entry(slot, 'voice_header'): self_head,
                        bns.slot_entry(slot, 'container'): container}.get(n, b'')
        self_head = self.head
        c = V.clips(Copy(), slot, fid, 'abc')
        self.assertEqual([n for n, _, _ in c.kiai()], ['abc_t3_00', 'abc_t3_02'])
        self.assertEqual([n for n, _, _ in c.kinds[('ko', None)]], ['abc_t3_17'])
        with self.assertRaises(V.VabError):
            V.bank(Copy(), slot + 1)


def _container(parts):
    n = len(parts)
    head = struct.pack('<I', n)
    at = 4 + 8 * n + 4
    body = b''
    for p in parts:
        head += struct.pack('<II', at + len(body), len(p))
        body += p + bytes(-len(p) % 4)
    return head + struct.pack('<I', 0xFFFFFFFF) + body


class Resample(unittest.TestCase):
    def test_sine(self):
        rate, to = 8000, 32000
        t = np.arange(800) / rate
        a = np.round(10000 * np.sin(2 * np.pi * 440 * t) * np.hanning(800))[None, :].astype(np.int16)
        b = V.resample(a, rate, to)
        self.assertEqual(b.shape, (1, 3200))
        t2 = np.arange(3200) / to
        want = 10000 * np.sin(2 * np.pi * 440 * t2) * np.interp(t2, t, np.hanning(800))
        self.assertLess(np.abs(b[0] - want).max(), 120)

    def test_same_rate(self):
        a = np.arange(10, dtype=np.int16)[None, :]
        self.assertIs(V.resample(a, 100, 100).dtype.type, np.int16)
        self.assertEqual(V.resample(a, 100, 100).tolist(), a.tolist())


if __name__ == '__main__':
    unittest.main()
