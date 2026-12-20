"""A Tekken 3 fighter's pictures for convert/art.py: picture(key) -> an (H, W, 4) uint8 RGBA array (the keys are the
definition's ART values). Everything is read from the player's disc image at import time.

Keys:
    'portrait'                  the select and VS screens' portrait of the fighter's select-grid cell (an 8-bit TIM
                                in TEKKEN3.BNS, bns.Archive.portrait): the part the game shows, as wide as it shows it
                                (display_aspect()), UPSCALE times taller (upscale()), the sides where the fighter is
                                cut off faded out (fade_cut())
    'name'                      the fights' name graphic: the costume's texture TIM at NAME_RECT, 4 bits a pixel
                                without colours of its own: drawn here light inside, darker towards the outline
                                (name_shades), upscaled
    'costume<n>'                the costume chooser's picture of costume n: Tekken 3 has none, so these are renders
                                of the fighter's model given to Pictures (renders=) by whoever makes them (the pack's
                                model rendered on a transparent background: art.cut_out takes it from there)
    '<key>@x0,y0,x1,y1'         the part of one of them from (x0, y0) to (x1, y1) (pixels of the picture as returned,
                                the end not included)

The portrait is the only artwork of a fighter on the disc: a small 8-bit picture (a CLUT of 256 15-bit colours). The
game draws it as a textured sprite, so colour 0x0000 is transparent (the PlayStation's rule: the background), every
other colour opaque. art.py scales a source picture to each of its sizes by where the face is (the definition's ART
face positions, measured in pixels of the pictures as returned here); upscaling here first with a filter made for it
keeps art.py's own resampling a downscale, which it does well.

How the game shows the portrait (read from the player's program at import, never stored): the select screen draws
it 1:1 into its frame buffer (the 'addiu' immediates at PORTRAIT_DRAW: its first row shown, how many rows, its width)
in the screen mode the program sets at boot (SCREEN_MODE: GsInitGraph's width and height). That mode's pixels are not
square: the GPU's dot clock is its video clock divided by a step chosen from the frame buffer's width (DOT_DIVIDERS, as
the library's PutDispEnv chooses it), and a frame buffer taller than 256 lines is shown interlaced (480 lines). On a
4:3 NTSC picture, square pixels at 480 lines come at SQUARE_CLOCK: a pixel is divider * SQUARE_CLOCK / GPU_CLOCK times
as wide as tall (half that without interlace: each line two of the 480 tall). The art was drawn for that (faces look
right only so): the picture returned here is that much wider than the TIM.

The upscale (upscale()), premultiplied (transparent pixels give no colour to their neighbours): a light edge-keeping
smoothing of the dither of the 8-bit colours (a bilateral filter), doublings that interpolate along the edges (each
new pixel by a cubic along the direction in which its neighbourhood changes least, or a blend of two by how much it
changes along each, after the description of directional cubic convolution interpolation, Zhou, Shen and Fang 2012),
a Lanczos resize to the size asked for, a light unsharp mask. The bilateral filter's range is the difference in
brightness (or a quarter of the difference in colour, whichever is larger): the 8-bit colours dither the skin with
specks of its own brightness and another hue, which a TV blends and which an upscale would otherwise
grow into blobs; outlines are brightness steps and stay.

TIM (PlayStation texture image), little-endian: u32 0x10, u32 flags (bits 0-1: 0 = 4 bits, 1 = 8 bits, 2 = 15 bits a
pixel; bit 3: a CLUT follows), [u32 size, u16 x, y, w, h, CLUT colours], u32 size, u16 x, y, w (in 16-bit words),
h, the pixels (model3.tims reads them). A 15-bit colour: bits 0-4 red, 5-9 green, 10-14 blue, 15 the
semi-transparency flag.

Written for this project from the files themselves (no third-party code).
"""
import re

import numpy as np
from PIL import Image

from .. import InputError
from . import bns, model3
from .disc import ASK

