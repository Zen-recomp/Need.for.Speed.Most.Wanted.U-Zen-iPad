"""Unit tests of the shared step (what the added fighters share, shared/): the layout look-ups it makes thousands of
times (lmb.Lmb's indexes) give what a scan of the whole layout gives after every kind of edit; shared/ says which
packs it was made for (pack.MADE_FOR) and launcher.py status says which are not in it (an add or update stopped in
its last step); import_character.py --only-shared finishes them; its progress lines; a remove stopped once the
packs go removes them all. Made-up layouts and folders only; no game files needed.

    python3 -m unittest tools/characters/tests/test_shared_step.py
"""
import contextlib
import importlib.util
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, HERE)

import launcher                                       # noqa: E402
from ttt2char import importer, pack, shared, signals, source   # noqa: E402
from ttt2char.tekken7 import autodump                 # noqa: E402
from ttt2char.ttt2 import lmb                         # noqa: E402

spec = importlib.util.spec_from_file_location('import_character', os.path.join(HERE, 'import_character.py'))
import_character = importlib.util.module_from_spec(spec)
spec.loader.exec_module(import_character)


def write(path, text=''):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


# ------------------------------------------------------------------------------------------------ the layout look-ups
def payload_of_symbols(names):
    out = [struct.pack('>I', len(names))]
    for name in names:
        b = name.encode('latin1')
        out.append(struct.pack('>I', len(b)) + b + bytes(((len(b) + 4) & ~3) - len(b)))
    return b''.join(out)


def records(t, rows):
    fmt = lmb.Records.FORMATS[t]
    return lmb.Records(t, struct.pack('>I', len(rows)) + b''.join(struct.pack(fmt, *r) for r in rows))


def words(t, values):
    return lmb.Words(t, struct.pack('>%dI' % len(values), *values))


def square(atlas):
    return lmb.Graphic(atlas, [[0, 0, 0, 0], [8, 0, 1, 0], [8, 8, 1, 1], [0, 8, 0, 1]], [0, 1, 2, 0, 2, 3])


def made_up_layout():
    """A small layout as the title's are made: two pictures (shapes 1, 2), a sprite (5) with a label per fighter that
    puts one of them at its depth 0 under the name 'pic', and the root (6) that places the sprite."""
    names = ['', 'face_a', 'face_b', 'pic', 'holder', 'page']
    sym = {n: k for k, n in enumerate(names)}
    lm = lmb.Lmb()
    lm.header = b'LMB\0' + bytes(0x3C)
    lm.trailer = b''
    face = lmb.Sprite(5, 1, [lmb.Label(sym['face_a'], 0), lmb.Label(sym['face_b'], 1)],
                      [lmb.Frame(0, [lmb.Place(char=1, pid=0, name=sym['pic'], depth=0)]),
                       lmb.Frame(1, [lmb.Place(char=2, pid=1, name=sym['pic'], depth=0, mode=lmb.MODE_REPLACE)])],
                      [lmb.Frame(0, [lmb.Place(char=1, pid=0, name=sym['pic'], depth=0)], True),
                       lmb.Frame(1, [lmb.Place(char=2, pid=1, name=sym['pic'], depth=0)], True)])
    root = lmb.Sprite(6, 1, [], [lmb.Frame(0, [lmb.Place(char=5, pid=2, name=sym['holder'], depth=0),
                                                lmb.Remove(3)])])
    lm.items = [lmb.Symbols(payload_of_symbols(names)), records(lmb.T_COLORS, []),
                records(lmb.T_MATRICES, [(1, 0, 0, 1, 0, 0)]), records(lmb.T_POSITIONS, [(0, 0)]),
                records(lmb.T_BOUNDS, [(0, 0, 8, 8)]), records(lmb.T_ATLASES, [(0, sym['page'], 64, 64)]),
                words(lmb.T_PROPS, [0, 1, 2, 6, 0xFFFFFFFF, 6, 1 << 16, 0x42700000, 0x44A00000, 0x44340000, 0, 0]),
                words(lmb.T_COUNTS, [2, 0, 2, 0]),
                lmb.Shape(1, 0, [square(0)]), lmb.Shape(2, 0, [square(0)]),
                lmb.Raw(0x0007, struct.pack('>I', 3)), face, root, lmb.Raw(lmb.T_END, b'')]
    lm.props[3] = 40                                    # (room for new characters below the root's id)
    return lmb.Lmb.read(lm.write())


