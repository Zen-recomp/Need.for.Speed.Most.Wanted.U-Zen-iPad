"""PICA200 (3DS GPU) texture formats, decoded to RGBA8 numpy arrays.

Formats by the GPU's number (as in a CGFX texture's format field):
    0 RGBA8     4 bytes a pixel: A, B, G, R
    1 RGB8      3 bytes: B, G, R
    2 RGBA5551  u16: R 15-11, G 10-6, B 5-1, A 0
    3 RGB565    u16: R 15-11, G 10-5, B 4-0
    4 RGBA4     u16: R 15-12, G 11-8, B 7-4, A 3-0
    5 LA8       2 bytes: A, L
    6 HILO8     2 bytes: the second byte is read as red, the first as green (blue 0)
    7 L8        1 byte
    8 A8        1 byte of alpha (colour black)
    9 LA4       1 byte: L in the high nibble, A in the low
   10 L4        4 bits a pixel, the low nibble first
   11 A4        4 bits a pixel, the low nibble first (colour black)
   12 ETC1      4x4 blocks of 8 bytes: the 64-bit ETC1 block (Ericsson Texture Compression) stored little-endian
                (a differential colour sum outside 0..31, which no ETC1 encoder writes, wraps)
   13 ETC1A4    4x4 blocks of 16 bytes: 64 bits of 4-bit alphas (pixel x*4 + y in bits 4p..4p+3), then an ETC1 block

Layout: the picture is cut into 8x8 tiles, left to right then row by row; the pixels of a tile follow the Morton
(Z) order (bits of x and y interleaved, x lowest); an ETC tile holds its four 4x4 blocks in the same Z order. Read
that way, the first row is the picture's top: texture coordinate v = 1 (OpenGL's convention, v = 0 at the bottom),
so a texel (u, v) of a decoded level is at column u * width, row (1 - v) * height.

Written for this project from the formats' public descriptions (no third-party code).
"""
import numpy as np

RGBA8, RGB8, RGBA5551, RGB565, RGBA4, LA8, HILO8, L8, A8, LA4, L4, A4, ETC1, ETC1A4 = range(14)
BITS = {RGBA8: 32, RGB8: 24, RGBA5551: 16, RGB565: 16, RGBA4: 16, LA8: 16, HILO8: 16, L8: 8, A8: 8, LA4: 8,
        L4: 4, A4: 4, ETC1: 4, ETC1A4: 8}
NAMES = {RGBA8: 'RGBA8', RGB8: 'RGB8', RGBA5551: 'RGBA5551', RGB565: 'RGB565', RGBA4: 'RGBA4', LA8: 'LA8',
         HILO8: 'HILO8', L8: 'L8', A8: 'A8', LA4: 'LA4', L4: 'L4', A4: 'A4', ETC1: 'ETC1', ETC1A4: 'ETC1A4'}

ETC_MODIFIERS = np.array([[2, 8], [5, 17], [9, 29], [13, 42], [18, 60], [24, 80], [33, 106], [47, 183]], np.int32)


class TextureError(ValueError):
    pass


def size_of(fmt, width, height):
    """Bytes of one level."""
    if fmt not in BITS:
        raise TextureError('unknown PICA texture format %r' % (fmt,))
    return width * height * BITS[fmt] // 8


def _morton8():
    """(x, y) of each of the 64 pixels of a tile, in memory order."""
    xs, ys = np.zeros(64, np.int32), np.zeros(64, np.int32)
    for i in range(64):
        xs[i] = (i & 1) | ((i >> 1) & 2) | ((i >> 2) & 4)
        ys[i] = ((i >> 1) & 1) | ((i >> 2) & 2) | ((i >> 3) & 4)
    return xs, ys


_MX, _MY = _morton8()