UPSCALE = 4                     # the picture returned: rows per row of the portrait (and of the name)
DENOISE = (1.4, 0.06, 3)        # the bilateral smoothing before upscaling: (spatial sigma, range sigma, radius)
DENOISE_HUE = 0.25              # ... its range: the brightness difference, or this times the colour difference
LUMA = (0.2126, 0.7152, 0.0722) # the brightness of an RGB colour (Rec. 709 weights)
EDGE_RATIO = 1.15               # a doubling interpolates along one direction when the other changes this much more
EDGE_POWER = 5                  # ... else blends both by 1 / (1 + change ** EDGE_POWER) (changes in 0..255 units)
SHARPEN = (2.0, 0.35)           # the unsharp mask after the resize: (Gaussian radius in output pixels, amount)
CUT_SHARE = 0.1                 # a side of the portrait at least this share opaque is where the fighter is cut off
FADE = 10                       # ... and fades out over this many portrait pixels towards it
# where the program says how the portrait is shown (see the module's text): its boot screen mode (the screen modes'
# table, entry 0: u16 width at +8, u16 height at +0xA), and the portrait's draw ('addiu' instructions whose immediates
# are its first row shown, the rows drawn, its width on screen)
SCREEN_MODE = 0x800B0E40
PORTRAIT_DRAW = {'first': 0x80051DF4, 'rows': 0x80051E30, 'width': 0x80051E20}
DOT_DIVIDERS = ((281, 10), (353, 8), (401, 7), (561, 5), (None, 4))    # (frame buffer width below, divider)
INTERLACED_FROM = 257           # frame buffers this tall or taller are shown interlaced
GPU_CLOCK = 53.693175           # MHz: the PlayStation GPU's video clock (NTSC)
SQUARE_CLOCK = 12.272727        # MHz: the pixel rate of square pixels on a 4:3 480-line NTSC picture
NAME_RECT = (80, 0)             # the name graphic's TIM in the costume's textures: its VRAM place (x, y)
TEXTURE_PART = 0                # the slot container's part with the costume's textures (TIMs)
KEY = re.compile(r'^(?P<name>[a-z]+[0-9]*)(?:@(?P<box>-?\d+,-?\d+,-?\d+,-?\d+))?$')


def colours(words):
    """15-bit PlayStation colours (uint16 array) -> (..., 4) uint8 RGBA; 0x0000 is transparent."""
    w = np.asarray(words, np.uint16)
    out = np.empty(w.shape + (4,), np.uint8)
    for c, at in enumerate((0, 5, 10)):
        v = ((w >> at) & 31).astype(np.uint8)
        out[..., c] = v << 3 | v >> 2
    out[..., 3] = np.where(w == 0, 0, 255)
    return out


def indices(tim):
    """The pixel values of a 4- or 8-bit TIM (model3.Tim) -> (h, w) uint8."""
    words = tim.image.astype(np.uint16)
    per = {4: 4, 8: 2}.get(tim.bpp)
    if per is None:
        raise ValueError('a %d-bit TIM has no palette indices' % tim.bpp)
    bits = 16 // per
    out = np.zeros((words.shape[0], words.shape[1] * per), np.uint8)
    for k in range(per):
        out[:, k::per] = (words >> (bits * k)) & ((1 << bits) - 1)
    return out


