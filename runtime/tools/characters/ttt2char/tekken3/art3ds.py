"""A Tekken 3 fighter's pictures from his optional 3DS game (the definition's LOOK_3DS['art']): a picture of him that
the game holds, read from the player's image at import and made into two: his whole self as pictures3's 'portrait'
(the select screen's big portrait, the VS and loading screens: the definition's ART framings) and a head close-up
for the small faces (the grid cells, team bars, rank plates, the fights' HUD faces: art.py's own bust, OWN_BUST).
Without the 3DS game (or with one that is not the pinned one) nothing here runs.

LOOK_3DS['art']:
    'picture'   (size, SHA-1) of the packed archive's 2D picture object (ctr/iobj.py) that holds him: found by these
                in any packed archive of the image (ctr/irarc.find_in), never by name
    'piece'     which of its pieces (sprites) is him
    'place'     (x0, y0, height): where the picture goes in the Tekken 3 portrait's frame (the pixels of pictures3's
                'portrait', in which ART's face positions are given): the top left corner of his opaque part and
                its height there (a layout choice: the framings of ART then show what they show of the portrait);
                x0 or y0 below 0 cut off what falls outside the frame

His cut-out (unmixed()): the game draws a light rim round him on its screens (a sticker's edge: his figure laid over a
soft halo of one colour), which TTT2's pictures do not have. The rim's colour is the colour of the outermost, half
clear pixels (rim_colour()); his own colour at each pixel is that of the nearest pixels well inside him, carried
outward (figure_colours()). Each pixel that is not fully opaque is a mix of the two: the share of his colour in it
(the mix projected on the line from the rim's colour to his) times its alpha is how much of HIM it shows, and its
colour becomes his. Where his colour is too near the rim's to tell them apart (light claws on a white rim) the share
is the one the pixels at the same depth in the rim have where it can be told. Fully opaque pixels are his (light
details of his own on his outline stay), and so are those deeper in him than DEPTHS pixels from a half-clear one. What
lies between his parts stays as the picture has it (a crevice the rim filled becomes a gap).

His enlargement (enlarged()), premultiplied (clear pixels give no colour to their neighbours): doublings that
interpolate along the picture's edges (pictures3.edge_double) while the size asked for is at least twice as big, then
a Lanczos resize to it. No smoothing before (Tekken 3's portrait needs one for its 8-bit colours; this picture has
full colours: smoothing it smears his skin), no sharpening after (it would ring at his clear outline).

His head close-up (bust()): his head is the largest connected part of his figure in the top HEAD_BAND of his height
(head_face()); a face is taken in it the way art.py frames faces (eyes' centre, eyes-to-chin): its eyes in the middle
of the head's width, HEAD_EYES eyes-to-chin lengths below its top, the eyes-to-chin length its width / HEAD_WIDTH; the
picture is laid so that this face is where art.OWN_BUST puts a face, enlarged BUST_SCALE times.

Written for this project from the files' structure (no third-party code). Nothing of the game is in this file.
"""
import types

import numpy as np

from .. import InputError
from ..convert import art
from ..ctr import container, iobj, irarc
from . import pictures3

PICTURE_KIND = 8                # the packed archive's parts that are 2D picture objects
RIM_HALF = 128                  # the rim's colour: of the pixels below this alpha (of 255) next to a clear one
CORE_ALPHA = 250                # his own colours: of the pixels at least this opaque ...
CORE_INSET = 2                  # ... and more than this many pixels from any less opaque one
CORE_REACH = 12                 # how far (pixels) his own colours are carried outward
CONTRAST = 40.0                 # his colour nearer the rim's than this (RGB distance, of 255): not told apart
DEPTHS = 8                      # depths in the rim (pixels from its half-clear edge) the shares are learnt for
DEPTH_PIXELS = 10               # ... from at least this many pixels each (else his whole colour there)
HEAD_BAND = 0.4                 # his head: the largest connected part of his figure in this top share of his height
HEAD_ALPHA = 128                # ... of the pixels at least this opaque
HEAD_WIDTH = 2.4                # ... is this many eyes-to-chin lengths wide (as much of a grid cell as a TTT2 head)
HEAD_EYES = 1.25                # ... with its eyes this many eyes-to-chin lengths below its top
BUST_SCALE = 2                  # the head close-up: pixels per pixel of the 3DS picture
LOG_PREFIX = '3DS look'
_AROUND = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]


def find_part(romfs, size, sha1, kind=PICTURE_KIND):
    """The bytes of the part of `size` bytes, SHA-1 `sha1` and kind `kind` in any packed archive of the RomFS, or
    None."""
    for index, data in irarc.find_in(romfs):
        try:
            archive = irarc.Archive(romfs.read(index), romfs.window(data))
        except irarc.ArchiveError:
            continue
        parts = archive.find(size, sha1, kind)
        if parts:
            return archive.read(parts[0])
    return None