def scanned(lm):
    """What the look-ups give found by scanning the whole layout (as lmb.py did before its indexes)."""
    s = lm.symbols
    ids = {x.id for x in lm.items if isinstance(x, (lmb.Shape, lmb.Sprite))}
    ids |= {struct.unpack_from('>I', x.payload)[0] for x in lm.items if isinstance(x, lmb.Raw) and x.type == 0x0007}
    pid = max([c.pid for sp in lm.sprites() for _, c in sp.all_children()
               if isinstance(c, lmb.Place) and c.pid != lmb.NO_ID] + [-1]) + 1
    named = {name: [(sp, f, c) for sp in lm.sprites() for f, c in sp.all_children()
                    if isinstance(c, lmb.Place) and c.name == s.index(name) and c.mode == lmb.MODE_PLACE]
             for name in set(s)}
    chars = {}
    for x in lm.items:
        if isinstance(x, (lmb.Shape, lmb.Sprite)):
            chars.setdefault(x.id, x)
    return ids, pid, named, chars, {name: s.index(name) for name in set(s)}


class LayoutLookups(unittest.TestCase):
    def same(self, lm, why):
        ids, pid, named, chars, symbols = scanned(lm)
        self.assertEqual(lm.used_ids(), ids, why)
        self.assertEqual(lm.next_placement_id(), pid, why)
        for name, hits in named.items():
            self.assertEqual([tuple(map(id, h)) for h in lm.find_named(name)], [tuple(map(id, h)) for h in hits],
                             '%s: %s' % (why, name))
        self.assertEqual(lm.find_named('no such name'), [], why)
        for cid in range(0, 50):
            self.assertIs(lm.char(cid), chars.get(cid), '%s: %d' % (why, cid))
        for name, k in symbols.items():
            self.assertEqual(lm.symbol(name, add=False), k, why)

    def test_the_same_as_a_scan_after_every_edit(self):
        lm = made_up_layout()
        self.same(lm, 'as read')
        face = lm.char(5)
        lm.find_named('pic')                            # (its list made before the edits: they must change it)
        mine = lm.take_id(below=5)
        self.assertEqual(mine, 4)                       # (3 is another character's: 0x0007)
        lm.add_shape(mine, [square(0)])
        self.same(lm, 'a shape added')
        lm.add_label_like(face, 'face_a', 'face_c', {1: mine})
        self.same(lm, 'a label like another, with its picture')
        lm.add_label_like(face, 'face_b', 'face_d', {2: mine})
        self.same(lm, 'a label of a replaced picture')
        lm.find_named('holder')
        copy = lm.clone_sprite(5, lm.take_id(above=6), {1: 2})
        self.same(lm, 'a sprite cloned')
        root = lm.char(6)
        lm.clone_depth(root, 0, 1, char=copy.id, name='holder2')
        self.same(lm, 'a depth cloned under a new name')
        lm.clone_depth(face, 0, 1, char=mine)
        self.same(lm, 'a depth cloned under the same name')
        lm.insert_depth(root, 0)
        self.same(lm, 'a depth inserted')
        lm.symbol('new name')
        lm.symbol('pic')
        self.same(lm, 'symbols added')
        # (an edit the indexes do not follow, said with edited(); then written and read back)
        face.frames[0].children.append(lmb.Place(char=mine, pid=90, name=lm.symbol('pic'), depth=2))
        lm.edited()
        self.same(lm, 'an edit said with edited()')
        again = lmb.Lmb.read(lm.write())
        self.same(again, 'written and read back')
        self.assertEqual(again.write(), lm.write())

    def test_items_added_otherwise_are_seen(self):
        lm = made_up_layout()
        lm.find_named('pic')
        lm.next_placement_id()
        sprite = lmb.Sprite(7, 1, [], [lmb.Frame(0, [lmb.Place(char=1, pid=40, name=lm.symbol('pic'), depth=0)])])
        lm.items.insert(len(lm.items) - 1, sprite)      # (not through add_sprite: the item count changes)
        self.same(lm, 'a sprite put in the items')


