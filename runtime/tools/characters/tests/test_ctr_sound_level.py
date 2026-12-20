"""Loudness matching (ctr/sound_level.py) on made-up tones: the active level ignores silence, match() reaches the
target, caps its gain, and limits peaks without touching the rest.

    python3 -m unittest discover tools/characters/tests -p 'test_ctr_sound_level.py'
"""
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

from ttt2char.ctr import sound_level as L      # noqa: E402

RATE = 32000


def tone(amplitude, seconds, freq=440.0):
    t = np.arange(int(seconds * RATE)) / RATE
    return np.round(amplitude * np.sin(2 * np.pi * freq * t)).astype(np.int16)


class LevelTest(unittest.TestCase):

    def test_silence_does_not_count(self):
        x = tone(10000, 0.5)
        padded = np.concatenate([np.zeros(RATE, np.int16), x, np.zeros(2 * RATE, np.int16)])
        self.assertAlmostEqual(L.level(x, RATE), 10000 / np.sqrt(2), delta=30)
        # (the windows half over the tone's edges count at their own level: within 0.3 dB here)
        self.assertAlmostEqual(L.level(padded, RATE), L.level(x, RATE), delta=0.035 * L.level(x, RATE))

    def test_quiet_tail_left_out(self):
        loud, quiet = tone(10000, 0.5), tone(500, 1.0)       # -26 dB: below the active range
        self.assertAlmostEqual(L.level(np.concatenate([loud, quiet]), RATE), 10000 / np.sqrt(2), delta=250)
        counted = L.level(np.concatenate([loud, tone(4000, 1.0)]), RATE)     # -8 dB: inside the range, counted
        self.assertLess(counted, 0.75 * L.level(loud, RATE))

    def test_silence_and_short(self):
        self.assertEqual(L.level(np.zeros(1000, np.int16), RATE), 0.0)
        self.assertEqual(L.level(np.zeros(0, np.int16), RATE), 0.0)
        self.assertAlmostEqual(L.level(np.full(10, 100, np.int16), RATE), 100.0)

    def test_channels(self):
        x = tone(8000, 0.3)
        self.assertAlmostEqual(L.level(np.stack([x, x]), RATE), L.level(x, RATE), delta=1)


class MatchTest(unittest.TestCase):

    def test_reaches_target_without_limiting(self):
        x = tone(4000, 0.4)
        y, gain, lowered = L.match(x, RATE, 2 * L.level(x, RATE))
        self.assertAlmostEqual(gain, 2.0, places=6)
        self.assertEqual(lowered, 0.0)
        self.assertEqual(y.shape, x.shape)
        self.assertAlmostEqual(L.level(y, RATE), 2 * L.level(x, RATE), delta=2)

    def test_down(self):
        x = tone(20000, 0.4)
        y, gain, _ = L.match(x, RATE, L.level(x, RATE) / 4)
        self.assertAlmostEqual(gain, 0.25, places=6)
        self.assertLessEqual(np.abs(y).max(), 5001)

    def test_gain_cap(self):
        x = tone(100, 0.4)
        _, gain, _ = L.match(x, RATE, 10000)
        self.assertAlmostEqual(gain, 10 ** (L.MAX_GAIN_DB / 20), places=6)

    def test_limiter_holds_the_ceiling_and_leaves_the_rest(self):
        body = tone(6000, 1.0)
        x = body.copy()
        x[16000:16010] = 30000                               # a short spike in the middle
        y, gain, lowered = L.match(x, RATE, 2 * L.level(body, RATE))
        self.assertGreater(gain, 1.9)
        self.assertLessEqual(np.abs(y.astype(int)).max(), int(L.CEILING * L.FULL) + 1)
        self.assertGreater(lowered, 0.0)
        self.assertLess(lowered, 0.02)                       # only around the spike (+- 4 x HOLD)
        far = slice(0, 15000)
        np.testing.assert_allclose(y[far], np.round(x[far] * gain), atol=1)

    def test_silence_and_shapes(self):
        z = np.zeros((2, 100), np.int16)
        y, gain, lowered = L.match(z, RATE, 1000)
        self.assertEqual((y.shape, gain, lowered), ((2, 100), 1.0, 0.0))
        x = np.stack([tone(3000, 0.2), tone(1000, 0.2)])
        y, _, _ = L.match(x, RATE, 2 * L.level(x, RATE))
        self.assertEqual(y.shape, x.shape)
        self.assertEqual(y.dtype, np.int16)


if __name__ == '__main__':
    unittest.main()
