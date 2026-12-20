"""The 3DS game image reader (ctr/container.py) and the packed-file archive (ctr/irarc.py), on tiny made-up card
images, game partitions and RomFS file systems built here.

    python3 -m unittest discover tools/characters/tests -p 'test_ctr_container.py'
"""
import hashlib
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

from ttt2char import InputError                     # noqa: E402
from ttt2char.ctr import container, irarc            # noqa: E402

NONE = 0xFFFFFFFF


def _name(text):
    raw = text.encode('utf-16-le')
    return raw, raw + bytes(-len(raw) % 4)


def level3(files):
    """A RomFS file system (IVFC level 3) holding files {'/path/name': bytes}."""
    # folders: '' (root) and every parent folder
    folders = {''}
    for path in files:
        parts = path.strip('/').split('/')
        for k in range(1, len(parts)):
            folders.add('/' + '/'.join(parts[:k]))
    folders = sorted(folders, key=lambda f: (f.count('/'), f))
    dir_off, pos = {}, 0
    for f in folders:
        dir_off[f] = pos
        pos += 0x18 + len(_name(f.rsplit('/', 1)[-1] if f else '')[1])
    names = sorted(files)
    file_off, pos, data, data_at = {}, 0, bytearray(), {}
    for p in names:
        file_off[p] = pos
        pos += 0x20 + len(_name(p.rsplit('/', 1)[-1])[1])
        data_at[p] = len(data)
        data += files[p] + bytes(-len(files[p]) % 16)

    def parent(path):
        return path.rsplit('/', 1)[0] if path.count('/') > 1 else ''

    dirs = bytearray()
    for f in folders:
        kids = [g for g in folders if g and parent(g) == f]
        own = [p for p in names if parent(p) == f]
        sibs = [g for g in folders if g and f and parent(g) == parent(f)]
        nxt = sibs[sibs.index(f) + 1] if f and sibs.index(f) + 1 < len(sibs) else None
        raw, padded = _name(f.rsplit('/', 1)[-1] if f else '')
        dirs += struct.pack('<6I', dir_off[parent(f)] if f else 0, dir_off[nxt] if nxt else NONE,
                            dir_off[kids[0]] if kids else NONE, file_off[own[0]] if own else NONE, NONE,
                            len(raw)) + padded
    table = bytearray()
    for p in names:
        own = [q for q in names if parent(q) == parent(p)]
        nxt = own[own.index(p) + 1] if own.index(p) + 1 < len(own) else None
        raw, padded = _name(p.rsplit('/', 1)[-1])
        table += struct.pack('<IIQQII', dir_off[parent(p)], file_off[nxt] if nxt else NONE, data_at[p],
                             len(files[p]), NONE, len(raw)) + padded
    head = 0x28
    hashes = struct.pack('<I', NONE)
    dir_at = head + 2 * len(hashes)
    file_at = dir_at + len(dirs)
    data_start = (file_at + len(table) + 15) // 16 * 16
    out = bytearray(struct.pack('<10I', head, head, len(hashes), dir_at, len(dirs), head + len(hashes),
                                len(hashes), file_at, len(table), data_start))
    out += hashes + hashes + dirs + table                         # (the hash tables are never read)
    out += bytes(data_start - len(out)) + data
    return bytes(out)


def romfs(files, block_log=12):
    """An IVFC RomFS (header, a made-up master hash, level 3 aligned to its block size)."""
    l3 = level3(files)
    master = 0x20
    head = bytearray(0x60)
    head[:4] = b'IVFC'
    struct.pack_into('<II', head, 4, 0x10000, master)
    struct.pack_into('<QQI', head, 0x3C, 0, len(l3), block_log)
    start = (0x60 + master + (1 << block_log) - 1) // (1 << block_log) * (1 << block_log)
    return bytes(head) + bytes(master) + bytes(start - 0x60 - master) + l3


