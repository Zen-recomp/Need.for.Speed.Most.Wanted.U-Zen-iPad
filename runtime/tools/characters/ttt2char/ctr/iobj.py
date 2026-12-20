"""A 2D picture object of a 3DS game's packed archive ('IOBJ' parts, see irarc.py): one texture (a sheet) and the
pieces cut from it that the game draws as sprites.

    header      'IOBJ', u32 header size, u32 PTGT offset, u32 1, u32 texture offset, u32 group count n, then n u32
                offsets (from the header size) of the groups {u16 first piece, u16 pieces, u16, u16}
    PTGT        'PTGT', u32 1, u32 piece count, then per piece {u32 offset (from this field) of its quads, u16 quads,
                u8, u8}; a quad = 4 corners {f32 x, f32 y (where the game draws it), f32 u, f32 v (in the sheet)}
    texture     u32 data size, u32 width, u32 height, u32 format (FORMATS), ...; the pixels TEXTURE_HEADER bytes after
                it, in the PICA200's 8x8 Morton tiles (texture.py), the picture's last row first: texture.decode's
                rows reversed are the picture as shown, and a corner's (u, v) is at column u * width, row v * height
                of it (v from the top)

Written for this project from the files' structure (no third-party code). numpy for the pixels.
"""
import struct

import numpy as np

from .. import InputError
from . import texture

MAGIC, PIECES = b'IOBJ', b'PTGT'
TEXTURE_HEADER = 0x80
# the objects' own format numbers -> texture.py's (the ones whose pictures were seen to decode right; others are
# refused by sheet())
FORMATS = {4: texture.RGBA8, 16: texture.ETC1A4, 17: texture.ETC1A4, 20: texture.ETC1A4}


class IobjError(InputError):
    pass


class Quad:
    """One quad of a piece: xy (4, 2) where the game draws its corners, uv (4, 2) where they are in the sheet."""
    __slots__ = ('xy', 'uv')

    def __init__(self, corners):
        self.xy, self.uv = corners[:, :2], corners[:, 2:]


class Picture:
    """An IOBJ part (bytes): .groups [(first piece, pieces)], .pieces [[Quad]], .width, .height, .format;
    sheet() the texture as shown (RGBA), piece(n) the part of it piece n shows."""

    def __init__(self, data):
        data = bytes(data)
        self._data = data
        if len(data) < 0x18 or data[:4] != MAGIC:
            raise IobjError('not a 2D picture object (IOBJ)')
        head, at_pieces, _, at_texture, groups = struct.unpack_from('<5I', data, 4)
        self._check(0x18 + 4 * groups)
        self.groups = []
        for k in range(groups):
            at = head + struct.unpack_from('<I', data, 0x18 + 4 * k)[0]
            self._check(at + 8)
            self.groups.append(struct.unpack_from('<HH', data, at))
        self._check(at_pieces + 12)
        if data[at_pieces:at_pieces + 4] != PIECES:
            raise IobjError('the picture object has no pieces (PTGT) at %#x' % at_pieces)
        count = struct.unpack_from('<I', data, at_pieces + 8)[0]
        self._check(at_pieces + 12 + 8 * count)
        self.pieces = []
        for k in range(count):
            field = at_pieces + 12 + 8 * k
            offset, quads = struct.unpack_from('<IH', data, field)
            self._check(field + offset + 64 * quads)
            corners = np.frombuffer(data, '<f4', 16 * quads, field + offset).reshape(quads, 4, 4)
            self.pieces.append([Quad(c.astype(np.float64)) for c in corners])
        self._check(at_texture + TEXTURE_HEADER)
        self.size, self.width, self.height, self.format = struct.unpack_from('<4I', data, at_texture)
        self._pixels = at_texture + TEXTURE_HEADER
        self._check(self._pixels + self.size)
        self._sheet = None

    def _check(self, end):
        if end > len(self._data):
            raise IobjError('the picture object is cut short (%d of %d bytes)' % (len(self._data), end))

    def sheet(self):
        """The texture as the game shows it: (height, width, 4) uint8 RGBA, row 0 at the top."""
        if self._sheet is None:
            fmt = FORMATS.get(self.format)
            if fmt is None:
                raise IobjError('the picture object\'s texture format %d is not read here' % self.format)
            pixels = self._data[self._pixels:self._pixels + self.size]
            try:
                rows = texture.decode(fmt, pixels, self.width, self.height)
            except texture.TextureError as error:
                raise IobjError(str(error))
            self._sheet = np.ascontiguousarray(rows[::-1])
        return self._sheet.copy()

    def box(self, n):
        """(x0, y0, x1, y1): the sheet pixels piece n's quads cover (the end not included)."""
        if not 0 <= n < len(self.pieces) or not self.pieces[n]:
            raise IobjError('the picture object has no piece %d (it has %d)' % (n, len(self.pieces)))
        uv = np.concatenate([q.uv for q in self.pieces[n]])
        x0, x1 = (np.clip(np.round([uv[:, 0].min() * self.width, uv[:, 0].max() * self.width]), 0, self.width))
        y0, y1 = (np.clip(np.round([uv[:, 1].min() * self.height, uv[:, 1].max() * self.height]), 0, self.height))
        if x1 <= x0 or y1 <= y0:
            raise IobjError('piece %d of the picture object is empty' % n)
        return int(x0), int(y0), int(x1), int(y1)

    def piece(self, n):
        """Piece n: the sheet cut to the box its quads cover (box()), RGBA."""
        x0, y0, x1, y1 = self.box(n)
        return self.sheet()[y0:y1, x0:x1].copy()
