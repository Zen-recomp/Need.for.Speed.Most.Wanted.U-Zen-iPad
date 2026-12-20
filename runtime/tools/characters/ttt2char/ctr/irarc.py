"""A game archive of packed files: data (.irarc) + index (.irlst), read in place.

    index       u32 count, then count x {u32 id, u32 offset, u32 size, u32 kind}: entries of the data file
    entry       u32 n, then n x {u32 kind, u32 number, u32 offset, u32 size} (offsets from the entry's start),
                then the parts (CGFX files, sound or collision data ...). The kind of a part tells what it holds
                (a model, an animation ...: the game's own numbering, kept as read).
The pair is found in a RomFS by structure (find_in), a part by its size and hash (Archive.find).

Written for this project from the files' structure (no third-party code). Standard library only.
"""
import hashlib
import struct

from .. import InputError

MAX_PARTS = 1 << 16


class ArchiveError(InputError):
    pass


class Part:
    __slots__ = ('entry', 'kind', 'number', 'offset', 'size')

    def __init__(self, entry, kind, number, offset, size):
        self.entry, self.kind, self.number, self.offset, self.size = entry, kind, number, offset, size

    def __repr__(self):
        return 'Part(entry=%d, kind=%d, number=%d, size=%d)' % (self.entry, self.kind, self.number, self.size)


class Entry:
    __slots__ = ('index', 'id', 'offset', 'size', 'kind')

    def __init__(self, index, id_, offset, size, kind):
        self.index, self.id, self.offset, self.size, self.kind = index, id_, offset, size, kind


def find_in(romfs):
    """The archives of a RomFS, found by structure (no file names): [(index path, data path)] for every file that
    reads as an index (u32 count n, size 4 + 16 n) whose entries end exactly at the size of another file."""
    sizes = {}
    for path in romfs.paths():
        sizes.setdefault(romfs.entry(path).size, []).append(path)
    out = []
    for path in romfs.paths():
        size = romfs.entry(path).size
        if size < 20 or size % 16 != 4:
            continue
        if struct.unpack('<I', romfs.window(path).read(0, 4))[0] * 16 + 4 != size:
            continue
        index = romfs.read(path)
        end = max(o + s for _, o, s, _ in (struct.unpack_from('<4I', index, 4 + 16 * i)
                                           for i in range((size - 4) // 16)))
        for data in sizes.get(end, []):
            if data != path:
                out.append((path, data))
    return out


class Archive:
    """index: the .irlst bytes; data: an object with read(position, size) (container.Window) or bytes."""

    def __init__(self, index, data):
        if len(index) < 4:
            raise ArchiveError('archive index too short')
        count = struct.unpack_from('<I', index, 0)[0]
        if 4 + 16 * count > len(index):
            raise ArchiveError('archive index says %d entries in %d bytes' % (count, len(index)))
        self._data = data
        size = data.size if hasattr(data, 'size') else len(data)
        self.entries = []
        for i in range(count):
            id_, offset, length, kind = struct.unpack_from('<4I', index, 4 + 16 * i)
            if offset + length > size:
                raise ArchiveError('archive entry %d runs past the data (%#x + %#x > %#x)' % (i, offset, length, size))
            self.entries.append(Entry(i, id_, offset, length, kind))
        self._parts = {}

    def _read(self, position, size):
        if hasattr(self._data, 'read'):
            return self._data.read(position, size)
        return bytes(self._data[position:position + size])

    def entry_bytes(self, i):
        e = self.entries[i]
        return self._read(e.offset, e.size)

    def parts(self, i):
        """The parts of entry i ([] when the entry is not a packed file)."""
        if i in self._parts:
            return self._parts[i]
        e = self.entries[i]
        out = []
        if e.size >= 4:
            n = struct.unpack_from('<I', self._read(e.offset, 4))[0]
            if 0 < n < MAX_PARTS and 4 + 16 * n <= e.size:
                table = self._read(e.offset + 4, 16 * n)
                rows = [struct.unpack_from('<4I', table, 16 * k) for k in range(n)]
                if all(4 + 16 * n <= o and o + s <= e.size for _, _, o, s in rows):
                    out = [Part(i, k, num, o, s) for k, num, o, s in rows]
        self._parts[i] = out
        return out

    def read(self, part):
        e = self.entries[part.entry]
        return self._read(e.offset + part.offset, part.size)

    def find(self, size, sha1, kind=None):
        """Parts of the given size, kind (any when None) and SHA-1 (hex), searched over every entry."""
        out = []
        for i in range(len(self.entries)):
            for p in self.parts(i):
                if p.size == size and (kind is None or p.kind == kind):
                    if hashlib.sha1(self.read(p)).hexdigest() == sha1:
                        out.append(p)
        return out
