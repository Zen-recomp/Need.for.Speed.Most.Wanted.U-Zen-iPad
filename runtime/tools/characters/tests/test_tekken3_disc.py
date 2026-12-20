"""The player's Tekken 3 disc image (tekken3/disc.py) and its data archive (tekken3/bns.py), on tiny made-up ISO 9660
images (.iso, raw Mode 2 and Mode 1 .bin, .cue sheets); the pinned hashes are swapped for the made-up files' own.

    python3 -m unittest discover tools/characters/tests -p 'test_tekken3_disc.py'
"""
import hashlib
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

from ttt2char import InputError                     # noqa: E402
from ttt2char.tekken3 import bns, disc, lz          # noqa: E402
from ttt2char.tekken3 import exe as X               # noqa: E402

SECTOR = 2048


# ----------------------------------------------------------------------------------------------- made-up game files
def program(contents):
    """A PS-X EXE whose image holds `contents` (the BNS table of contents) at bns.TOC."""
    load, size = 0x80010000, 0x15000
    image = bytearray(size)
    for n, (sector, length) in enumerate(contents):
        struct.pack_into('<II', image, bns.TOC - load + 8 * n, sector, length)
    head = bytearray(X.HEADER)
    head[:8] = X.MAGIC
    struct.pack_into('<4I', head, 0x10, 0x80011000, 0, load, size)
    return bytes(head) + bytes(image)


ENTRIES = {0: b'first entry', bns.PORTRAITS + 17: lz.encode_literals(b'a made-up picture'),
           242: bytes(range(256)) * 20, 302: b'last'}