# ------------------------------------------------------------------------------------------------ what shared/ holds
def made_pack(folder, code, slot, text=''):
    write(os.path.join(folder, code, 'character.ini'),
          'format = %d\ncode = %s\ndonor = jun\nsex = female\nslot = %d\n%s' % (pack.PACK_FORMAT, code, slot, text))
    write(os.path.join(folder, code, code + '.nud'), 'model')
    return os.path.join(folder, code)


def read_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def made_for(folder, *codes):
    """shared/ in folder as a build made it for the packs of `codes` as they are now."""
    places = {p['code']: (k, p['path']) for k, p in pack.loaded(pack.installed(folder))}
    write(os.path.join(folder, pack.SHARED, 'keys', '00000001.bin'), 'layout')
    with open(os.path.join(folder, pack.SHARED, pack.MADE_FOR), 'wb') as f:
        f.write(pack.made_for([(places[c][0], c, places[c][1]) for c in codes]))


class MadeFor(unittest.TestCase):
    def test_the_stamp_follows_what_shared_takes_from_a_pack(self):
        with tempfile.TemporaryDirectory() as d:
            path = made_pack(d, 'kzm', 0)
            write(os.path.join(path, 'source', 'pictures.json'), '{"a": 1}')
            write(os.path.join(path, 'source', 'bust.png'), 'png')
            stamps = [pack.shared_stamp(path)]
            write(os.path.join(path, 'kzm.nud'), 'another model')               # (not what shared/ takes)
            self.assertEqual(pack.shared_stamp(path), stamps[0])
            for name, text in (('character.ini', 'format = 1\ncode = kzm\nslot = 0\nrevision = 2\n'),
                               ('colours.json', '[1]'), ('source/pictures.json', '{"a": 2}'),
                               ('source/bust.png', 'a bigger png'), ('shop.bxml', 'shop')):
                write(os.path.join(path, name), text)
                stamps.append(pack.shared_stamp(path))
            self.assertEqual(len(set(stamps)), len(stamps), stamps)

    def test_packs_shared_was_not_made_for(self):
        with tempfile.TemporaryDirectory() as d:
            made_pack(d, 'kzm', 0)
            chloe = made_pack(d, 'dnc', 1)
            made_for(d, 'kzm', 'dnc')
            self.assertEqual(pack.unshared(d), set())
            self.assertEqual(read_json(os.path.join(d, pack.SHARED, pack.MADE_FOR))['format'], 1)
            with open(os.path.join(chloe, 'character.ini'), 'a') as f:
                f.write('revision = 3\n')                                       # (updated, shared/ left as it was)
            self.assertEqual(pack.unshared(d), {'dnc'})
            made_pack(d, 'gon', 2)                                              # (added, stopped before shared/)
            self.assertEqual(pack.unshared(d), {'dnc', 'gon'})
            pack.restamp(d, {'dnc'})                                            # (--no-shared: as it is now)
            self.assertEqual(pack.unshared(d), {'gon'})
            made_for(d, 'kzm', 'dnc', 'gon')
            self.assertEqual(pack.unshared(d), set())

    def test_a_pack_listed_at_another_place(self):
        with tempfile.TemporaryDirectory() as d:
            made_pack(d, 'kzm', 0)
            made_pack(d, 'dnc', 1)
            made_for(d, 'kzm', 'dnc')
            listed = read_json(os.path.join(d, pack.SHARED, pack.MADE_FOR))
            listed['fighters'][1]['place'] = 5
            write(os.path.join(d, pack.SHARED, pack.MADE_FOR), json.dumps(listed))
            self.assertEqual(pack.unshared(d), {'dnc'})

    def test_a_shared_made_before_it_said(self):
        # (no MADE_FOR, or one that cannot be read: the packs newer than shared/'s files were made after it)
        with tempfile.TemporaryDirectory() as d:
            kazumi, gon = made_pack(d, 'kzm', 0), made_pack(d, 'gon', 1)
            write(os.path.join(d, pack.SHARED, 'keys', '00000001.bin'), 'layout')
            write(os.path.join(d, pack.SHARED, 'grid.ini'), 'grid = rows\n')
            for path, when in ((os.path.join(kazumi, 'character.ini'), 1000), (os.path.join(d, pack.SHARED, 'keys',
                               '00000001.bin'), 2000), (os.path.join(d, pack.SHARED, 'grid.ini'), 2100),
                               (os.path.join(gon, 'character.ini'), 3000)):
                os.utime(path, (when, when))
            self.assertEqual(pack.unshared(d), {'gon'})
            write(os.path.join(d, pack.SHARED, pack.MADE_FOR), 'not json')
            os.utime(os.path.join(d, pack.SHARED, pack.MADE_FOR), (2200, 2200))
            self.assertIsNone(pack.read_made_for(d))
            self.assertEqual(pack.unshared(d), {'gon'})

    def test_no_shared_holds_none_and_outdated_packs_are_not_asked_about(self):
        with tempfile.TemporaryDirectory() as d:
            made_pack(d, 'kzm', 0)
            write(os.path.join(d, 'elz', 'character.ini'), 'format = %d\ncode = elz\ndonor = jun\nslot = 2\n'
                  % (pack.PACK_FORMAT + 1))                                     # (a newer version's: not loaded)
            self.assertEqual(pack.unshared(d), {'kzm'})

    def test_build_says_what_it_was_made_for_and_how_far_it_is(self):
        with tempfile.TemporaryDirectory() as d:
            kazumi = made_pack(d, 'kzm', 0)
            told = []

            def shared_files(*args, progress=None, **kwargs):
                for k in range(1, 4):
                    progress(k, 3)
                return {'keys/00000002.bin': b'new'}
            with mock.patch.object(shared, 'fighters_of', return_value=[(0, mock.Mock(CODE='kzm'), kazumi)]), \
                    mock.patch.object(shared, 'own_sources', return_value=({}, [])), \
                    mock.patch.object(shared.art, 'shared_files', side_effect=shared_files), \
                    mock.patch.object(shared, 'palettes', return_value={}), \
                    mock.patch.object(shared, 'name_calls', return_value={}), \
                    mock.patch.object(shared, 'subtitle_file', return_value={}):
                shared.build(None, None, None, d, {}, progress=lambda done, total: told.append((done, total)))
            self.assertEqual(told, [(1, 5), (2, 5), (3, 5), (4, 5), (5, 5)])
            self.assertEqual(pack.read_made_for(d), {'kzm': (0, pack.shared_stamp(kazumi))})
            self.assertEqual(pack.unshared(d), set())


