"""convert/namecall.py: a name call cut from a recording (the last word of a line), its loudness and its rate, and
one joined from two calls, on made-up signals (no game files needed).

    python3 -m unittest discover tools/characters/tests
"""
import os
import sys
import types
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

from ttt2char.convert import namecall   # noqa: E402


def sine(f, n, rate, level=0.5):
    return level * np.sin(2 * np.pi * f * np.arange(n) / rate)


class LastWord(unittest.TestCase):
    def test_after_the_last_pause(self):
        word = np.arange(1, 501, dtype=np.int16)
        line = np.concatenate([np.full(100, 9), np.zeros(400), np.full(50, 7), np.zeros(1000), word, np.zeros(300)])
        np.testing.assert_array_equal(namecall.last_word(line.astype(np.int16), 1000, 0.3), word)

    def test_a_short_pause_is_not_one(self):
        # (inside the word: shorter pauses than `pause` stay in it)
        word = np.concatenate([np.full(20, 5), np.zeros(200), np.full(20, 6)])
        line = np.concatenate([np.full(100, 9), np.zeros(300), word]).astype(np.int16)
        np.testing.assert_array_equal(namecall.last_word(line, 1000, 0.3), word)
        self.assertIsNone(namecall.last_word(np.concatenate([np.full(9, 3), np.zeros(299), np.full(9, 3)]), 1000))

    def test_silence(self):
        self.assertIsNone(namecall.last_word(np.zeros(5000, np.int16), 1000))
        self.assertIsNone(namecall.last_word(np.full(5000, 4, np.int16), 1000))


class Resample(unittest.TestCase):
    def test_a_tone_stays_itself(self):
        # 1 kHz at 48 kHz -> 44.1 kHz: the same tone, far closer than a linear interpolation gets
        x = sine(1000, 4800, 48000)
        y = namecall.sinc_resample(x, 48000, 44100)
        self.assertEqual(len(y), 4410)
        want = sine(1000, 4410, 44100)
        self.assertLess(np.abs(y[200:-200] - want[200:-200]).max(), 1e-3)

    def test_same_rate(self):
        x = sine(300, 100, 8000)
        y = namecall.sinc_resample(x, 8000, 8000)
        np.testing.assert_array_equal(x, y)
        self.assertIsNot(x, y)

    def test_true_peak(self):
        # a tone at a quarter of the rate sampled off its crests: the true peak is above the samples'
        x = 0.5 * np.sin(2 * np.pi * 12000 * np.arange(4800) / 48000 + np.pi / 4)
        x[:480] *= np.hanning(960)[:480]                # (faded in and out: no edges to ring)
        x[-480:] *= np.hanning(960)[480:]
        self.assertAlmostEqual(namecall.true_peak_db(x, 48000), 20 * np.log10(0.5), delta=0.1)
        self.assertLess(20 * np.log10(np.abs(x).max()), namecall.true_peak_db(x, 48000) - 2.5)


class Loudness(unittest.TestCase):
    def test_limiter_ceiling(self):
        x = sine(200, 4800, 48000, 0.9)
        x[2000:2010] = 1.0                              # a peak
        y, boost, gr = namecall.peak_limit(x, 48000, -1.0, 2.0, 3.0)
        self.assertLessEqual(np.abs(y).max(), 10 ** (-1.0 / 20) + 1e-9)
        self.assertEqual(boost, 2.0)
        self.assertGreater(gr, 0)
        # asked for more than max_gr_db allows: the boost comes down
        y, boost, gr = namecall.peak_limit(x, 48000, -1.0, 6.0, 3.0)
        self.assertLess(boost, 6.0)
        self.assertLessEqual(gr, 3.0 + 1e-6)

    def test_called(self):
        word = np.round(sine(220, 9600, 48000, 0.25) * 32768).astype(np.int16)
        # a small gain: gain alone, no limiting
        a = namecall.called(word, 48000, 3.0)
        self.assertEqual((a.dtype, len(a)), (np.int16, 8820))
        self.assertAlmostEqual(20 * np.log10(np.abs(a[400:-400]).max() / np.abs(word).max()), 3.0, delta=0.05)
        # more gain than the peak allows: the true peak to PEAK, the rest by the limiter under its ceiling
        a = namecall.called(word, 48000, 20.0)
        self.assertLessEqual(np.abs(a).max() / 32768, 10 ** ((namecall.LIMIT + 0.3) / 20))
        self.assertGreater(np.abs(a).max() / 32768, 10 ** ((namecall.LIMIT - 0.3) / 20))
        # at the select bank's rate already: not resampled
        self.assertEqual(len(namecall.called(word[:4410], namecall.RATE, 0.0)), 4410)


class Joined(unittest.TestCase):
    RATE = 44100

    def test_crossing(self):
        t = np.arange(10) / 10.0
        v = np.array([1.0, 1, 1, 1, 0, 0, 0, 0, 0, 0])
        self.assertAlmostEqual(namecall.crossing(t, v, 0.5, 0.0, smooth=1), 0.35)
        self.assertIsNone(namecall.crossing(t, v, 0.5, 0.5, smooth=1))             # (none after 0.5 s)
        self.assertAlmostEqual(namecall.crossing(t, 1 - v, 0.5, 0.0, down=False, smooth=1), 0.35)

    def test_a_join_of_one_sound_with_itself(self):
        # the windows sum to 1, the levels match and the best shift is none: x itself
        x = 0.3 * np.sin(2 * np.pi * 150 * np.arange(self.RATE) / self.RATE)
        y = namecall.join(x, x, self.RATE, 0.4, 0.4, 0.8, 0.045, 0.004)
        self.assertEqual(len(y), int(round(0.8 * self.RATE)) + 1)
        np.testing.assert_allclose(y, x[:len(y)], atol=1e-9)

    def test_level_matched_at_the_join(self):
        x = 0.4 * np.sin(2 * np.pi * 200 * np.arange(self.RATE) / self.RATE)
        y = namecall.join(x, x * 0.25, self.RATE, 0.3, 0.3, 0.6, 0.03, 0.004)
        np.testing.assert_allclose(y, x[:len(y)], atol=1e-3)     # (the level windows end on whole samples)

    def test_no_call_without_takes(self):
        def calls(code):
            raise KeyError(code)
        self.assertIsNone(namecall.joined(calls, {'start': ('gan', 0.04), 'end': ('lee', 0.03), 'crossfade': 0.045}))
        self.assertIsNone(namecall.made_call(types.SimpleNamespace(CODE='tst'), b''))

    def test_silence_has_no_cuts(self):
        def calls(code):
            return self.RATE, np.zeros(self.RATE, np.int16)
        self.assertIsNone(namecall.joined(calls, {'start': ('gan', 0.04), 'end': ('lee', 0.03), 'crossfade': 0.045}))


if __name__ == '__main__':
    unittest.main()