def tim_rgba(tim):
    """A TIM (model3.Tim) -> (h, w, 4) uint8: through its CLUT (its first row), or 15-bit direct; a 4- or 8-bit TIM
    without a CLUT through a grey ramp (0 transparent, the highest value white)."""
    if tim.bpp == 16:
        return colours(tim.image)
    idx = indices(tim)
    if tim.clut is not None:
        clut = np.asarray(tim.clut[0], np.uint16)
        return colours(clut[np.minimum(idx, len(clut) - 1)])
    top = (1 << tim.bpp) - 1
    out = np.empty(idx.shape + (4,), np.uint8)
    out[..., :3] = (idx.astype(np.uint32) * 255 // top)[..., None]
    out[..., 3] = np.where(idx == 0, 0, 255)
    return out


def tim_of(data):
    """The first TIM of `data` (model3.Tim); InputError when there is none."""
    try:
        found = model3.tims(bytes(data))
    except ValueError:                  # (a TIM cut short)
        found = []
    if not found:
        raise InputError('the picture is not a PlayStation TIM: ' + ASK)
    return found[0]


def _premultiplied(rgba):
    a = rgba.astype(np.float32) / 255.0
    a[..., :3] *= a[..., 3:4]
    return a


def _straight(p):
    out = np.clip(p, 0.0, 1.0)
    alpha = out[..., 3:4]
    out[..., :3] = np.where(alpha > 1e-4, out[..., :3] / np.maximum(alpha, 1e-4), 0.0)
    return np.clip(out * 255.0 + 0.5, 0, 255).astype(np.uint8)


def upscale(rgba, factor=UPSCALE, aspect=1.0):
    """(h, w, 4) uint8 -> (h * factor, round(w * aspect * factor), 4) uint8 (see the module's text): denoise(),
    edge_double() while the size asked for is at least twice as big again, a Lanczos resize to it, sharpen()."""
    p = denoise(_premultiplied(rgba))
    h, w = p.shape[:2]
    size = (max(1, round(w * aspect * factor)), h * factor)
    while 2 * p.shape[0] <= size[1] and 2 * p.shape[1] <= size[0]:
        p = edge_double(p)
    return _straight(sharpen(_lanczos(p, size)))


def _lanczos(p, size):
    if p.shape[1::-1] == tuple(size):
        return p
    return np.stack([np.asarray(Image.fromarray(np.ascontiguousarray(p[..., c])).resize(size, Image.LANCZOS))
                     for c in range(p.shape[2])], -1)


def denoise(p, spread=DENOISE, hue=DENOISE_HUE):
    """(h, w, 4) premultiplied floats smoothed where neighbours differ little (a bilateral filter: weights by distance
    and by the difference in brightness, `hue` times the largest channel difference, or the difference in alpha,
    whichever is largest), edges kept."""
    sigma, colour, radius = spread
    h, w = p.shape[:2]
    luma = np.asarray(LUMA, np.float32)
    padded = np.pad(p, ((radius, radius), (radius, radius), (0, 0)), mode='edge')
    level = p[..., :3] @ luma
    total = np.zeros_like(p)
    weights = np.zeros((h, w, 1), np.float32)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            n = padded[radius + dy:radius + dy + h, radius + dx:radius + dx + w]
            d = np.maximum(np.abs(n[..., :3] @ luma - level), hue * np.abs(n - p).max(-1))
            d = np.maximum(d, np.abs(n[..., 3] - p[..., 3]))[..., None]
            wgt = np.exp(-(dy * dy + dx * dx) / (2.0 * sigma * sigma) - d * d / (2.0 * colour * colour))
            total += wgt * n
            weights += wgt
    return (total / weights).astype(np.float32)


def _cubic(a, b, c, d):
    """The value midway between b and c on the line a, b, c, d (cubic convolution, -1 9 9 -1 / 16)."""
    return (9.0 * (b + c) - a - d) / 16.0


def _directed(change1, change2, along1, along2):
    """Per pixel: along1 (interpolated along direction 1) where direction 2 changes EDGE_RATIO times more than
    direction 1, along2 the other way round, else both blended by 1 / (1 + change ** EDGE_POWER)."""
    ratio = (1.0 + change1) / (1.0 + change2)
    w1 = 1.0 / (1.0 + change1 ** EDGE_POWER)
    w2 = 1.0 / (1.0 + change2 ** EDGE_POWER)
    out = (w1[..., None] * along1 + w2[..., None] * along2) / (w1 + w2)[..., None]
    out = np.where((ratio > EDGE_RATIO)[..., None], along2, out)
    return np.where((ratio * EDGE_RATIO < 1.0)[..., None], along1, out)


def _level(a):
    return a.mean(-1) * 255.0


def edge_double(p):
    """(h, w, c) floats in 0..1 -> (2h, 2w, c): the pixels kept at the even places; each pixel between four of them
    (odd, odd) interpolated along one of the two diagonals by the changes along them over the 4 x 4 pixels around it;
    then each remaining one (between two kept and two new pixels) along the row or the column the same way."""
    h, w, c = p.shape
    q = np.pad(p, ((1, 2), (1, 2), (0, 0)), mode='edge')

    def at(dy, dx):                     # the input pixel (y + dy, x + dx) for every (y, x)
        return q[1 + dy:1 + dy + h, 1 + dx:1 + dx + w]
    rising = np.zeros((h, w), np.float32)          # changes along the up-right diagonal
    falling = np.zeros((h, w), np.float32)         # ... along the down-right one
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            rising += np.abs(_level(at(dy + 1, dx)) - _level(at(dy, dx + 1)))
            falling += np.abs(_level(at(dy, dx)) - _level(at(dy + 1, dx + 1)))
    out = np.zeros((2 * h, 2 * w, c), np.float32)
    out[0::2, 0::2] = p
    out[1::2, 1::2] = _directed(rising, falling, _cubic(at(2, -1), at(1, 0), at(0, 1), at(-1, 2)),
                                _cubic(at(-1, -1), at(0, 0), at(1, 1), at(2, 2)))
    # the rest: every known pixel now has known neighbours 1 and 3 away along its row and column (a reflected border
    # keeps the pattern of known places)
    z = np.pad(out, ((4, 4), (4, 4), (0, 0)), mode='reflect')
    for py, px in ((0, 1), (1, 0)):
        ys, xs = np.meshgrid(np.arange(py, 2 * h, 2) + 4, np.arange(px, 2 * w, 2) + 4, indexing='ij')

        def k(dy, dx):
            return z[ys + dy, xs + dx]
        across = np.zeros(ys.shape, np.float32)    # changes along the row
        down = np.zeros(ys.shape, np.float32)      # ... along the column
        for dy, dx in ((0, 0), (-1, -1), (-1, 1), (1, -1), (1, 1), (0, -2), (0, 2), (-2, 0), (2, 0)):
            across += np.abs(_level(k(dy, dx - 1)) - _level(k(dy, dx + 1)))
            down += np.abs(_level(k(dy - 1, dx)) - _level(k(dy + 1, dx)))
        out[py::2, px::2] = _directed(across, down, _cubic(k(0, -3), k(0, -1), k(0, 1), k(0, 3)),
                                      _cubic(k(-3, 0), k(-1, 0), k(1, 0), k(3, 0)))
    return np.clip(out, 0.0, 1.0)


def sharpen(p, mask=SHARPEN):
    """An unsharp mask: p plus `amount` times its difference from a Gaussian blur of radius `radius`."""
    radius, amount = mask
    return np.clip(p + amount * (p - blur(p, radius)), 0.0, 1.0)


def blur(a, radius):
    """(h, w, c) floats smoothed by a Gaussian of standard deviation `radius` pixels (the picture's edge pixels
    repeated outward)."""
    if radius <= 0:
        return a
    n = int(np.ceil(3 * radius))
    k = np.exp(-0.5 * (np.arange(-n, n + 1) / radius) ** 2)
    k /= k.sum()
    out = np.pad(a, ((n, n), (n, n), (0, 0)), mode='edge')
    out = sum(k[i] * out[i:i + out.shape[0] - 2 * n] for i in range(2 * n + 1))
    out = sum(k[i] * out[:, i:i + out.shape[1] - 2 * n] for i in range(2 * n + 1))
    return out.astype(np.float32)


def cut_sides(rgba, share=CUT_SHARE):
    """The sides ('left', 'right', 'top', 'bottom') where at least `share` of the picture's outermost pixels are
    opaque: where the picture cuts through the fighter."""
    alpha = rgba[..., 3] > 127
    edges = {'left': alpha[:, 0], 'right': alpha[:, -1], 'top': alpha[0], 'bottom': alpha[-1]}
    return [side for side, line in edges.items() if line.mean() >= share]


def fade_cut(rgba, reach, sides=None):
    """The picture with its alpha falling to 0 over `reach` pixels (a number, or (across, down): for the left and
    right sides, for the top and bottom) towards each cut side (cut_sides(), or `sides`): no hard edge where art.py
    lays it over a bigger background."""
    sides = cut_sides(rgba) if sides is None else sides
    h, w = rgba.shape[:2]
    across, down = reach if isinstance(reach, (tuple, list)) else (reach, reach)
    if not sides or min(across, down) <= 0:
        return rgba.copy()
    ramp = lambda n, r: np.clip((np.arange(n, dtype=np.float32) + 0.5) / r, 0.0, 1.0)
    row, col = np.ones(w, np.float32), np.ones(h, np.float32)
    if 'left' in sides:
        row = np.minimum(row, ramp(w, across))
    if 'right' in sides:
        row = np.minimum(row, ramp(w, across)[::-1])
    if 'top' in sides:
        col = np.minimum(col, ramp(h, down))
    if 'bottom' in sides:
        col = np.minimum(col, ramp(h, down)[::-1])
    out = rgba.copy()
    out[..., 3] = np.round(rgba[..., 3].astype(np.float32) * col[:, None] * row[None, :]).astype(np.uint8)
    return out


def portrait(tim_bytes, factor=UPSCALE, aspect=1.0, shown=None):
    """A portrait TIM's bytes -> the picture: RGBA, the part the game shows (shown: (first row, rows, width) or all
    of it), upscaled `factor` times as tall and `aspect` times as wide again (upscale()), cut sides faded."""
    small = tim_rgba(tim_of(tim_bytes))
    if shown is not None:
        first, rows, width = shown
        small = small[first:first + rows, :width]
        if not small.size:
            raise InputError('the portrait is smaller than the part the game shows: ' + ASK)
    sides = cut_sides(small)
    return fade_cut(upscale(small, factor, aspect), (FADE * factor * aspect, FADE * factor), sides)


def _immediate(exe, addr):
    """The immediate of the 'addiu' instruction at `addr` of the program (an InputError if it is not one)."""
    word = exe.u32(addr)
    if word >> 26 != 0x09:
        raise InputError('the Tekken 3 program is not the one this was made for (no addiu at 0x%08X): %s'
                         % (addr, ASK))
    return word & 0xFFFF


def display_aspect(exe):
    """How many times wider than tall the boot screen mode shows a frame buffer pixel (see the module's text)."""
    width, height = exe.u16(SCREEN_MODE + 8), exe.u16(SCREEN_MODE + 10)
    if not width or not height:
        raise InputError('the Tekken 3 program has no screen mode at 0x%08X: %s' % (SCREEN_MODE, ASK))
    divider = next(d for below, d in DOT_DIVIDERS if below is None or width < below)
    return divider * SQUARE_CLOCK / GPU_CLOCK / (1 if height >= INTERLACED_FROM else 2)


def portrait_shown(exe):
    """(first row, rows, width) of a portrait that the select screen draws."""
    return tuple(_immediate(exe, PORTRAIT_DRAW[k]) for k in ('first', 'rows', 'width'))


def name_shades(idx):
    """A name graphic's values (h, w) -> RGBA: 0 transparent, 1 (the letters' inside) white, 15 dark grey. (Its
    values grow from the letters' inside out to their outline; the colours the game gives them are not read.)"""
    grey = (255 - (np.maximum(idx.astype(np.int32), 1) - 1) * 12).clip(0, 255).astype(np.uint8)
    out = np.empty(idx.shape + (4,), np.uint8)
    out[..., :3] = grey[..., None]
    out[..., 3] = np.where(idx == 0, 0, 255)
    return out


def name_picture(texture_tims, factor=UPSCALE):
    """The name graphic among a costume's texture TIMs (model3.tims of its container's part 0): the 4-bit TIM
    without a CLUT placed at NAME_RECT, in name_shades, upscaled (the letters kept crisp: nearest pixels)."""
    for tim in texture_tims:
        if tuple(tim.rect[:2]) == NAME_RECT and tim.clut is None and tim.bpp == 4 and tim.rect[2] and tim.rect[3]:
            small = name_shades(indices(tim))
            return np.repeat(np.repeat(small, factor, 0), factor, 1)
    raise InputError('the costume has no name graphic: ' + ASK)


def parse(key):
    """'<name>[@x0,y0,x1,y1]' -> (name, box or None); ValueError for anything else."""
    m = KEY.match(key) if isinstance(key, str) else None
    if m is None:
        raise ValueError('a Tekken 3 picture is named \'portrait\', \'name\' or \'costume<n>\' (+ \'@x0,y0,x1,y1\' '
                         'for a part of it), not %r' % (key,))
    box = tuple(int(v) for v in m.group('box').split(',')) if m.group('box') else None
    if box is not None and (box[2] <= box[0] or box[3] <= box[1]):
        raise ValueError('picture %r: an empty part' % key)
    return m.group('name'), box


def crop(img, box):
    """The part (x0, y0, x1, y1) of a picture; what lies outside it is transparent."""
    x0, y0, x1, y1 = box
    h, w = img.shape[:2]
    out = np.zeros((y1 - y0, x1 - x0, 4), np.uint8)
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if sx1 > sx0 and sy1 > sy0:
        out[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = img[sy0:sy1, sx0:sx1]
    return out


class Pictures:
    """The fighter's pictures from the copy t3 (disc.Tekken3): picture(key) (see the module's text). grid: its
    select-grid cell (the portrait's); slot: its first costume's slot (the name graphic's). renders: {'costume<n>':
    (H, W, 4) uint8, or a function giving it} (the costume chooser's pictures, from the pack's model). Pictures are
    made once."""

    game = 'tekken3'

    def __init__(self, t3, grid, slot, renders=None):
        self.t3, self.grid, self.slot = t3, grid, slot
        self.renders = dict(renders or {})
        self._made = {}

    def whole(self, name):
        if name not in self._made:
            if name == 'portrait':
                exe = self.t3.exe
                self._made[name] = portrait(self.t3.archive.portrait(self.grid), UPSCALE, display_aspect(exe),
                                            portrait_shown(exe))
            elif name == 'name':
                part = bns.item(self.t3.bns(bns.slot_entry(self.slot, 'container')), TEXTURE_PART)
                self._made[name] = name_picture(model3.tims(part or b''))
            elif name in self.renders:
                made = self.renders[name]
                made = made() if callable(made) else made
                self._made[name] = np.ascontiguousarray(made, np.uint8)
            else:
                raise InputError('there is no Tekken 3 picture %r (a costume picture is a render of the model, '
                                 'given to the pictures once it is made)' % name)
        return self._made[name]

    def picture(self, key):
        name, box = parse(key)
        img = self.whole(name)
        return crop(img, box) if box is not None else img.copy()