# ------------------------------------------------------------------------------------------------ the launcher's side
def current_kazumi(packs):
    """Kazumi's pack as this version makes it (nothing to update in it)."""
    return made_pack(packs, 'kzm', 0, 'revision = %d\nsubtitle_languages = %s\n'
                     % (pack.revision(importer.definition('kazumi')), ' '.join(source.SUBTITLE_LANGUAGES)))


class Status(unittest.TestCase):
    def test_a_pack_shared_was_not_made_for_is_one_to_update(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, HOME=d, TTT2_CHARACTERS=os.path.join(d, 'packs')), \
                mock.patch.object(autodump, 'FILES', os.path.join(d, 'files')), \
                mock.patch.object(source, 'find_tekken8', return_value=None):
            packs = os.path.join(d, 'packs')
            current_kazumi(packs)

            def kazumi():
                k = {f['name']: f for f in launcher.status(None, os.path.join(d, 'movesets'))['fighters']}['kazumi']
                return k['update'], k['update_pack'], k['unshared']
            self.assertEqual(kazumi(), (True, False, True))                    # (no shared/: stopped before it)
            made_for(packs, 'kzm')
            self.assertEqual(kazumi(), (False, False, False))
            with open(os.path.join(packs, 'kzm', 'character.ini'), 'a') as f:
                f.write('without_subtitles = 1\n')                              # (its pack to update, and unshared)
            self.assertEqual(kazumi(), (True, True, True))