def archive():
    """(BNS bytes, its table of contents) holding ENTRIES, each on a sector boundary."""
    data, contents = bytearray(), []
    for n in range(bns.ENTRIES):
        body = ENTRIES.get(n, b'')
        contents.append((len(data) // SECTOR if body else 0, len(body)))
        data += body + bytes(-len(body) % SECTOR)
    return bytes(data), contents


BNS_DATA, CONTENTS = archive()
EXE_DATA = program(CONTENTS)
CNF = b'BOOT = cdrom:\\TEKKEN3\\SCES_012.37;1\r\nOTHER = 1\r\n'


def pinned(exe=EXE_DATA, data=BNS_DATA):
    return {disc.EXE_PATH: (len(exe), hashlib.sha1(exe).hexdigest()),
            disc.BNS_PATH: (len(data), hashlib.sha1(data).hexdigest())}


# ----------------------------------------------------------------------------------------------- made-up images
def record(name, lba, size, folder):
    n = len(name)
    r = bytearray(33 + n + (1 - n % 2))
    r[0] = len(r)
    struct.pack_into('<I', r, 2, lba)
    struct.pack_into('>I', r, 6, lba)
    struct.pack_into('<I', r, 10, size)
    struct.pack_into('>I', r, 14, size)
    r[25] = 2 if folder else 0
    struct.pack_into('<H', r, 28, 1)
    struct.pack_into('>H', r, 30, 1)
    r[32] = n
    r[33:33 + n] = name
    return bytes(r)


def folder_bytes(records):
    """Folder records laid in sectors (a record never crosses a sector's end)."""
    out = bytearray()
    for r in records:
        if len(out) % SECTOR + len(r) > SECTOR:
            out += bytes(-len(out) % SECTOR)
        out += r
    return bytes(out) + bytes(-len(out) % SECTOR)


def iso9660(files, volume='TEKKEN3', outside=()):
    """A 2048-byte-sector image: files {'/A/B.EXT': bytes} (one folder level), plus `outside`: names of root files
    whose extent lies past the image's end (as the disc's audio-track entries do)."""
    tree = {}
    for path in files:
        parts = path.strip('/').split('/')
        tree.setdefault(parts[0] if len(parts) == 2 else '', []).append(path)
    sizes = {}                                      # folder name -> sectors
    names = sorted(k for k in tree if k)
    # pass 1: folder sizes (records only depend on names)
    def records_of(folder, places, own, parent):
        recs = [record(b'\0', own[0], own[1], True), record(b'\1', parent[0], parent[1], True)]
        for name, (lba, size, is_folder) in sorted(places.items()):
            recs.append(record(name.encode() + (b'' if is_folder else b';1'), lba, size, is_folder))
        return folder_bytes(recs)
    lba = 18
    layout = {}
    root_places = {k: (0, SECTOR, True) for k in names}
    root_places.update({p.strip('/'): (0, len(files[p]), False) for p in tree.get('', [])})
    root_places.update({n: (10 ** 6, 12345, False) for n in outside})
    sizes[''] = len(records_of('', root_places, (0, 0), (0, 0))) // SECTOR
    for k in names:
        places = {p.split('/')[-1]: (0, len(files[p]), False) for p in tree[k]}
        sizes[k] = len(records_of(k, places, (0, 0), (0, 0))) // SECTOR
    for k in [''] + names:
        layout[k] = lba
        lba += sizes[k]
    file_lba = {}
    for p in sorted(files):
        file_lba[p] = lba
        lba += (len(files[p]) + SECTOR - 1) // SECTOR
    image = bytearray(lba * SECTOR)
    root = (layout[''], sizes[''] * SECTOR)
    root_places = {k: (layout[k], sizes[k] * SECTOR, True) for k in names}
    root_places.update({p.strip('/'): (file_lba[p], len(files[p]), False) for p in tree.get('', [])})
    root_places.update({n: (10 ** 6, 12345, False) for n in outside})
    image[root[0] * SECTOR:root[0] * SECTOR + root[1]] = records_of('', root_places, root, root)
    for k in names:
        own = (layout[k], sizes[k] * SECTOR)
        places = {p.split('/')[-1]: (file_lba[p], len(files[p]), False) for p in tree[k]}
        image[own[0] * SECTOR:own[0] * SECTOR + own[1]] = records_of(k, places, own, root)
    for p, body in files.items():
        image[file_lba[p] * SECTOR:file_lba[p] * SECTOR + len(body)] = body
    pvd = bytearray(SECTOR)
    pvd[0], pvd[1:6], pvd[6] = 1, b'CD001', 1
    pvd[40:72] = volume.encode().ljust(32)
    pvd[156:156 + 34] = record(b'\0', root[0], root[1], True)
    image[16 * SECTOR:17 * SECTOR] = pvd
    image[17 * SECTOR:17 * SECTOR + 6] = b'\xffCD001'
    return bytes(image)


def raw(iso, mode=2):
    """The 2048-byte sectors as raw 2352-byte ones (sync, header, Mode 2 Form 1 subheader or Mode 1)."""
    out = bytearray()
    for k in range(len(iso) // SECTOR):
        m = k + 150
        bcd = [(v // 10) << 4 | v % 10 for v in (m // 4500, m // 75 % 60, m % 75)]
        head = disc.SYNC + bytes(bcd + [mode])
        if mode == 2:
            head += bytes([0, 0, 8, 0, 0, 0, 8, 0])
        body = head + iso[k * SECTOR:(k + 1) * SECTOR]
        out += body + bytes(2352 - len(body))
    return bytes(out)


def game_files(cnf=CNF, exe=EXE_DATA, data=BNS_DATA):
    files = {'/SYSTEM.CNF': cnf, '/TEKKEN3/SCES_012.37': exe, '/TEKKEN3/TEKKEN3.BNS': data,
             '/TEKKEN3/TEKKEN3.XAS': b'\x5a' * 5000}
    files.update({'/F%02d.BIN' % k: b'filler %d' % k for k in range(60)})          # a root folder of 2 sectors
    return files


class Images(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(disc.PINNED, pinned())
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name, data, mode='wb'):
        path = os.path.join(self.tmp.name, name)
        with open(path, mode) as f:
            f.write(data)
        return path

    def assertGame(self, path):
        info = disc.check(path)
        self.assertTrue(info['found'], info['error'])
        self.assertIsNone(info['error'])
        self.assertIn('SCES-01237', info['title'])
        with disc.open_copy(path) as copy:
            self.assertEqual(copy.exe.pc0, 0x80011000)
            self.assertEqual(copy.bns(242), ENTRIES[242])
            self.assertEqual(copy.bns(0), ENTRIES[0])
            self.assertEqual(copy.bns(302), b'last')
            self.assertEqual(copy.bns(5), b'')
            self.assertEqual(copy.archive.portrait(17), b'a made-up picture')
            self.assertEqual(copy.file('/SYSTEM.CNF'), CNF)
            self.assertEqual(copy.file('tekken3/sces_012.37;1'), EXE_DATA)
            self.assertEqual(copy.file('/F59.BIN'), b'filler 59')
            with self.assertRaises(KeyError):
                copy.file('/NONE.BIN')
            with self.assertRaises(IndexError):
                copy.bns(bns.ENTRIES)
        return info

    def refused(self, path, *words):
        info = disc.check(path)
        self.assertFalse(info['found'])
        self.assertTrue(info['error'].endswith(disc.ASK), info['error'])
        self.assertIn(info['kind'], disc.MESSAGES)       # (the launchers say it in the player's language by it)
        for w in words:
            self.assertIn(w, info['error'])
        with self.assertRaises(disc.NotTekken3) as e:
            disc.open_copy(path)
        self.assertIsInstance(e.exception, InputError)
        self.assertEqual(str(e.exception), info['error'])
        self.assertEqual((e.exception.kind, e.exception.path), (info['kind'], path))
        return info['error']

    # ---- the formats
    def test_iso(self):
        info = self.assertGame(self.write('game.iso', iso9660(game_files())))
        self.assertIn('2048-byte', info['title'])

    def test_raw_mode2_bin(self):
        info = self.assertGame(self.write('game.bin', raw(iso9660(game_files()))))
        self.assertIn('raw', info['title'])

    def test_raw_mode1_bin(self):
        self.assertGame(self.write('game.img', raw(iso9660(game_files()), mode=1)))

    def test_cue(self):
        self.write('Made Up (Track 1).bin', raw(iso9660(game_files())))
        self.write('Made Up (Track 2).bin', os.urandom(2352 * 20))
        cue = self.write('Made Up.cue', 'FILE "Made Up (Track 1).bin" BINARY\n  TRACK 01 MODE2/2352\n'
                         '    INDEX 01 00:00:00\nFILE "Made Up (Track 2).bin" BINARY\n  TRACK 02 AUDIO\n'
                         '    INDEX 00 00:00:00\n    INDEX 01 00:02:00\n', 'w')
        self.assertGame(cue)

    def test_cue_names_the_file_in_another_case(self):
        self.write('track.bin', raw(iso9660(game_files())))
        self.assertGame(self.write('x.cue', 'REM made up\r\nFILE "TRACK.BIN" BINARY\r\n  TRACK 1 MODE2/2352\r\n'
                                   '    INDEX 1 00:00:00\r\n', 'w'))

    def test_cue_of_an_iso_track(self):
        self.write('track.iso', iso9660(game_files()))
        self.assertGame(self.write('x.cue', 'FILE track.iso BINARY\n TRACK 01 MODE1/2048\n INDEX 01 00:00:00\n', 'w'))

    def test_merged_tracks_and_a_start_index(self):
        """one file: 10 sectors before the data track (its INDEX 01 at 00:00:10), the data track, then audio"""
        data = os.urandom(2352 * 10) + raw(iso9660(game_files())) + os.urandom(2352 * 30)
        self.write('all.bin', data)
        self.assertGame(self.write('all.cue', 'FILE "all.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:10\n'
                                   '  TRACK 02 AUDIO\n    INDEX 01 00:20:00\n', 'w'))

    def test_merged_bin_alone(self):
        self.assertGame(self.write('all.bin', raw(iso9660(game_files())) + os.urandom(2352 * 30)))

    def test_entries_outside_the_track_are_not_read(self):
        """the audio tracks' ISO entries point past the data track; the music file is never hashed"""
        files = game_files()
        files['/TEKKEN3/TEKKEN3.XAS'] = os.urandom(3000)
        self.assertGame(self.write('game.bin', raw(iso9660(files, outside=('TEKKEN3.DA', 'TEKKEN3.DMY')))))

    # ---- refused
    def test_other_bytes(self):
        with mock.patch.dict(disc.PINNED, pinned(data=BNS_DATA[:-1] + b'x')):
            self.refused(self.write('game.bin', raw(iso9660(game_files()))), 'not the original', 'TEKKEN3.BNS')
        changed = bytearray(BNS_DATA)
        changed[3000] ^= 1
        self.refused(self.write('mod.iso', iso9660(game_files(data=bytes(changed)))), 'TEKKEN3.BNS differs')
        exe = bytearray(EXE_DATA)
        exe[-1] ^= 1
        self.refused(self.write('mod2.iso', iso9660(game_files(exe=bytes(exe)))), 'SCES_012.37 differs')
        self.refused(self.write('mod3.iso', iso9660(game_files(data=BNS_DATA + bytes(SECTOR)))), 'holds')

    def test_the_real_hashes_refuse_made_up_files(self):
        with mock.patch.dict(disc.PINNED, {disc.EXE_PATH: (len(EXE_DATA), 'a3beaf2ee654ab0c8472c68fdc6ecdd99e31063f'),
                                           disc.BNS_PATH: (len(BNS_DATA), 'f7a69426729e1b8854ab14189a22847d47cd294d')}):
            self.refused(self.write('game.iso', iso9660(game_files())), 'differs')

    def test_other_game(self):
        self.refused(self.write('a.iso', iso9660(game_files(), volume='OTHERGAME')), 'not Tekken 3', 'OTHERGAME')
        files = game_files()
        del files['/SYSTEM.CNF']
        self.refused(self.write('b.iso', iso9660(files)), 'SYSTEM.CNF')
        files = game_files()
        del files['/TEKKEN3/TEKKEN3.BNS']
        self.refused(self.write('c.iso', iso9660(files)), 'TEKKEN3.BNS')

    def test_other_release(self):
        cnf = b'BOOT = cdrom:\\SLXX_999.99;1\r\n'
        self.refused(self.write('a.iso', iso9660(game_files(cnf=cnf))), 'another release', 'SLXX_999.99')
        self.refused(self.write('b.iso', iso9660(game_files(cnf=b'EVENT = 10\r\n'))), 'another release')

    def test_cut_short(self):
        image = raw(iso9660(game_files()))
        cut = self.write('nomusic.bin', image[:-2352 * 3])           # only the music file's sectors are missing
        self.assertTrue(disc.check(cut)['found'])
        self.refused(self.write('cut.bin', image[:-2352 * 5]), 'incomplete', 'TEKKEN3.BNS')
        self.refused(self.write('tiny.bin', image[:2352 * 10]), 'not a CD image')

    def test_compressed_images_and_archives(self):
        for name, magic, what in (('a.chd', b'MComprHD', 'CHD'), ('a.pbp', b'\0PBP', 'PBP'), ('a.ecm', b'ECM\0', 'ECM'),
                                  ('a.zip', b'PK\x03\x04', 'ZIP'), ('a.7z', b'7z\xbc\xaf\x27\x1c', '7-Zip')):
            self.refused(self.write(name, magic + bytes(4096)), what)

    def test_not_an_image(self):
        self.refused(self.write('x.bin', os.urandom(2352 * 40)), 'not a CD image')
        self.refused(self.write('y.iso', bytes(SECTOR * 40)), 'not a CD image')
        self.refused(self.tmp.name, 'is a folder')
        self.refused(os.path.join(self.tmp.name, 'none.bin'), 'there is no file')
        self.assertIn('none given', disc.check('')['error'])
        self.assertIn('none given', disc.check(None)['error'])

    def test_bad_cue_sheets(self):
        self.write('t.bin', raw(iso9660(game_files())))
        self.refused(self.write('a.cue', 'FILE "t.bin" BINARY\n TRACK 01 AUDIO\n INDEX 01 00:00:00\n', 'w'), 'audio')
        self.refused(self.write('b.cue', 'FILE "gone.bin" BINARY\n TRACK 01 MODE2/2352\n INDEX 01 00:00:00\n', 'w'),
                     'gone.bin', 'missing')
        self.refused(self.write('c.cue', 'REM nothing here\n', 'w'), 'no track')
        self.refused(self.write('d.cue', 'FILE "t.bin" BINARY\n TRACK 01 MODE2/2336\n', 'w'), 'MODE2/2336')
        self.refused(self.write('e.cue', ' TRACK 01 MODE2/2352\n', 'w'), 'before any FILE')

    def test_contents_past_the_archive(self):
        bad = list(CONTENTS)
        bad[100] = (len(BNS_DATA) // SECTOR, 10)
        exe = program(bad)
        with mock.patch.dict(disc.PINNED, pinned(exe=exe)):
            self.refused(self.write('a.iso', iso9660(game_files(exe=exe))), 'cannot be read', 'entry 100')


class Archive(unittest.TestCase):
    def test_entries(self):
        a = bns.Archive(lambda off, n: BNS_DATA[off:off + n], len(BNS_DATA), CONTENTS)
        self.assertEqual(len(a), bns.ENTRIES)
        self.assertEqual(a.entry(242), ENTRIES[242])
        self.assertEqual(a.portrait(17), b'a made-up picture')
        with self.assertRaises(IndexError):
            a.entry(-1)
        with self.assertRaises(ValueError):
            bns.Archive(lambda off, n: b'', 100, [(0, 101)])

    def test_toc_from_the_program(self):
        e = X.Exe(EXE_DATA)
        self.assertEqual(bns.toc(e), [tuple(c) for c in CONTENTS])
        image = bytearray(bns.LOAD_INDEX + 2 * bns.ENTRIES - 0x80010000)
        struct.pack_into('<3H', image, bns.LOAD_INDEX - 0x80010000, 5, 6, 0)
        head = bytearray(X.HEADER)
        head[:8] = X.MAGIC
        struct.pack_into('<4I', head, 0x10, 0x80010000, 0, 0x80010000, len(image))
        found = bns.load_index(X.Exe(bytes(head) + bytes(image)))
        self.assertEqual((len(found), found[:3]), (bns.ENTRIES, [5, 6, 0]))

    def test_slot_entries(self):
        self.assertEqual(bns.slot_entry(0, 0), 71)
        self.assertEqual(bns.slot_entry(2, 'moveset'), 71 + 8 + 3)
        self.assertEqual(bns.slot_entry(51, 'model'), 71 + 204)
        for slot, part in ((52, 0), (-1, 0), (0, 4), (0, 'name')):
            with self.assertRaises(ValueError):
                bns.slot_entry(slot, part)

    def test_containers(self):
        parts = [b'alpha', b'', b'gamma!']
        head = 4 + 8 * len(parts) + 4
        table, body, off = b'', b'', head
        for p in parts:
            table += struct.pack('<II', off if p else 0, len(p))
            body += p
            off += len(p)
        data = struct.pack('<I', len(parts)) + table + b'\xff' * 4 + body
        self.assertEqual(bns.items(data), [(head, 5), (0, 0), (head + 5, 6)])
        self.assertEqual(bns.item(data, 0), b'alpha')
        self.assertIsNone(bns.item(data, 1))
        self.assertEqual(bns.item(data, 2), b'gamma!')
        self.assertIsNone(bns.item(data, 3))
        self.assertIsNone(bns.items(b'\0' * 16))
        self.assertIsNone(bns.items(struct.pack('<III', 1, 12, 100)))            # a part past the end
        self.assertIsNone(bns.items(struct.pack('<III', 1000, 0, 0)))            # a table past the end
        self.assertIsNone(bns.items(None))


if __name__ == '__main__':
    unittest.main()
