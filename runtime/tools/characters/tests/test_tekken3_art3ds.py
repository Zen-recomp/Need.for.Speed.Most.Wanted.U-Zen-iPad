"""Unit tests of ttt2char.tekken3.art3ds (a Tekken 3 fighter's pictures from his optional 3DS game) on made-up data
only: a made-up figure with a light rim on a made-up sheet, in a made-up 2D picture object of a made-up card image
(identity by size and hash, the fallback to the Tekken 3 portrait), his cut-out, enlargement and head close-up, the
importer's picture source taking them, art.py framing the small faces from the head close-up and the pack keeping a
copy of it for shared/. No game files.

    python3 -m unittest tools/characters/tests/test_tekken3_art3ds.py
"""
import hashlib
import os
import shutil
import sys
import tempfile
import types
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

from ttt2char import InputError, pack, shared       # noqa: E402
from ttt2char.convert import art                    # noqa: E402
from ttt2char.tekken3 import art3ds, importer3      # noqa: E402

import test_ctr_container as TC  # noqa: E402
import test_ctr_iobj as TI  # noqa: E402

RED = (200, 30, 20)
RIM = (250, 248, 240)


def figure(h=30, w=40, rim=2):
    """A made-up figure: an opaque red ellipse, a light half-transparent rim `rim` pixels wide round it, a light
    half-transparent spot inside it (a highlight, not a rim), on clear pixels."""
    y, x = np.mgrid[0:h, 0:w]
    r = np.hypot((x - w / 2 + 0.5) / (w / 2 - rim - 2), (y - h / 2 + 0.5) / (h / 2 - rim - 2))
    out = np.zeros((h, w, 4), np.uint8)
    body = r <= 1
    ring = (r > 1) & (r <= 1 + rim / (h / 2 - rim - 2))
    out[body] = RED + (255,)
    out[ring] = RIM + (120,)
    out[h // 2, w // 2] = (255, 255, 255, 150)
    return out, body, ring


def mixed_edge(size=48):
    """A red disc whose outermost opaque ring is a mix of red and the rim's colour (alpha 200, a quarter red), and a
    half-transparent rim ring round it; -> picture, disc, the mixed ring, the rim ring."""
    y, x = np.mgrid[0:size, 0:size]
    r = np.hypot(x - size / 2 + 0.5, y - size / 2 + 0.5)
    out = np.zeros((size, size, 4), np.uint8)
    disc, mix, ring = r <= 14, (r > 14) & (r <= 16), (r > 16) & (r <= 18)
    out[disc] = RED + (255,)
    out[mix] = tuple(int(round(0.25 * a + 0.75 * b)) for a, b in zip(RED, RIM)) + (200,)
    out[ring] = RIM + (100,)
    return out, disc, mix, ring


def creature(h=120, w=100):
    """A made-up creature: a head (a disc 40 wide, its top at row 10) on a body (a wide ellipse below), a thin claw
    standing up beside the head (apart from it, in the head's band), opaque on clear pixels."""
    y, x = np.mgrid[0:h, 0:w]
    out = np.zeros((h, w, 4), np.uint8)
    head = np.hypot(x - 60, y - 30) <= 20
    body = np.hypot((x - 50) / 40.0, (y - 85) / 34.0) <= 1
    claw = (x >= 10) & (x < 16) & (y >= 14) & (y < 60)
    out[head | body | claw] = RED + (255,)
    return out, head


class RimTest(unittest.TestCase):
    def test_rim_colour(self):
        pic, _, _ = figure()
        np.testing.assert_allclose(art3ds.rim_colour(pic), RIM)
        self.assertEqual(list(art3ds.rim_colour(np.zeros((4, 4, 4), np.uint8))), [255.0] * 3)

    def test_rim_taken_off(self):
        pic, body, ring = figure()
        out = art3ds.unmixed(pic)
        self.assertTrue((out[ring, 3] == 0).all())
        np.testing.assert_array_equal(out[body & (pic[..., 3] == 255)], pic[body & (pic[..., 3] == 255)])
        np.testing.assert_array_equal(out[15, 20], (255, 255, 255, 150))     # (the inner light spot is his: kept)

    def test_mixed_edge_unmixed(self):
        pic, disc, mix, ring = mixed_edge()
        out = art3ds.unmixed(pic)
        self.assertTrue((out[ring, 3] == 0).all())                          # the rim: gone
        np.testing.assert_array_equal(out[disc], pic[disc])                 # him: as he is
        np.testing.assert_allclose(out[mix, 3], 0.25 * 200, atol=2)         # his share of the mixed pixels ...
        np.testing.assert_allclose(out[mix, :3], np.tile(RED, (int(mix.sum()), 1)), atol=2)   # ... in his colour
        light = (out[..., :3].min(-1) >= 200) & (out[..., 3] > 0)
        self.assertFalse(light.any())                                       # no light pixel left round him

    def test_own_soft_edge_kept(self):
        pic, body, ring = figure()
        pic[ring] = RED + (120,)                                            # (his own soft edge, no rim)
        np.testing.assert_array_equal(art3ds.unmixed(pic), pic)

    def test_light_part_learnt_by_depth(self):
        # a cream part of him (too near the rim's colour to tell) loses as much of its edge as the red parts' rim
        pic, disc, mix, ring = mixed_edge(64)
        cream = (np.mgrid[0:64, 0:64][1] < 32)
        pic[cream & (pic[..., 3] == 255)] = (245, 240, 225, 255)
        pic[cream & mix] = (248, 245, 235, 200)
        out = art3ds.unmixed(pic)
        self.assertTrue((out[ring & ~cream, 3] == 0).all())
        self.assertLessEqual(int(out[ring & cream, 3].max()), 2)            # (its rim learnt as clear)
        apart = np.mgrid[0:64, 0:64][1] < 28                                # (not where cream meets red)
        np.testing.assert_allclose(out[mix & cream & apart, 3], 50, atol=3)  # (as the red parts' share: 0.25)

    def test_clear_pixels_stay_clear(self):
        pic, _, _ = figure()
        pic[0, 0] = (90, 200, 90, 0)                                        # (a colour under a clear pixel)
        self.assertEqual(list(art3ds.unmixed(pic)[0, 0]), [0, 0, 0, 0])

    def test_depth(self):
        mask = np.zeros((9, 11), bool)
        mask[4, 5] = True
        d = art3ds.depth(mask, 3)
        self.assertEqual((d[4, 5], d[3, 4], d[2, 5], d[4, 3], d[4, 2]), (0, 1, 2, 2, 3))
        self.assertEqual((d[0, 0], d[4, 1]), (1, 2))                        # (outside the picture counts)

    def test_figure_colours(self):
        rgb = np.zeros((5, 5, 3), np.float32)
        known = np.zeros((5, 5), bool)
        rgb[2, 2], known[2, 2] = (10, 20, 30), True
        out = art3ds.figure_colours(rgb, known, reach=1)
        np.testing.assert_array_equal(out[1, 1], (10, 20, 30))
        np.testing.assert_array_equal(out[0, 0], (0, 0, 0))                # (beyond the reach)
        out = art3ds.figure_colours(rgb, known)
        np.testing.assert_array_equal(out[0, 4], (10, 20, 30))

    def test_opaque_box(self):
        pic, body, ring = figure()
        ys, xs = np.nonzero(body)
        self.assertEqual(art3ds.opaque_box(art3ds.unmixed(pic)),
                         (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
        with self.assertRaises(InputError):
            art3ds.opaque_box(np.zeros((4, 4, 4), np.uint8))


class EnlargedTest(unittest.TestCase):
    def test_size_and_no_colour_from_clear_pixels(self):
        pic = np.zeros((20, 20, 4), np.uint8)
        pic[..., :3] = (0, 255, 0)                                          # (green under the clear pixels)
        pic[5:15, 5:15] = RED + (255,)
        for size in ((80, 80), (50, 33), (17, 20)):
            out = art3ds.enlarged(pic, size)
            self.assertEqual(out.shape, (size[1], size[0], 4))
            seen = out[..., 3] >= 8
            self.assertLessEqual(int(out[..., 1][seen].max()), RED[1] + 8)    # no green fringe

    def test_doubling_keeps_flat_colour(self):
        pic = np.zeros((16, 16, 4), np.uint8)
        pic[...] = RED + (255,)
        np.testing.assert_allclose(art3ds.enlarged(pic, (64, 64)), np.tile(RED + (255,), (64, 64, 1)), atol=1)


class PortraitTest(unittest.TestCase):
    def test_placed_and_scaled(self):
        pic, body, _ = figure()
        ys, xs = np.nonzero(body)
        bh, bw = ys.max() + 1 - ys.min(), xs.max() + 1 - xs.min()
        out = art3ds.portrait(pic, (12, 7, 100))
        width = int(round(bw * 100 / bh))
        self.assertEqual(out.shape, (107, 12 + width, 4))
        self.assertTrue((out[:7, :, 3] == 0).all() and (out[:, :12, 3] == 0).all())
        x0, y0, x1, y1 = art3ds.opaque_box(out)
        self.assertLessEqual(abs(y0 - 7), 2)
        self.assertGreaterEqual(y1 - y0, 96)
        middle = out[7 + 30, 12 + width // 2]                         # (above the light spot)
        self.assertEqual(middle[3], 255)
        np.testing.assert_allclose(middle[:3], RED, atol=12)
        light = out[..., :3].min(-1) >= 200
        self.assertLess(int((light & (out[..., 3] > 0)).sum()), 30)    # (no light rim round him: the spot only)

    def test_cut_at_the_frame(self):
        pic, _, _ = figure()
        whole = art3ds.portrait(pic, (0, 0, 100))
        cut = art3ds.portrait(pic, (-10, -5, 100))
        self.assertEqual(cut.shape, (95, whole.shape[1] - 10, 4))
        np.testing.assert_array_equal(cut, whole[5:, 10:])

    def test_bad_place(self):
        pic, _, _ = figure()
        for place in ((0, 0, 0), (-1000, 0, 10), (0, -30, 10)):
            with self.assertRaises(ValueError):
                art3ds.portrait(pic, place)


class HeadTest(unittest.TestCase):
    def test_components(self):
        mask = np.zeros((5, 7), bool)
        mask[0:2, 0:2] = True
        mask[3:5, 4:7] = True
        mask[2, 2] = True                                                   # (diagonal: apart)
        labels, count = art3ds.components(mask)
        self.assertEqual(count, 3)
        self.assertEqual(sorted(np.bincount(labels.ravel())[1:]), [1, 4, 6])

    def test_head_face(self):
        pic, head = creature()
        x, y, chin = art3ds.head_face(pic)
        self.assertAlmostEqual(x, 60.0, delta=0.6)                         # (the head, not the claw beside it)
        self.assertAlmostEqual(chin, 41 / art3ds.HEAD_WIDTH, delta=0.5)
        self.assertAlmostEqual(y, 10 + art3ds.HEAD_EYES * chin, delta=0.6)
        with self.assertRaises(InputError):
            art3ds.head_face(np.zeros((4, 4, 4), np.uint8))

    def test_bust_frames_the_head(self):
        pic, head = creature()
        ex, ey, chin = art3ds.head_face(pic)
        out = art3ds.bust(pic)
        fx, fy, fc = art.OWN_BUST
        s = art3ds.BUST_SCALE
        self.assertEqual(out.shape[0], int(round(chin * s / fc)))
        solid = out[..., 3] >= 128
        # the head's top and its middle where OWN_BUST puts the face
        self.assertAlmostEqual(np.nonzero(solid.any(1))[0][0], fy * out.shape[0] - (ey - 10) * s, delta=2)
        row = solid[int(round(fy * out.shape[0]))]
        xs = np.nonzero(row)[0]
        xs = xs[xs > out.shape[1] * 0.3]                                    # (the head's row, not the claw's)
        self.assertAlmostEqual((xs.min() + xs.max() + 1) / 2.0, fx * out.shape[1], delta=2)
        self.assertEqual(out[..., 3].max(), 255)


def definition(pin=None, piece=1, place=(4, 6, 60)):
    d = types.SimpleNamespace(NAME='Made-up Fighter')
    d.LOOK_3DS = {'game': 'a made-up game', 'model': (3, '0' * 40)}
    if pin is not None:
        d.LOOK_3DS['art'] = {'picture': pin, 'piece': piece, 'place': place}
    return d


class OpenArtTest(unittest.TestCase):
    def setUp(self):
        fig, _, _ = figure()
        sheet = np.zeros((64, 64, 4), np.uint8)
        sheet[:8, :8] = (10, 200, 10, 255)
        sheet[20:50, 16:56] = fig
        self.figure = fig
        self.object = TI.make(sheet, [[(0, 0, 8, 8)], [(16, 20, 56, 50)]])
        index, data = TC.archive([TC.packed([(9, 0, b'a model part'), (8, 1, self.object)]), b'\0\0\0\0raw'])
        files = {'/a/one.idx': index, '/a/one.dat': data, '/x.bin': b'x' * 40}
        self.image = self.write(TC.ncsd(TC.ncch(files)))
        self.pin = (len(self.object), hashlib.sha1(self.object).hexdigest())

    def write(self, data, suffix='.3ds'):
        fd, path = tempfile.mkstemp(suffix=suffix)
        os.close(fd)
        self.addCleanup(os.unlink, path)
        with open(path, 'wb') as f:
            f.write(data)
        return path

    def open(self, path, d):
        logs = []
        return art3ds.open_art(path, d, log=logs.append), logs

    def test_nothing_asked(self):
        self.assertEqual(self.open('', definition(self.pin)), (None, []))
        self.assertEqual(self.open(self.image, definition()), (None, []))

    def test_found_by_hash(self):
        out, logs = self.open(self.image, definition(self.pin))
        np.testing.assert_array_equal(out.portrait, art3ds.portrait(self.figure, (4, 6, 60)))
        np.testing.assert_array_equal(out.bust, art3ds.bust(self.figure))
        self.assertEqual(len(logs), 1)
        self.assertIn('40x30', logs[0])

    def test_other_picture_keeps_tekken3(self):
        for pin in ((self.pin[0], '1' * 40), (self.pin[0] + 1, self.pin[1])):
            out, logs = self.open(self.image, definition(pin))
            self.assertIsNone(out)
            self.assertEqual(len(logs), 1)
            self.assertIn('keeps his Tekken 3 portrait', logs[0])

    def test_wrong_piece_keeps_tekken3(self):
        out, logs = self.open(self.image, definition(self.pin, piece=5))
        self.assertIsNone(out)
        self.assertIn('keeps his Tekken 3 portrait', logs[0])

    def test_not_an_image(self):
        out, logs = self.open(self.write(b'no card image here' * 40), definition(self.pin))
        self.assertIsNone(out)
        self.assertEqual(len(logs), 1)
        self.assertIn('keeps his Tekken 3 portrait', logs[0])


class SourceTest(unittest.TestCase):
    """The importer's picture source: 'portrait' (whole or a part) from the 3DS picture when there is one, everything
    else (and everything without one) from Tekken 3's pictures; the head close-up from the 3DS picture or none."""

    class Pictures:
        def __init__(self):
            self.asked = []

        def picture(self, key):
            self.asked.append(key)
            return np.full((2, 2, 4), 9, np.uint8)

    def source(self, art=None, bust=None):
        s = importer3.Source(None, None)
        s._pictures = self.Pictures()
        s.art = None if art is None else types.SimpleNamespace(portrait=art, bust=bust)
        return s

    def test_tekken3_without_art(self):
        s = self.source()
        s.picture('portrait')
        s.picture('portrait@0,0,4,4')
        self.assertEqual(s._pictures.asked, ['portrait', 'portrait@0,0,4,4'])
        self.assertIsNone(s.own_bust())

    def test_art_for_the_portrait(self):
        art = np.arange(5 * 6 * 4, dtype=np.uint8).reshape(5, 6, 4)
        s = self.source(art, art[:2])
        whole = s.picture('portrait')
        np.testing.assert_array_equal(whole, art)
        whole[...] = 0
        np.testing.assert_array_equal(s.picture('portrait'), art)          # (a copy each time)
        part = s.picture('portrait@-1,2,3,7')
        self.assertEqual(part.shape, (5, 4, 4))
        np.testing.assert_array_equal(part[:3, 1:], art[2:5, 0:3])
        self.assertTrue((part[3:] == 0).all() and (part[:, 0] == 0).all())
        s.picture('name')
        s.picture('costume1')
        self.assertEqual(s._pictures.asked, ['name', 'costume1'])
        bust = s.own_bust()
        np.testing.assert_array_equal(bust, art[:2])
        bust[...] = 0
        np.testing.assert_array_equal(s.own_bust(), art[:2])               # (a copy each time)


class FakeSource:
    """A picture source of made-up pictures by key, with or without an own bust picture."""

    game = 'tekken3'

    def __init__(self, own=None, has=True):
        self.pics = {'portrait': np.full((60, 40, 4), 50, np.uint8), 'name': np.full((8, 20, 4), 200, np.uint8)}
        self.pics['portrait'][..., 3] = 255
        if has:
            self.own_bust = lambda: own

    def picture(self, key):
        return self.pics[key].copy()


def fake_definition():
    return types.SimpleNamespace(NAME='Made-up Fighter', CODE='mup',
                                 ART={'bust': ('portrait', (20, 15, 10)), 'body': ('portrait', (20, 15, 12)),
                                      'name': 'name'})


class OwnBustTest(unittest.TestCase):
    """art.Sources frames the small faces from a source's own bust picture (its face at OWN_BUST) when it gives
    one, else as the definition's ART says; the pack keeps a copy for shared/ (shared.OWN_BUST)."""

    def own(self):
        pic = np.zeros((100, 80, 4), np.uint8)
        pic[..., 0], pic[..., 3] = 120, 255
        return pic

    def test_sources_take_the_own_bust(self):
        d = fake_definition()
        s = art.Sources(FakeSource(self.own()), d)
        self.assertEqual(s.pictures['bust'].shape, (100, 80, 4))
        fx, fy, fc = art.OWN_BUST
        np.testing.assert_allclose(s.faces['bust'], (fx * 80, fy * 100, fc * 100))
        self.assertEqual(s.pictures['body'].shape, (60, 40, 4))
        self.assertEqual(s.faces['body'], (20, 15, 12))

    def test_sources_without_one(self):
        d = fake_definition()
        other = FakeSource(self.own())
        other.game = 'another game'                                         # (only OWN_BUSTS games' sources)
        self.assertIsNone(art.own_bust(other))
        self.assertNotIn('%s/%s' % (pack.SOURCE, shared.OWN_BUST),
                         shared.source_files(other, d, types.SimpleNamespace(kinds={})))
        for source in (FakeSource(None), FakeSource(has=False)):
            s = art.Sources(source, d)
            self.assertEqual(s.pictures['bust'].shape, (60, 40, 4))
            self.assertEqual(s.faces['bust'], (20, 15, 10))

    def test_pack_copy(self):
        d = fake_definition()
        clips = types.SimpleNamespace(kinds={})
        plain = shared.source_files(FakeSource(has=False), d, clips)
        self.assertEqual(shared.source_files(FakeSource(None), d, clips), plain)
        files = shared.source_files(FakeSource(self.own()), d, clips)
        name = '%s/%s' % (pack.SOURCE, shared.OWN_BUST)
        self.assertEqual(set(files) - set(plain), {name})
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        for key, data in plain.items():
            os.makedirs(os.path.dirname(os.path.join(folder, key)), exist_ok=True)
            with open(os.path.join(folder, key), 'wb') as f:
                f.write(data)
        self.assertIsNone(self._pack_source(folder, d).own_bust())
        with open(os.path.join(folder, name), 'wb') as f:
            f.write(files[name])
        np.testing.assert_array_equal(self._pack_source(folder, d).own_bust(), self.own())

    def _pack_source(self, folder, d):
        s = shared.PackSource.__new__(shared.PackSource)
        s.folder, s.game = os.path.join(folder, pack.SOURCE), 'tekken3'
        return s


if __name__ == '__main__':
    unittest.main()
