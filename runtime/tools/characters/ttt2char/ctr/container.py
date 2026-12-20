"""A Nintendo 3DS game image read in place: NCSD (the card image, .3ds / .cci) -> NCCH (its first partition, the
game) -> RomFS (IVFC hash tree, level 3 = the file system). Plain images only: an NCCH whose NoCrypto flag is not
set is refused (ImageEncrypted); no key of any kind is ever used.

Layers, outside in (each read where it lies; nothing is extracted or written):
    NCSD    a 0x200-byte header: 0x100-byte signature, 'NCSD' at 0x100, the image size in media units at 0x104,
            8 partitions at 0x120 {u32 offset, u32 size} in media units (0x200 bytes). Partition 0 is the game.
    NCCH    a 0x200-byte header: 'NCCH' at 0x100, the content size at 0x104, the product code at 0x150 (16 bytes,
            ASCII), the flags at 0x188 (8 bytes: [3] the crypto method, [6] the media unit size 0x200 << n, [7] bit 2
            NoCrypto), the ExeFS {u32 offset, u32 size} at 0x1A0, the RomFS {u32 offset, u32 size} at 0x1B0, all in
            media units from the NCCH's start.
    IVFC    the RomFS: 'IVFC', u32 0x10000, u32 master hash size, then three levels {u64 offset, u64 size, u32 block
            size log2, u32}; level 3 (the file system) follows the 0x60-byte header and the master hash, aligned to
            level 3's block size. The hash levels are never read.
    level 3 a 0x28-byte header {u32 header size, then (u32 offset, u32 size) for the folder hash table, the folder
            table, the file hash table and the file table, u32 file data offset}; folders {u32 parent, u32 next
            sibling, u32 first folder, u32 first file, u32 next in its hash bucket, u32 name size, UTF-16LE name
            padded to 4}; files {u32 parent, u32 next sibling, u64 data offset, u64 data size, u32 next in its hash
            bucket, u32 name size, UTF-16LE name padded to 4}; 0xFFFFFFFF = none. Offsets of folders and files are
            into their tables, data offsets into the file data.

Also read: a bare NCCH (.cxi, .app: the game partition alone) and a bare RomFS (an IVFC file). A trimmed card image
(cut after the last partition) reads the same as an untrimmed one, since only the partitions' bytes are read.

Written for this project from the public layout of these headers (no third-party code). Standard library only.
"""
import os
import struct

from .. import InputError

MEDIA = 0x200
NONE = 0xFFFFFFFF
IVFC_HEADER = 0x60
LEVEL3_HEADER = 0x28
NOCRYPTO = 0x04                     # NCCH flags[7]


class NotCtrImage(InputError):
    """The file is not a 3DS card image, game partition or RomFS."""


class ImageEncrypted(InputError):
    """The game partition is encrypted (its NoCrypto flag is not set): never read, no key is used."""


class Window:
    """A byte range of an open file (offset, size), read with absolute positions inside it."""

    def __init__(self, handle, offset, size):
        self.handle, self.offset, self.size = handle, offset, size

    def read(self, position, size):
        if position < 0 or size < 0 or position + size > self.size:
            raise NotCtrImage('read past the end of a 3DS image part (%#x + %#x > %#x)' % (position, size, self.size))
        self.handle.seek(self.offset + position)
        data = self.handle.read(size)
        if len(data) != size:
            raise NotCtrImage('the 3DS image is cut short (%d of %d bytes at %#x)'
                              % (len(data), size, self.offset + position))
        return data

    def part(self, position, size):
        return Window(self.handle, self.offset + position, size)


class Ncch:
    """One NCCH partition: product code, flags, the RomFS window."""

    def __init__(self, window):
        head = window.read(0, 0x200)
        if head[0x100:0x104] != b'NCCH':
            raise NotCtrImage('no NCCH partition header')
        self.window = window
        self.flags = head[0x188:0x190]
        self.unit = MEDIA << self.flags[6]
        self.product = head[0x150:0x160].split(b'\0')[0].decode('ascii', 'replace')
        self.no_crypto = bool(self.flags[7] & NOCRYPTO)
        offset, size = struct.unpack_from('<II', head, 0x1B0)
        self.romfs_range = (offset * self.unit, size * self.unit)
        offset, size = struct.unpack_from('<II', head, 0x1A0)
        self.exefs_range = (offset * self.unit, size * self.unit)

    def romfs(self):
        if not self.no_crypto:
            raise ImageEncrypted('the 3DS game %s is encrypted (its NoCrypto flag is not set): only a decrypted '
                                 'dump can be read, and no key is ever used' % (self.product or '?'))
        offset, size = self.romfs_range
        if not size:
            raise NotCtrImage('the 3DS game %s has no RomFS' % (self.product or '?'))
        return RomFS(self.window.part(offset, size))


