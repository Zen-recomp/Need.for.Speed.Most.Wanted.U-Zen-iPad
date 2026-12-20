"""Tekken 3 pictures (tekken3/pictures3.py): made-up TIMs (8 bits with a CLUT, 4 bits without), transparency, the
smooth upscale (the dither's specks blended, brightness edges kept), the screen mode's pixel shape and the portrait's
shown part from a made-up program, the fade on the sides where the fighter is cut off, the name graphic, the renders
hook and parts; art.py's Tekken 3 switches (no backdrop ghost in cut-outs, the select screen's own framing).

    python3 -m unittest discover tools/characters/tests -p 'test_tekken3_pictures.py'
"""
import os
import struct
import sys
import types
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

from ttt2char import InputError                     # noqa: E402
from ttt2char.tekken3 import bns, pictures3 as P    # noqa: E402
import test_tekken3_exe as TE                       # noqa: E402

RED, GREEN, WHITE = 0x001F, 0x03E0, 0x7FFF


def tim(pixels, bpp, clut=None, at=(0, 0)):
    """A TIM's bytes: pixels (h, w) palette values (4 or 8 bits) or 15-bit colours (16), CLUT colours or None."""
    pixels = np.asarray(pixels)
    h, w = pixels.shape
    per = {4: 4, 8: 2, 16: 1}[bpp]
    bits = 16 // per
    words = np.zeros((h, w // per), np.uint16)
    for k in range(per):
        words |= (pixels[:, k::per].astype(np.uint16) & ((1 << bits) - 1)) << (bits * k)
    out = struct.pack('<II', 0x10, {4: 0, 8: 1, 16: 2}[bpp] | (8 if clut is not None else 0))
    if clut is not None:
        c = np.asarray(clut, '<u2')
        out += struct.pack('<I4H', 12 + 2 * len(c), 0, 480, len(c), 1) + c.tobytes()
    return out + struct.pack('<I4H', 12 + words.size * 2, at[0], at[1], w // per, h) + words.astype('<u2').tobytes()


def program(width=384, height=480, shown=(2, 20, 12)):
    """A made-up Tekken 3 program (exe.Exe) with a boot screen mode width x height and a portrait draw showing
    shown = (first row, rows, width)."""
    f = TE.FakeExe(size=0xA1000)
    f.put(P.SCREEN_MODE + 8, '2H', width, height)
    for key, value in zip(('first', 'rows', 'width'), shown):
        f.put(P.PORTRAIT_DRAW[key], 'I', 0x09 << 26 | 4 << 21 | 4 << 16 | value)        # addiu a0, a0, value
    return f.exe()


def figure(h=24, w=12):
    """An 8-bit portrait: background 0, a body cut off at the right and bottom (colour 1), an eye (2)."""
    px = np.zeros((h, w), np.uint8)
    px[6:, 3:] = 1
    px[9:11, 7:9] = 2
    return px


class Colours(unittest.TestCase):
    def test_15_bit(self):
        out = P.colours([0, RED, GREEN, WHITE, 0x8000])
        self.assertEqual(out[:, 3].tolist(), [0, 255, 255, 255, 255])        # only 0x0000 is transparent
        self.assertEqual(out[1, :3].tolist(), [255, 0, 0])
        self.assertEqual(out[2, :3].tolist(), [0, 255, 0])
        self.assertEqual(out[4, :3].tolist(), [0, 0, 0])

    def test_8_bit_with_clut(self):
        t = P.tim_of(tim(figure(), 8, [0, RED, WHITE] + [0] * 253))
        rgba = P.tim_rgba(t)
        self.assertEqual(rgba.shape, (24, 12, 4))
        self.assertEqual(rgba[0, 0].tolist(), [0, 0, 0, 0])
        self.assertEqual(rgba[7, 4].tolist(), [255, 0, 0, 255])
        self.assertEqual(rgba[9, 7].tolist(), [255, 255, 255, 255])

    def test_4_bit_without_clut(self):
        px = np.array([[0, 1, 2, 15], [15, 0, 0, 3]])
        rgba = P.tim_rgba(P.tim_of(tim(px, 4)))
        self.assertEqual(rgba[0, :, 0].tolist(), [0, 17, 34, 255])
        self.assertEqual(rgba[:, :, 3].tolist(), [[0, 255, 255, 255], [255, 0, 0, 255]])

    def test_16_bit(self):
        rgba = P.tim_rgba(P.tim_of(tim([[RED, 0]], 16)))
        self.assertEqual(rgba[0].tolist(), [[255, 0, 0, 255], [0, 0, 0, 0]])

    def test_not_a_tim(self):
        with self.assertRaises(InputError):
            P.tim_of(b'\x11\0\0\0' + bytes(40))
        with self.assertRaises(InputError):
            P.tim_of(tim(figure(), 8, [0, RED] + [0] * 254)[:100])


class Portrait(unittest.TestCase):
    def setUp(self):
        self.small = P.tim_rgba(P.tim_of(tim(figure(), 8, [0, RED, WHITE] + [0] * 253)))

    def test_cut_sides(self):
        self.assertEqual(P.cut_sides(self.small), ['right', 'bottom'])

    def test_upscale(self):
        big = P.upscale(self.small, 4)
        self.assertEqual(big.shape, (96, 48, 4))
        self.assertEqual(big[0, 0, 3], 0)                     # background stays transparent
        self.assertGreater(big[80, 30, 3], 250)               # the body stays opaque
        self.assertEqual(big[80, 30, :3].tolist(), [255, 0, 0])
        edge = big[60, 8:16]                                  # across the body's left edge: no dark fringe
        seen = edge[edge[:, 3] > 8]
        self.assertTrue((seen[:, 0] > 240).all() and (seen[:, 1:3] < 16).all())
        self.assertTrue(np.all(np.diff(edge[:, 3].astype(int)) >= -2))    # alpha rises into the body

    def test_fade(self):
        big = P.upscale(self.small, 4)
        faded = P.fade_cut(big, 8, ['right', 'bottom'])
        self.assertEqual(faded[-1, 30, 3], round(big[-1, 30, 3] * 0.5 / 8))
        self.assertEqual(faded[80, -1, 3], round(big[80, -1, 3] * 0.5 / 8))
        self.assertEqual(faded[60, 30].tolist(), big[60, 30].tolist())    # inside: as it was
        self.assertEqual(P.fade_cut(big, 8, []).tolist(), big.tolist())

    def test_portrait(self):
        out = P.portrait(tim(figure(96, 48), 8, [0, RED, WHITE] + [0] * 253), factor=2)
        self.assertEqual(out.shape, (192, 96, 4))
        self.assertLess(out[-1, 40, 3], 16)                    # faded at the bottom and right
        self.assertLess(out[100, -1, 3], 16)
        self.assertGreater(out[100, 40, 3], 250)               # whole inside
        self.assertEqual(out[0, 0, 3], 0)


class Name(unittest.TestCase):
    def test_found_by_place(self):
        letters = np.array([[0, 1, 1, 0], [10, 1, 5, 0]])
        tims = [P.tim_of(tim(figure(), 8, [0] * 256)), P.tim_of(tim(letters, 4, at=P.NAME_RECT))]
        out = P.name_picture(tims, factor=2)
        self.assertEqual(out.shape, (4, 8, 4))
        self.assertEqual(out[0, 2].tolist(), [255, 255, 255, 255])
        self.assertEqual(out[2, 0, 0], 255 - 9 * 12)
        self.assertEqual(out[0, 0, 3], 0)

    def test_missing(self):
        with self.assertRaises(InputError):
            P.name_picture([P.tim_of(tim([[1, 2, 3, 4]], 4, at=(64, 0)))])


class Keys(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(P.parse('portrait'), ('portrait', None))
        self.assertEqual(P.parse('costume2@1,2,30,40'), ('costume2', (1, 2, 30, 40)))
        for bad in ('Portrait', 'portrait@1,2', 'costume@5,5,5,9', 7):
            with self.assertRaises(ValueError):
                P.parse(bad)

    def test_crop(self):
        img = np.arange(4 * 5 * 4, dtype=np.uint8).reshape(4, 5, 4)
        part = P.crop(img, (-1, 1, 3, 3))
        self.assertEqual(part.shape, (2, 4, 4))
        self.assertEqual(part[:, 0].tolist(), [[0] * 4] * 2)
        self.assertEqual(part[:, 1:].tolist(), img[1:3, 0:3].tolist())


class Pictures(unittest.TestCase):
    def setUp(self):
        slot = 7
        portrait = tim(figure(), 8, [0, RED, WHITE] + [0] * 253)
        textures = tim(figure(), 8, [0] * 256) + tim(np.array([[1, 2, 3, 0]] * 2), 4, at=P.NAME_RECT)
        container = _container([textures, b'x'])
        copies = {'made': 0}

        class Copy:
            archive = types.SimpleNamespace(portrait=lambda grid: portrait if grid == 3 else b'')
            exe = program()

            def bns(self, n):
                return container if n == bns.slot_entry(slot, 'container') else b''

        def render():
            copies['made'] += 1
            return np.full((10, 6, 4), 200, np.uint8)

        self.copies = copies
        self.pics = P.Pictures(Copy(), 3, slot, renders={'costume1': render})

    def test_keys(self):
        self.assertEqual(self.pics.game, 'tekken3')
        wide = round(12 * P.display_aspect(program()) * P.UPSCALE)
        self.assertEqual(self.pics.picture('portrait').shape, (20 * P.UPSCALE, wide, 4))    # rows 2..21, wider
        self.assertEqual(self.pics.picture('name').shape, (2 * P.UPSCALE, 4 * P.UPSCALE, 4))
        self.assertEqual(self.pics.picture('portrait@0,0,8,4').shape, (4, 8, 4))

    def test_renders_made_once(self):
        self.assertEqual(self.pics.picture('costume1').shape, (10, 6, 4))
        self.assertEqual(self.pics.picture('costume1@0,0,3,3').shape, (3, 3, 4))
        self.assertEqual(self.copies['made'], 1)
        a = self.pics.picture('costume1')
        a[:] = 0
        self.assertEqual(self.pics.picture('costume1')[0, 0, 0], 200)      # (a copy each time)

    def test_no_render_yet(self):
        with self.assertRaises(InputError):
            self.pics.picture('costume2')


class Display(unittest.TestCase):
    """The screen mode's pixel shape and the portrait's shown part, read from the program."""

    def test_aspect(self):
        ratio = P.SQUARE_CLOCK / P.GPU_CLOCK
        self.assertAlmostEqual(P.display_aspect(program(384, 480)), 7 * ratio)           # 1.6: wider than tall
        self.assertAlmostEqual(P.display_aspect(program(640, 480)), 4 * ratio)
        self.assertAlmostEqual(P.display_aspect(program(320, 240)), 8 * ratio / 2)       # lines twice as tall
        self.assertAlmostEqual(P.display_aspect(program(256, 240)), 10 * ratio / 2)

    def test_shown(self):
        self.assertEqual(P.portrait_shown(program(shown=(20, 200, 120))), (20, 200, 120))

    def test_not_the_program(self):
        f = TE.FakeExe(size=0xA1000)
        with self.assertRaises(InputError):
            P.display_aspect(f.exe())
        with self.assertRaises(InputError):
            P.portrait_shown(f.exe())

    def test_wider_and_shown_part(self):
        pic = tim(figure(96, 48), 8, [0, RED, WHITE] + [0] * 253)
        self.assertEqual(P.upscale(P.tim_rgba(P.tim_of(pic)), 4, 1.5).shape, (384, 288, 4))
        out = P.portrait(pic, factor=2, aspect=1.5, shown=(4, 80, 40))
        self.assertEqual(out.shape, (160, 120, 4))
        with self.assertRaises(InputError):
            P.portrait(pic, factor=2, shown=(100, 10, 48))


class Denoise(unittest.TestCase):
    """The smoothing before the upscale: a speck of the field's brightness and another hue blends in, a speck of
    another brightness and a brightness step stay."""

    def field(self, speck):
        p = np.zeros((9, 9, 4), np.float32)
        p[...] = (0.8, 0.5, 0.15, 1.0)
        p[4, 4, :3] = speck
        return p

    def test_hue_speck_blends(self):
        level = float(np.dot((0.8, 0.5, 0.15), P.LUMA))
        p = self.field((level,) * 3)                                    # grey, as bright as the field
        before = np.abs(p[4, 4, :3] - p[0, 0, :3]).max()
        after = np.abs(P.denoise(p)[4, 4, :3] - p[0, 0, :3]).max()
        self.assertLess(after, 0.3 * before)

    def test_bright_speck_and_edge_stay(self):
        p = self.field((0.05, 0.05, 0.05))                              # dark: another brightness
        self.assertLess(np.abs(P.denoise(p)[4, 4, :3] - 0.05).max(), 0.02)
        step = np.zeros((8, 8, 4), np.float32)
        step[..., 3] = 1.0
        step[:, 4:, :3] = 1.0
        out = P.denoise(step)
        self.assertLess(out[:, 3, :3].max(), 0.02)
        self.assertGreater(out[:, 4, :3].min(), 0.98)


class ArtSwitches(unittest.TestCase):
    """convert/art.py for Tekken 3 only: compose's backdrop 'clear' (no ghost of the title's fighters round his
    picture in cut-outs, panels kept) and the select screen's own framing (ART 'select')."""

    def setUp(self):
        from ttt2char.convert import art
        self.art = art

    def stack(self, cut_out):
        n, h, w = 8, 24, 24
        others = np.zeros((n, h, w, 4), np.float32)
        if cut_out:
            for i in range(n):
                others[i, :6] = (0.04 * i, 0.03 * i, 0.02, 1.0)        # every fighter's dark hair at the top
                others[i, 6:, 2 * i:2 * i + 8] = (0.7, 0.5, 0.3, 1.0)  # bodies in other places
        else:
            others[:, :, :] = (0.1, 0.1, 0.1, 1.0)                     # a dark panel, its corner cut in all
            others[:, :3, :3, 3] = 0.0
            for i in range(n):
                others[i, 8:20, 4 + i:12 + i, :3] = (0.7, 0.5, 0.3)
        return others

    def test_no_ghost_in_cut_outs(self):
        art = self.art
        mine = np.zeros((24, 24, 4), np.float32)
        mine[12:, 8:16] = (0.9, 0.5, 0.1, 1.0)                          # him low down: nothing at the top
        others = self.stack(cut_out=True)
        self.assertGreater(art.compose(others, mine)[2, 12, 3], 0.9)   # (the ghost other games keep)
        out = art.compose(others, mine, backdrop='clear')
        self.assertEqual(out[2, 12, 3], 0.0)
        self.assertGreater(out[16, 12, 3], 0.9)
        self.assertEqual(art.BACKDROPS.get('tekken3'), 'clear')
        self.assertIsNone(art.BACKDROPS.get('tekken7'))

    def test_panel_kept(self):
        art = self.art
        mine = np.zeros((24, 24, 4), np.float32)
        mine[12:, 8:16] = (0.9, 0.5, 0.1, 1.0)
        others = self.stack(cut_out=False)
        self.assertTrue(np.allclose(art.compose(others, mine, backdrop='clear'), art.compose(others, mine)))

    def sources(self, game):
        art = self.art
        img = np.zeros((40, 30, 4), np.uint8)
        img[..., 3] = 255
        img[..., 0] = np.arange(40, dtype=np.uint8)[:, None] * 6
        source = types.SimpleNamespace(game=game, picture=lambda key: img.copy())
        d = types.SimpleNamespace(ART={'bust': ('p', (15, 10, 8)), 'body': ('p', (15, 10, 8)),
                                       'select': ('p', (15, 25, 4)), 'name': 'p'})
        return art.Sources(source, d)

    def test_select_framing(self):
        art = self.art
        mine, other = self.sources('tekken3'), self.sources('elsewhere')
        self.assertIn('select', mine.pictures)
        self.assertNotIn('select', other.pictures)
        w, h = art.PORTRAIT_SIZE
        rng = np.random.default_rng(1)
        others = rng.random((3, h, w, 4)).astype(np.float32)
        others[..., 3] = 1.0
        fade = np.ones((h, w), np.float32)
        expect = art.compose(others, mine.framed(art.FACE_PORTRAIT[:3] + ('select',), w, h), fade, backdrop='clear')
        self.assertTrue(np.array_equal(art.portrait(mine, others, False, fade), expect))
        body = art.compose(others, mine.framed(art.FACE_PORTRAIT, w, h), fade, backdrop='clear')
        self.assertFalse(np.array_equal(expect, body))
        self.assertTrue(np.array_equal(art.portrait(other, others, False, fade),
                                       art.compose(others, other.framed(art.FACE_PORTRAIT, w, h), fade)))


def _container(parts):
    head = struct.pack('<I', len(parts))
    at = 4 + 8 * len(parts)
    body = b''
    for p in parts:
        head += struct.pack('<II', at + len(body), len(p))
        body += p + bytes(-len(p) % 4)
    return head + body


class ChooserFit(unittest.TestCase):
    """importer3.fit_chooser: a wide render made tall enough (a faint pixel above him) that art.costume_previews'
    scale to art.COSTUME_HEIGHT keeps all of him inside the chooser's width."""

    def setUp(self):
        from ttt2char.convert import art
        from ttt2char.tekken3 import importer3
        self.art, self.fit = art, importer3.fit_chooser

    def render(self, w, h, pad=5):
        img = np.zeros((h + 2 * pad, w + 2 * pad, 4), np.uint8)
        img[pad:pad + h, pad:pad + w] = (200, 120, 40, 255)
        return img

    def test_wide_render_fits(self):
        art = self.art
        img = self.render(90, 100)
        out = self.fit(img, (124, 304), margin=4)
        cut = art.cut_out(out)
        width = cut.shape[1] * art.COSTUME_HEIGHT * 304 / cut.shape[0]
        self.assertLessEqual(width, 124 - 8 + 1)
        self.assertTrue((out[-105:-5, 5:95] == img[5:105, 5:95]).all())          # his feet stay at the bottom
        faint = out[..., 3] == art.CUT_ALPHA
        self.assertEqual(faint.sum(), 1)
        self.assertTrue((out[faint][0, :3] == 0).all())

    def test_tall_render_unchanged(self):
        img = self.render(30, 100)
        self.assertIs(self.fit(img, (124, 304)), img)
        self.assertIs(self.fit(img, None), img)


if __name__ == '__main__':
    unittest.main()