def _shifted(a, dy, dx, fill):
    """a moved by (dy, dx), `fill` where nothing comes in."""
    h, w = a.shape[:2]
    out = np.full_like(a, fill)
    out[max(0, dy):min(h, h + dy), max(0, dx):min(w, w + dx)] = \
        a[max(0, -dy):min(h, h - dy), max(0, -dx):min(w, w - dx)]
    return out


def depth(mask, limit=DEPTHS):
    """(h, w) int: how many pixels (in rows, columns and diagonals) each pixel is from the nearest one of `mask`
    (outside the picture counts as `mask`), at most `limit`; 0 on `mask`."""
    out = np.where(mask, 0, limit).astype(np.int32)
    reached = np.array(mask, bool)
    for k in range(1, limit):
        grown = reached.copy()
        for dy, dx in _AROUND:
            grown |= _shifted(reached, dy, dx, True)
        out[grown & ~reached] = k
        reached = grown
    return out


def figure_colours(rgb, known, reach=CORE_REACH):
    """(h, w, 3) floats: rgb where `known`, elsewhere the mean of the known pixels around it, carried outward
    `reach` times (pixels farther stay 0)."""
    colours = np.where(known[..., None], rgb, 0.0).astype(np.float32)
    have = np.array(known, bool)
    for _ in range(reach):
        total = np.zeros_like(colours)
        count = np.zeros(have.shape, np.float32)
        for dy, dx in _AROUND:
            there = _shifted(have, dy, dx, False)
            total += np.where(there[..., None], _shifted(colours, dy, dx, 0.0), 0.0)
            count += there
        new = ~have & (count > 0)
        if not new.any():
            break
        colours[new] = total[new] / count[new][:, None]
        have |= new
    return colours


def rim_colour(rgba):
    """The rim's colour (3 floats): the median of the pixels below RIM_HALF alpha next to a clear one (white if there
    are none)."""
    alpha = rgba[..., 3]
    edge = (alpha > 0) & (alpha < RIM_HALF) & (depth(alpha == 0, 2) == 1)
    if not edge.any():
        return np.full(3, 255.0, np.float32)
    return np.median(rgba[..., :3][edge].astype(np.float32), 0)


def unmixed(rgba):
    """The picture without its rim (see the module's text): (h, w, 4) uint8."""
    rgba = np.asarray(rgba, np.uint8)
    a = rgba.astype(np.float32)
    alpha = rgba[..., 3]
    rim = rim_colour(rgba)
    core = (alpha >= CORE_ALPHA) & (depth(alpha < CORE_ALPHA, CORE_INSET + 1) > CORE_INSET)
    his = figure_colours(a[..., :3], core)
    towards = his - rim
    length = (towards * towards).sum(-1)
    share = np.clip(((a[..., :3] - rim) * towards).sum(-1) / np.maximum(length, 1e-6), 0.0, 1.0)
    told = np.sqrt(length) >= CONTRAST
    deep = depth(alpha < RIM_HALF)
    mixed = alpha < 255
    by_depth = np.ones(DEPTHS + 1, np.float32)
    for k in range(DEPTHS):
        here = told & mixed & ~core & (deep == k) & (alpha > 0)
        if here.sum() >= DEPTH_PIXELS:
            by_depth[k] = np.median(share[here])
    share = np.where(told, share, by_depth[np.minimum(deep, DEPTHS)])
    share = np.where(mixed & ~core & (deep < DEPTHS), share, 1.0)
    out = a.copy()
    out[..., 3] = alpha * share
    out[..., :3] = np.where((share < 1.0)[..., None], his, a[..., :3])
    out[alpha == 0] = 0.0
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def opaque_box(rgba):
    """(x0, y0, x1, y1) of the pixels that are not clear; an InputError when all are."""
    ys, xs = np.nonzero(rgba[..., 3] > 0)
    if not len(xs):
        raise InputError('the 3DS picture is empty')
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _enlarged(p, size):
    """Premultiplied floats -> size (w, h): edge_double while twice as big still fits, then Lanczos."""
    while 2 * p.shape[0] <= size[1] and 2 * p.shape[1] <= size[0]:
        p = pictures3.edge_double(p)
    return pictures3._lanczos(p, size)


def enlarged(rgba, size):
    """(h, w, 4) uint8 -> size (w, h) (see the module's text)."""
    return pictures3._straight(_enlarged(pictures3._premultiplied(rgba), tuple(int(v) for v in size)))


def _laid(picture, x0, y0, shape):
    """A clear picture of `shape` (h, w) with `picture` at (x0, y0), what falls outside cut off."""
    out = np.zeros(tuple(shape) + picture.shape[2:], picture.dtype)
    h, w = picture.shape[:2]
    sx0, sy0 = max(0, -x0), max(0, -y0)
    sx1, sy1 = min(w, shape[1] - x0), min(h, shape[0] - y0)
    if sx1 > sx0 and sy1 > sy0:
        out[y0 + sy0:y0 + sy1, x0 + sx0:x0 + sx1] = picture[sy0:sy1, sx0:sx1]
    return out