def _untile(pixels, width, height):
    """(width*height, 4) pixels in tile/Morton order -> (height, width, 4) rows in memory order."""
    tx, ty = width // 8, height // 8
    t = np.arange(tx * ty)
    x = (t % tx)[:, None] * 8 + _MX[None, :]
    y = (t // tx)[:, None] * 8 + _MY[None, :]
    out = np.zeros((height, width, pixels.shape[1]), pixels.dtype)
    out[y.ravel(), x.ravel()] = pixels
    return out


def _bits5(v):
    v = v.astype(np.uint32)
    return ((v << 3) | (v >> 2)).astype(np.uint8)


def _bits6(v):
    v = v.astype(np.uint32)
    return ((v << 2) | (v >> 4)).astype(np.uint8)


def _bits4(v):
    return (v.astype(np.uint32) * 17).astype(np.uint8)


def _plain(fmt, data, n):
    """n pixels of a plain format -> (n, 4) RGBA."""
    out = np.zeros((n, 4), np.uint8)
    out[:, 3] = 255
    if fmt == RGBA8:
        b = np.frombuffer(data, np.uint8, n * 4).reshape(n, 4)
        out[:] = b[:, ::-1]
    elif fmt == RGB8:
        b = np.frombuffer(data, np.uint8, n * 3).reshape(n, 3)
        out[:, :3] = b[:, ::-1]
    elif fmt in (RGBA5551, RGB565, RGBA4):
        v = np.frombuffer(data, '<u2', n).astype(np.uint32)
        if fmt == RGBA5551:
            out[:, 0], out[:, 1], out[:, 2] = _bits5(v >> 11 & 31), _bits5(v >> 6 & 31), _bits5(v >> 1 & 31)
            out[:, 3] = (v & 1) * 255
        elif fmt == RGB565:
            out[:, 0], out[:, 1], out[:, 2] = _bits5(v >> 11 & 31), _bits6(v >> 5 & 63), _bits5(v & 31)
        else:
            out[:, 0], out[:, 1], out[:, 2], out[:, 3] = (_bits4(v >> 12 & 15), _bits4(v >> 8 & 15),
                                                          _bits4(v >> 4 & 15), _bits4(v & 15))
    elif fmt == LA8:
        b = np.frombuffer(data, np.uint8, n * 2).reshape(n, 2)
        out[:, 0] = out[:, 1] = out[:, 2] = b[:, 1]
        out[:, 3] = b[:, 0]
    elif fmt == HILO8:
        b = np.frombuffer(data, np.uint8, n * 2).reshape(n, 2)
        out[:, 0], out[:, 1] = b[:, 1], b[:, 0]
    elif fmt in (L8, A8):
        b = np.frombuffer(data, np.uint8, n)
        if fmt == L8:
            out[:, 0] = out[:, 1] = out[:, 2] = b
        else:
            out[:, 3] = b
    elif fmt == LA4:
        b = np.frombuffer(data, np.uint8, n)
        out[:, 0] = out[:, 1] = out[:, 2] = _bits4(b >> 4)
        out[:, 3] = _bits4(b & 15)
    elif fmt in (L4, A4):
        b = np.frombuffer(data, np.uint8, n // 2)
        v = np.empty(n, np.uint8)
        v[0::2], v[1::2] = b & 15, b >> 4
        if fmt == L4:
            out[:, 0] = out[:, 1] = out[:, 2] = _bits4(v)
        else:
            out[:, 0] = out[:, 1] = out[:, 2] = 0
            out[:, 3] = _bits4(v)
    else:
        raise TextureError('unknown PICA texture format %r' % (fmt,))
    return out


def etc1_blocks(words):
    """ETC1 64-bit blocks (numpy uint64, the standard bit numbering) -> (n, 4, 4, 3) RGB, indexed [block, y, x]."""
    w = words.astype(np.uint64)
    hi = (w >> np.uint64(32)).astype(np.uint32)
    lo = (w & np.uint64(0xFFFFFFFF)).astype(np.uint32)
    n = len(w)
    diff = (hi >> 1) & 1
    flip = hi & 1
    base = np.zeros((n, 2, 3), np.int32)
    for c, shift in enumerate((24, 16, 8)):
        individual1 = (hi >> (shift + 4)) & 15
        individual2 = (hi >> shift) & 15
        five = (hi >> (shift + 3)) & 31
        delta = ((hi >> shift) & 7).astype(np.int32)
        delta = np.where(delta >= 4, delta - 8, delta)
        second = (five.astype(np.int32) + delta) & 31
        base[:, 0, c] = np.where(diff == 1, (five << 3) | (five >> 2), individual1 * 17)
        base[:, 1, c] = np.where(diff == 1, (second << 3) | (second >> 2), individual2 * 17)
    tables = np.stack([(hi >> 5) & 7, (hi >> 2) & 7], 1)                # (n, 2): sub-block 1, 2
    out = np.zeros((n, 4, 4, 3), np.uint8)
    for x in range(4):
        for y in range(4):
            p = x * 4 + y
            msb = (lo >> (16 + p)) & 1
            lsb = (lo >> p) & 1
            sub = np.where(flip == 1, 1 if y >= 2 else 0, 1 if x >= 2 else 0)
            table = tables[np.arange(n), sub]
            mod = ETC_MODIFIERS[table, lsb]
            mod = np.where(msb == 1, -mod, mod)
            colour = base[np.arange(n), sub] + mod[:, None]
            out[:, y, x] = np.clip(colour, 0, 255)
    return out


def _etc(fmt, data, width, height):
    nblocks = width * height // 16
    step = 16 if fmt == ETC1A4 else 8
    raw = np.frombuffer(data, np.uint8, nblocks * step).reshape(nblocks, step)
    colour = raw[:, step - 8:].copy().view('<u8').ravel()
    rgb = etc1_blocks(colour)
    rgba = np.full((nblocks, 4, 4, 4), 255, np.uint8)
    rgba[..., :3] = rgb
    if fmt == ETC1A4:
        alpha = raw[:, :8].copy().view('<u8').ravel()
        for x in range(4):
            for y in range(4):
                p = x * 4 + y
                rgba[:, y, x, 3] = ((alpha >> np.uint64(4 * p)) & np.uint64(15)).astype(np.uint8) * 17
    # blocks: tiles of 8x8 left to right, row by row; inside a tile 2x2 blocks in Z order
    tx = width // 8
    out = np.zeros((height, width, 4), np.uint8)
    b = np.arange(nblocks)
    tile, inner = b // 4, b % 4
    bx = (tile % tx) * 8 + (inner & 1) * 4
    by = (tile // tx) * 8 + (inner >> 1) * 4
    for y in range(4):
        for x in range(4):
            out[by + y, bx + x] = rgba[:, y, x]
    return out


def decode(fmt, data, width, height):
    """One level -> (height, width, 4) uint8 RGBA, row 0 = the picture's top (v = 1)."""
    if width % 8 or height % 8 or width <= 0 or height <= 0:
        raise TextureError('a PICA texture level of %dx%d is not made of 8x8 tiles' % (width, height))
    need = size_of(fmt, width, height)
    if len(data) < need:
        raise TextureError('texture data too short: %d of %d bytes' % (len(data), need))
    if fmt in (ETC1, ETC1A4):
        rows = _etc(fmt, data[:need], width, height)
    else:
        rows = _untile(_plain(fmt, data[:need], width * height), width, height)
    return rows


def levels(fmt, data, width, height, count):
    """count mip levels (each half the last, down to 8x8 tiles) -> list of RGBA arrays."""
    out, position = [], 0
    for _ in range(max(1, count)):
        if width < 8 or height < 8:
            break
        need = size_of(fmt, width, height)
        out.append(decode(fmt, data[position:position + need], width, height))
        position += need
        width, height = width // 2, height // 2
    return out


# ------------------------------------------------------------------------------------------- encoders (for tests)
def encode_plain(fmt, rgba):
    """RGBA (height, width, 4) -> bytes of a plain format (used by the tests to build made-up textures)."""
    rows = rgba
    height, width = rows.shape[:2]
    tx = width // 8
    t = np.arange((width // 8) * (height // 8))
    x = ((t % tx)[:, None] * 8 + _MX[None, :]).ravel()
    y = ((t // tx)[:, None] * 8 + _MY[None, :]).ravel()
    p = rows[y, x].astype(np.uint32)
    r, g, b, a = p[:, 0], p[:, 1], p[:, 2], p[:, 3]
    if fmt == RGBA8:
        return np.stack([a, b, g, r], 1).astype(np.uint8).tobytes()
    if fmt == RGB8:
        return np.stack([b, g, r], 1).astype(np.uint8).tobytes()
    if fmt == RGBA5551:
        return ((r >> 3) << 11 | (g >> 3) << 6 | (b >> 3) << 1 | (a >> 7)).astype('<u2').tobytes()
    if fmt == RGB565:
        return ((r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)).astype('<u2').tobytes()
    if fmt == RGBA4:
        return ((r >> 4) << 12 | (g >> 4) << 8 | (b >> 4) << 4 | (a >> 4)).astype('<u2').tobytes()
    if fmt == LA8:
        return np.stack([a, r], 1).astype(np.uint8).tobytes()
    if fmt == HILO8:
        return np.stack([g, r], 1).astype(np.uint8).tobytes()
    if fmt == L8:
        return r.astype(np.uint8).tobytes()
    if fmt == A8:
        return a.astype(np.uint8).tobytes()
    if fmt == LA4:
        return ((r >> 4) << 4 | (a >> 4)).astype(np.uint8).tobytes()
    if fmt in (L4, A4):
        v = (r if fmt == L4 else a) >> 4
        return (v[0::2] | v[1::2] << 4).astype(np.uint8).tobytes()
    raise TextureError('no test encoder for format %r' % (fmt,))