class Lines(unittest.TestCase):
    def main(self, args):
        """import_character.main(args) -> (exit code, its @ lines)."""
        out = io.StringIO()
        code = 0
        with mock.patch.object(sys, 'argv', ['import_character.py'] + args), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()), mock.patch.object(signals, 'stop_on_signals'):
            try:
                import_character.main()
            except SystemExit as e:
                code = 1 if isinstance(e.code, str) else e.code or 0
        return code, [line for line in out.getvalue().splitlines() if line.startswith('@')]

    def test_only_shared_finishes_an_add_stopped_in_its_last_step(self):
        def make_shared(tekken7, game, out, progress=None, **kwargs):
            for k in (1, 2):
                progress(k, 2)
        with tempfile.TemporaryDirectory() as d:
            current_kazumi(d)
            with mock.patch.object(autodump, 'tekken7_library', return_value=('s', 'l', 't7')), \
                    mock.patch.object(importer, 'tekken7_paks'), \
                    mock.patch.object(importer, 'make_shared', side_effect=make_shared) as called, \
                    mock.patch.object(importer, 'run') as imported:
                code, lines = self.main(['kazumi', 'chloe', '--only-shared', '--game', 'g', '--out', d, '--progress'])
            self.assertEqual(code, 0)
            self.assertEqual(lines, ['@step shared', '@progress 1 2', '@progress 2 2', '@added kazumi',
                                     '@skipped chloe it is not added', '@done'])
            called.assert_called_once()
            imported.assert_not_called()                                        # (no pack is made again)

    def test_only_shared_is_no_remove(self):
        with tempfile.TemporaryDirectory() as d:
            code, lines = self.main(['kazumi', '--only-shared', '--remove', '--game', 'g', '--out', d, '--progress'])
        self.assertEqual((code, lines), (2, []))                             # (as a command line mistake)

    def test_the_shared_steps_progress_in_an_add(self):
        def imported(name, tekken7, movesets, game, out, make_shared, files, outfits=True, progress=None):
            return current_kazumi(out)

        def make_shared(tekken7, game, out, progress=None, **kwargs):
            progress(3, 3)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(autodump, 'tekken7_library', return_value=('s', 'l', 't7')), \
                mock.patch('ttt2char.tekken7.pak.Paks'), mock.patch.object(importer, 'tekken7_paks'), \
                mock.patch.object(importer, 'saved_movesets', return_value={26: 'k', 8: 'h'}), \
                mock.patch.object(autodump, 'unsaved_files', return_value=[]), \
                mock.patch('ttt2char.tekken7.subtitles.saved', return_value=True), \
                mock.patch.object(importer, 'run', side_effect=imported), \
                mock.patch.object(importer, 'make_shared', side_effect=make_shared):
            code, lines = self.main(['kazumi', '--game', 'g', '--out', d, '--progress'])
        self.assertEqual((code, lines), (0, ['@step fighter kazumi 1 1', '@added kazumi', '@step shared',
                                             '@progress 3 3', '@done']))

    def test_a_remove_stopped_once_the_packs_go_removes_them_all(self):
        # (shared/ is made without them first: a Cancel after it waits for every pack named to go, so that none is
        # left that shared/ lacks)
        self.addCleanup(signals._state.update, dict(signals._state))
        real = pack.remove
        gone = []

        def remove(path):
            if not gone:
                signals._handler(15, None)                  # (the launcher's Cancel arrives with the first one)
            gone.append(os.path.basename(path))
            real(path)
        with tempfile.TemporaryDirectory() as d:
            for code, slot in (('kzm', 0), ('dnc', 1), ('elz', 2)):
                made_pack(d, code, slot)
            with mock.patch.object(autodump, 'tekken7_library', return_value=('s', 'l', 't7')), \
                    mock.patch.object(importer, 'tekken7_paks'), mock.patch.object(importer, 'ttt2_folder'), \
                    mock.patch.object(importer, 'make_shared'), mock.patch.object(pack, 'remove', side_effect=remove):
                code, lines = self.main(['--remove', 'kazumi', 'chloe', '--game', 'g', '--out', d, '--progress'])
            self.assertEqual(code, 128 + 15)
            self.assertEqual(lines, ['@step shared', '@removed kazumi', '@removed chloe'])
            self.assertEqual(sorted(gone), ['dnc', 'kzm'])
            self.assertEqual(os.listdir(d), ['elz'])