def portrait(piece, place):
    """The picture for pictures3's 'portrait' (see the module's text) from the cut piece (RGBA) and the place
    (x0, y0, height) -> (y0 + height, x0 + width, 4) uint8 (width: his at that height)."""
    x0, y0, height = (int(round(v)) for v in place)
    if height <= 0 or y0 + height <= 0:
        raise ValueError('a 3DS portrait\'s place is (x0, y0, height > 0) with some of him in the frame, not %r'
                         % (place,))
    clean = unmixed(piece)
    bx0, by0, bx1, by1 = opaque_box(clean)
    him = clean[by0:by1, bx0:bx1]
    width = max(1, int(round(him.shape[1] * height / him.shape[0])))
    if x0 + width <= 0:
        raise ValueError('a 3DS portrait\'s place %r leaves all of him outside the frame' % (place,))
    big = enlarged(him, (width, height))
    return _laid(big, x0, y0, (y0 + height, x0 + width))


def components(mask):
    """(h, w) int32 labels 1.. of the 4-connected parts of `mask` (0 elsewhere), and their count."""
    h, w = mask.shape
    labels = np.zeros((h, w), np.int32)
    count = 0
    for y, x in zip(*np.nonzero(mask)):
        if labels[y, x]:
            continue
        count += 1
        labels[y, x] = count
        todo = [(y, x)]
        while todo:
            cy, cx = todo.pop()
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not labels[ny, nx]:
                    labels[ny, nx] = count
                    todo.append((ny, nx))
    return labels, count


def head_face(rgba):
    """(x, y, eyes-to-chin) of the face art.py frames in his head (see the module's text), in pixels of `rgba` (his
    cut-out)."""
    solid = np.asarray(rgba)[..., 3] >= HEAD_ALPHA
    ys = np.nonzero(solid.any(1))[0]
    if not len(ys):
        raise InputError('the 3DS picture is empty')
    top = int(ys[0])
    band = solid[top:top + max(1, int(round(HEAD_BAND * (ys[-1] + 1 - top))))]
    labels, count = components(band)
    biggest = int(np.argmax(np.bincount(labels.ravel(), minlength=count + 1)[1:])) + 1
    hy, hx = np.nonzero(labels == biggest)
    x0, x1 = int(hx.min()), int(hx.max()) + 1
    chin = (x1 - x0) / HEAD_WIDTH
    return (x0 + x1) / 2.0, top + int(hy.min()) + HEAD_EYES * chin, chin


def bust(piece, scale=BUST_SCALE):
    """His head close-up from the cut piece (RGBA): his cut-out BUST_SCALE times as big, laid so that its face
    (head_face()) is where art.OWN_BUST puts a face -> (h, w, 4) uint8."""
    clean = unmixed(piece)
    ex, ey, chin = head_face(clean)
    fx, fy, fc = art.OWN_BUST
    height = max(1, int(round(chin * scale / fc)))
    big = enlarged(clean, (clean.shape[1] * scale, clean.shape[0] * scale))
    # (as wide as all of him needs with his eyes in the middle)
    width = max(1, int(np.ceil(2 * max(ex, clean.shape[1] - ex) * scale)) + 2)
    return _laid(big, int(round(fx * width - ex * scale)), int(round(fy * height - ey * scale)), (height, width))


def open_art(path, d, log=print):
    """Fighter d's pictures from his 3DS game image at `path` (.portrait: portrait(), .bust: bust()), or None: no
    path, no LOOK_3DS['art'], or the image does not hold the pinned picture (said in one line: his Tekken 3 pictures
    stay)."""
    spec = (getattr(d, 'LOOK_3DS', None) or {}).get('art')
    if not path or not spec:
        return None
    keep = '%s keeps his Tekken 3 portrait' % d.NAME
    try:
        image = container.open_image(path)
    except (InputError, OSError, ValueError) as error:
        log('%s: %s cannot be read (%s): %s' % (LOG_PREFIX, path, error, keep))
        return None
    try:
        size, sha1 = spec['picture']
        data = find_part(image.romfs, size, sha1)
        if data is None:
            log('%s: %s holds no picture of %s known to this importer: %s' % (LOG_PREFIX, path, d.NAME, keep))
            return None
        piece = iobj.Picture(data).piece(spec['piece'])
        out = types.SimpleNamespace(portrait=portrait(piece, spec['place']), bust=bust(piece))
        log('%s: his pictures from the 3DS game (a %dx%d picture, his rim taken off): all of him %d pixels tall for '
            'the select, VS and loading screens; his head for the grid cells, team bars and the fight HUD'
            % (LOG_PREFIX, piece.shape[1], piece.shape[0], int(round(spec['place'][2]))))
        return out
    except (InputError, OSError, ValueError, KeyError, IndexError) as error:
        log('%s: %s\'s picture could not be read (%s): %s' % (LOG_PREFIX, d.NAME, error, keep))
        return None
    finally:
        image.close()