def ncch(files, plain=True, product=b'CTR-P-TEST'):
    rf = romfs(files)
    rf += bytes(-len(rf) % 0x200)
    head = bytearray(0x200)
    head[0x100:0x104] = b'NCCH'
    head[0x150:0x150 + len(product)] = product
    flags = bytearray(8)
    flags[7] = 0x04 if plain else 0
    head[0x188:0x190] = flags
    struct.pack_into('<II', head, 0x1B0, 1, len(rf) // 0x200)      # RomFS right after the header
    struct.pack_into('<I', head, 0x104, 1 + len(rf) // 0x200)
    return bytes(head) + rf


def ncsd(partition, pad_to=None):
    head = bytearray(0x4000)
    head[0x100:0x104] = b'NCSD'
    struct.pack_into('<II', head, 0x120, 0x4000 // 0x200, len(partition) // 0x200)
    image = bytes(head) + partition
    if pad_to:
        image += b'\xff' * (pad_to - len(image))
    struct.pack_into('<I', head, 0x104, len(image) // 0x200)
    return bytes(head) + image[0x4000:]


FILES = {'/def.lst': b'index bytes', '/data/one.bin': bytes(range(200)), '/data/two.bin': b'second file',
         '/data/deep/three.bin': b'x' * 33, '/top.txt': b''}


class ContainerTest(unittest.TestCase):
    def write(self, data):
        fd, path = tempfile.mkstemp(suffix='.3ds')
        os.close(fd)
        with open(path, 'wb') as f:
            f.write(data)
        self.addCleanup(os.unlink, path)
        return path

    def check(self, image, product='CTR-P-TEST'):
        with container.open_image(image) as im:
            self.assertEqual(im.product, product)
            self.assertEqual(im.romfs.paths(), sorted(FILES))
            for p, body in FILES.items():
                self.assertEqual(im.romfs.read(p), body)
                self.assertEqual(im.romfs.entry(p).size, len(body))
            self.assertEqual(im.romfs.window('/data/one.bin').read(10, 5), bytes(range(10, 15)))
            self.assertIn('/data/two.bin', im.romfs)
            with self.assertRaises(InputError):
                im.romfs.read('/missing.bin')

    def test_card_image(self):
        self.check(self.write(ncsd(ncch(FILES), pad_to=0x20000)))

    def test_trimmed_and_untrimmed_read_the_same(self):
        part = ncch(FILES)
        self.check(self.write(ncsd(part)))
        self.check(self.write(ncsd(part, pad_to=0x40000)))

    def test_bare_partition_and_romfs(self):
        self.check(self.write(ncch(FILES)))
        self.check(self.write(romfs(FILES)), product='')

    def test_encrypted_partition_refused(self):
        path = self.write(ncsd(ncch(FILES, plain=False)))
        with self.assertRaises(container.ImageEncrypted) as ctx:
            container.open_image(path)
        self.assertIn('encrypted', str(ctx.exception))
        self.assertIsInstance(ctx.exception, InputError)

    def test_not_an_image(self):
        for data in (b'', b'hello' * 200, bytes(0x400)):
            with self.assertRaises(container.NotCtrImage):
                container.open_image(self.write(data))
        with self.assertRaises(container.NotCtrImage):
            container.open_image(os.path.dirname(os.path.abspath(__file__)))

    def test_cut_short(self):
        image = ncsd(ncch(FILES))
        cut = image.index(bytes(range(200))) + 50                 # inside /data/one.bin
        with container.open_image(self.write(image[:cut])) as im:
            self.assertEqual(im.romfs.read('/data/deep/three.bin'), FILES['/data/deep/three.bin'])
            with self.assertRaises(container.NotCtrImage):
                im.romfs.read('/data/one.bin')


def packed(parts):
    """An archive entry: u32 n, n x {kind, number, offset, size}, then the parts."""
    head = 4 + 16 * len(parts)
    table, body, at = bytearray(struct.pack('<I', len(parts))), bytearray(), head
    for kind, number, data in parts:
        table += struct.pack('<4I', kind, number, at, len(data))
        body += data
        at += len(data)
    return bytes(table + body)


def archive(entries):
    data, index = bytearray(), bytearray(struct.pack('<I', len(entries)))
    for i, e in enumerate(entries):
        index += struct.pack('<4I', 100 + i, len(data), len(e), 7)
        data += e
    return bytes(index), bytes(data)


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.entries = [packed([(9, 0, b'CGFX model one'), (11, 5, b'an animation')]),
                        b'\x00\x00\x00\x00raw',
                        packed([(9, 0, b'CGFX model two'), (9, 1, b'CGFX model one'), (16, 0, b'')])]
        self.index, self.data = archive(self.entries)

    def test_entries_and_parts(self):
        a = irarc.Archive(self.index, self.data)
        self.assertEqual([e.id for e in a.entries], [100, 101, 102])
        self.assertEqual(a.entry_bytes(1), self.entries[1])
        self.assertEqual([(p.kind, p.number, p.size) for p in a.parts(0)], [(9, 0, 14), (11, 5, 12)])
        self.assertEqual(a.parts(1), [])
        self.assertEqual(a.read(a.parts(2)[1]), b'CGFX model one')
        self.assertEqual(a.read(a.parts(2)[2]), b'')

    def test_find_by_hash(self):
        a = irarc.Archive(self.index, self.data)
        want = hashlib.sha1(b'CGFX model one').hexdigest()
        found = a.find(14, want, kind=9)
        self.assertEqual([(p.entry, p.number) for p in found], [(0, 0), (2, 1)])
        self.assertEqual(a.find(14, want, kind=11), [])
        self.assertEqual(a.find(13, want), [])

    def test_window_data(self):
        fd, path = tempfile.mkstemp()
        os.close(fd)
        self.addCleanup(os.unlink, path)
        with open(path, 'wb') as f:
            f.write(b'pad!' + self.data)
        with open(path, 'rb') as f:
            a = irarc.Archive(self.index, container.Window(f, 4, len(self.data)))
            self.assertEqual(a.read(a.parts(0)[1]), b'an animation')

    def test_find_in_romfs(self):
        files = {'/a/one.idx': self.index, '/a/one.dat': self.data, '/b/other.bin': b'x' * len(self.data),
                 '/c/looks.idx': struct.pack('<I', 1) + struct.pack('<4I', 0, 0, 999, 0)}
        fd, path = tempfile.mkstemp(suffix='.3ds')
        os.close(fd)
        self.addCleanup(os.unlink, path)
        with open(path, 'wb') as f:
            f.write(ncsd(ncch(files)))
        with container.open_image(path) as im:
            found = irarc.find_in(im.romfs)
            self.assertEqual(sorted(found), [('/a/one.idx', '/a/one.dat'), ('/a/one.idx', '/b/other.bin')])
            a = irarc.Archive(im.romfs.read('/a/one.idx'), im.romfs.window('/a/one.dat'))
            self.assertEqual(a.read(a.parts(2)[0]), b'CGFX model two')

    def test_bad_index(self):
        with self.assertRaises(irarc.ArchiveError):
            irarc.Archive(b'\x05\x00', self.data)
        with self.assertRaises(irarc.ArchiveError):
            irarc.Archive(struct.pack('<I', 9) + self.index[4:], self.data)
        bad = bytearray(self.index)
        struct.pack_into('<I', bad, 4 + 8, len(self.data) + 1)  # the first entry runs past the data
        with self.assertRaises(irarc.ArchiveError):
            irarc.Archive(bytes(bad), self.data)


if __name__ == '__main__':
    unittest.main()