class Entry:
    """A RomFS file: its path ('/a/b.ext'), size and offset in the file data."""
    __slots__ = ('path', 'size', 'offset')

    def __init__(self, path, size, offset):
        self.path, self.size, self.offset = path, size, offset

    def __repr__(self):
        return 'Entry(%r, %d, %#x)' % (self.path, self.size, self.offset)


class RomFS:
    """The file system of a RomFS (IVFC level 3): files by path, read in place."""

    def __init__(self, window):
        head = window.read(0, IVFC_HEADER)
        if head[:4] != b'IVFC' or struct.unpack_from('<I', head, 4)[0] != 0x10000:
            raise NotCtrImage('no RomFS (IVFC) header')
        master = struct.unpack_from('<I', head, 8)[0]
        _, size3, log3 = struct.unpack_from('<QQI', head, 0x3C)
        block = 1 << log3
        start = (IVFC_HEADER + master + block - 1) // block * block
        self.level3 = window.part(start, min(size3, window.size - start))
        self._files = {}
        self._walk()

    def _walk(self):
        l3 = self.level3
        head = l3.read(0, LEVEL3_HEADER)
        values = struct.unpack('<10I', head)
        if values[0] != LEVEL3_HEADER:
            raise NotCtrImage('RomFS level 3 header size %#x' % values[0])
        dir_off, dir_size, file_off, file_size, self.data_offset = values[3], values[4], values[7], values[8], values[9]
        dirs, files = l3.read(dir_off, dir_size), l3.read(file_off, file_size)

        def name_at(table, position, fixed):
            length = struct.unpack_from('<I', table, position + fixed - 4)[0]
            return table[position + fixed:position + fixed + length].decode('utf-16-le')

        seen = set()
        stack = [(0, '')]
        while stack:
            position, prefix = stack.pop()
            if position in seen or position + 0x18 > len(dirs):
                raise NotCtrImage('RomFS folder table loops or runs out')
            seen.add(position)
            _, _, child, first, _ = struct.unpack_from('<5I', dirs, position)
            name = name_at(dirs, position, 0x18) if position else ''
            path = prefix + '/' + name if position else ''
            f = first
            while f != NONE:
                if f + 0x20 > len(files):
                    raise NotCtrImage('RomFS file table runs out')
                _, sibling, data, size, _ = struct.unpack_from('<IIQQI', files, f)
                full = path + '/' + name_at(files, f, 0x20)
                self._files[full] = Entry(full, size, data)
                f = sibling
            c = child
            while c != NONE:
                stack.append((c, path))
                c = struct.unpack_from('<I', dirs, c + 4)[0]

    def paths(self):
        return sorted(self._files)

    def entry(self, path):
        try:
            return self._files[path]
        except KeyError:
            raise NotCtrImage('the 3DS game has no file %s' % path) from None

    def __contains__(self, path):
        return path in self._files

    def window(self, path):
        e = self.entry(path)
        return self.level3.part(self.data_offset + e.offset, e.size)

    def read(self, path):
        e = self.entry(path)
        return self.level3.read(self.data_offset + e.offset, e.size)


class Image:
    """The player's 3DS game: open(path) -> .product, .romfs (RomFS). Use as a context manager or call close()."""

    def __init__(self, path):
        if os.path.isdir(path):
            raise NotCtrImage('%s is a folder, not a 3DS image' % path)
        self.handle = open(path, 'rb')
        try:
            size = os.fstat(self.handle.fileno()).st_size
            whole = Window(self.handle, 0, size)
            if size < 0x200:
                raise NotCtrImage('%s is too small for a 3DS image' % path)
            head = whole.read(0, 0x200)
            if head[0x100:0x104] == b'NCSD':
                offset, length = (v * MEDIA for v in struct.unpack_from('<II', head, 0x120))
                if not length:
                    raise NotCtrImage('the 3DS card image has no game partition')
                self.ncch = Ncch(whole.part(offset, min(length, size - offset)))
            elif head[0x100:0x104] == b'NCCH':
                self.ncch = Ncch(whole)
            elif head[:4] == b'IVFC':
                self.ncch = None
                self.product = ''
                self.romfs = RomFS(whole)
                return
            else:
                raise NotCtrImage('%s is not a 3DS card image (.3ds / .cci), game partition (.cxi) or RomFS' % path)
            self.product = self.ncch.product
            self.romfs = self.ncch.romfs()
        except BaseException:
            self.handle.close()
            raise

    def close(self):
        self.handle.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def open_image(path):
    return Image(path)