# ------------------------------------------------------------------------------------------------ pages made once
class Pages(unittest.TestCase):
    def test_a_page_encoded_once_is_the_same_texture(self):
        import numpy as np
        from ttt2char.convert import art
        from ttt2char.ttt2 import nut
        page = (np.arange(16 * 32 * 4, dtype=np.uint32).reshape(16, 32, 4) * 7 % 256).astype(np.uint8)
        for threads in (0, 2):
            encoder = art.Encoder(threads)
            try:
                first = art.Title(encoder).texture(page, 3)
                with mock.patch.object(art, '_page_mips') as made:
                    again = art.Title(encoder).texture(page.copy(), 9)       # (another layout's Title, the same page)
                made.assert_not_called()
                other = page.copy()
                other[0, 0, 0] ^= 1
                third = art.Title(encoder).texture(other, 3)
                self.assertEqual(art.Encoder.done(first), nut.make_texture(page, 3, fmt=2, mips=1))
                self.assertEqual(art.Encoder.done(again), nut.make_texture(page, 9, fmt=2, mips=1))
                self.assertEqual(art.Encoder.done(third), nut.make_texture(other, 3, fmt=2, mips=1))
                self.assertEqual(len(encoder.made), 2)
                self.assertEqual(art.Encoder.written([first, third]),
                                 nut.write([nut.make_texture(page, 3, fmt=2, mips=1),
                                            nut.make_texture(other, 3, fmt=2, mips=1)]))
            finally:
                encoder.close()

    def test_distinct_blocks_encode_to_the_same_bytes(self):
        import numpy as np
        from ttt2char import bc
        rng = np.random.default_rng(5)
        flat = np.zeros((64, 96, 4), np.uint8)
        flat[8:40, 16:80] = (200, 30, 60, 255)                          # (empty and flat blocks, repeated)
        flat[20:24, 20:60] = rng.integers(0, 256, (4, 40, 4), dtype=np.uint8)
        noisy = rng.integers(0, 256, (36, 20, 4), dtype=np.uint8)       # (all different, padded edges)
        smooth = np.dstack(list(np.meshgrid(np.arange(128), np.arange(64))) + [np.full((64, 128), 9)] * 2) % 256
        one = np.full((4, 4, 3), 77, np.uint8)
        for img in (flat, noisy, smooth.astype(np.uint8), one, flat[:, :, :3]):
            for fmt in (0, 2):
                self.assertEqual(bc.encode(img, fmt, distinct=True), bc.encode(img, fmt))


class Decoding(unittest.TestCase):
    def test_pillows_bc3_decoder_gives_ours(self):
        import numpy as np
        from ttt2char import bc
        rng = np.random.default_rng(3)
        for w, h in ((64, 32), (13, 7), (4, 4), (260, 8)):
            data = rng.integers(0, 256, ((w + 3) // 4) * ((h + 3) // 4) * 16, dtype=np.uint8).tobytes()
            mine = bc.decode_bc3(data, w, h)
            np.testing.assert_array_equal(mine, bc._decode_bc3(data, w, h))
            self.assertTrue(mine.flags.writeable and mine.flags.c_contiguous)
        with self.assertRaises(ValueError):
            bc.decode_bc3(b'\0' * 15, 4, 4)                              # (too short: as it said before)


if __name__ == '__main__':
    unittest.main()
