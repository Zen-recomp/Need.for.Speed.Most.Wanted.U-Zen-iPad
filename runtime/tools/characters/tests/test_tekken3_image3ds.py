"""What the launchers are told about the 3DS game image chosen for a Tekken 3 fighter's other look
(tekken3/image3ds.py check), on tiny made-up card images (test_ctr_container's), and what launcher.py says of both
copies a Tekken 3 fighter is read from (its disc image, that 3DS image) and of his pack's look.

    python3 -m unittest discover tools/characters/tests -p 'test_tekken3_image3ds.py'
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import launcher                                                  # noqa: E402
from test_ctr_container import archive, ncch, ncsd, packed, romfs   # noqa: E402
from ttt2char import importer, pack                              # noqa: E402
from ttt2char.tekken3 import disc, image3ds                       # noqa: E402

MODEL = b'CGFX his model ' * 20
GAME = types.SimpleNamespace(NAME='Gon (a test)', LOOK_3DS={
    'game': 'A made-up 3DS game (CTR-P-TEST)', 'product': 'CTR-P-TEST',
    'model': (len(MODEL), hashlib.sha1(MODEL).hexdigest())})


def shared_made(folder):
    """shared/ said made for the packs the game loads in characters folder `folder` as they are now (its MADE_FOR, as
    an add writes it): none of them is unshared (pack.unshared), as after an add or update that ended."""
    os.makedirs(os.path.join(folder, pack.SHARED), exist_ok=True)
    with open(os.path.join(folder, pack.SHARED, pack.MADE_FOR), 'wb') as f:
        f.write(pack.made_for([(k, p['code'], p['path']) for k, p in pack.loaded(pack.installed(folder))]))


def files(model=MODEL):
    index, data = archive([packed([(9, 0, b'another part'), (9, 1, model)])])
    return {'/a/look.idx': index, '/a/look.dat': data, '/b/other.bin': b'x' * 40}


class Check(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, 'wb') as f:
            f.write(data)
        return path

    def check(self, path, kind, *words):
        info = image3ds.check(path, GAME)
        self.assertEqual(info['kind'], kind, info)
        self.assertEqual(info['title'], GAME.LOOK_3DS['game'])
        if kind is None:
            self.assertTrue(info['found'])
            self.assertIsNone(info['error'])
        else:
            self.assertFalse(info['found'])
            for w in words:
                self.assertIn(w, info['error'])
        return info

    def test_the_game_with_his_model(self):
        info = self.check(self.write('gon.3ds', ncsd(ncch(files()))), None)
        self.assertEqual(info['path'], os.path.join(self.dir.name, 'gon.3ds'))
        self.check(self.write('gon.cxi', ncch(files())), None)            # (its game partition alone)
        self.check(self.write('gon.romfs', romfs(files())), None)         # (a RomFS has no product code: its model)

    def test_refused(self):
        self.check(os.path.join(self.dir.name, 'none.3ds'), 'missing', 'none.3ds')
        self.check(self.dir.name, 'folder', 'is a folder')
        self.check(self.write('a.3ds', b'hello' * 200), 'not_3ds', 'not a 3DS game image')
        self.check(self.write('b.3ds', ncsd(ncch(files(), plain=False))), 'encrypted', 'encrypted', 'no key')
        self.check(self.write('c.3ds', ncsd(ncch(files(), product=b'CTR-P-OTHR'))), 'other_game', 'CTR-P-OTHR')
        self.check(self.write('d.3ds', ncsd(ncch(files(b'CGFX another model')))), 'no_model', 'Gon', 'another version')

    def test_needs_no_numpy(self):
        """launcher.py status asks at every refresh: neither check reads numpy (its import fails here)."""
        with tempfile.TemporaryDirectory() as home:
            fake = os.path.join(home, 'fake')
            os.makedirs(fake)
            with open(os.path.join(fake, 'numpy.py'), 'w') as f:
                f.write('raise ImportError("no numpy here")\n')
            image = self.write('gon.3ds', ncsd(ncch(files())))
            env = {k: v for k, v in os.environ.items() if not k.startswith(('TTT2_', 'XDG_'))}
            env.update(HOME=home, XDG_DATA_HOME=os.path.join(home, 'data'), PYTHONPATH=fake)
            r = subprocess.run([sys.executable, os.path.join(HERE, 'launcher.py'), 'status', '--tekken3',
                                os.path.join(home, 'none.cue'), '--3ds', image], env=env, capture_output=True,
                               text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            s = json.loads(r.stdout)
            self.assertEqual((s['tekken3']['found'], s['tekken3']['kind']), (False, 'missing'))
            # (a made-up image: not the game Gon's definition pins)
            self.assertEqual((s['look3ds']['found'], s['look3ds']['kind']), (False, 'other_game'))


class Status(unittest.TestCase):
    """launcher.py's answers for Tekken 3's fighter: both copies, his pack's look, and an update for another look."""

    def test_none_chosen(self):
        self.assertEqual(launcher.tekken3(None)['kind'], 'none')
        self.assertFalse(launcher.tekken3('')['found'])
        found = launcher.look3ds(None)
        self.assertEqual((found['found'], found['path'], found['kind']), (False, None, 'none'))
        self.assertIn('Gon', found['title'])

    def test_refusals_say_what_to_choose(self):
        missing = launcher.tekken3('/nowhere/t3.cue')
        self.assertEqual(missing['kind'], 'missing')
        # (the path made absolute as this system writes it: D:/nowhere/t3.cue on Windows)
        self.assertEqual(missing['error'], 'There is no file %s. Choose the Tekken 3 (Europe) disc image (SCES-01237).'
                         % os.path.abspath('/nowhere/t3.cue'))
        said = launcher.refusal({'kind': 'encrypted', 'path': '/g.3ds', 'why': None, 'error': 'x'}, 'Choose one.')
        self.assertEqual(said, '/g.3ds is encrypted: only a decrypted image can be read, and no key is ever used. '
                               'Choose one.')
        # (a kind without words here: the check's own English)
        self.assertEqual(launcher.refusal({'kind': 'new', 'path': '/g', 'error': 'its own words'}, 'Choose.'),
                         'its own words')
        # every kind the checks give has words here
        for kind in list(disc.MESSAGES) + list(image3ds.MESSAGES):
            said = launcher.refusal({'kind': kind, 'path': '/p', 'why': 'w', 'error': 'english'}, 'Ask.')
            self.assertTrue(said.startswith(('/p', 'There is no file /p')) and said.endswith(' Ask.'), (kind, said))

    def gon(self, d, look, chosen, wanted=None):
        """Gon's status entry with his pack made with `look` (None: no look line), the 3DS image `chosen` as found
        (True), chosen but not found (False) or not chosen (None), the look `wanted` (--look; None: not given)."""
        packs = os.path.join(d, 'packs')
        g = importer.definition('gon')
        os.makedirs(os.path.join(packs, 'gon'), exist_ok=True)
        with open(os.path.join(packs, 'gon', 'character.ini'), 'w') as f:
            f.write(pack.character_ini(g, 0, subtitle_languages=launcher.source.SUBTITLE_LANGUAGES, look=look))
        shared_made(packs)                              # (an add's end: shared/ made for his pack as it is)
        found = {'found': bool(chosen), 'path': None if chosen is None else '/g.3ds', 'error': None if chosen else 'no',
                 'kind': None if chosen else 'none' if chosen is None else 'missing', 'title': 't', 'why': None}
        with mock.patch.object(image3ds, 'check', return_value=found):
            s = launcher.status(None, os.path.join(d, 'movesets'), None, None, None if chosen is None else '/g.3ds',
                                wanted)
        return next(f for f in s['fighters'] if f['name'] == 'gon')

    def test_his_look_and_its_update(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, HOME=d, TTT2_CHARACTERS=os.path.join(d, 'packs')):
            for look, chosen, update in (('tekken3', None, False), ('tekken3', True, True), ('3ds', True, False),
                                         ('3ds', None, True), ('3ds', False, False), ('tekken3', False, False),
                                         (None, True, False)):
                f = self.gon(d, look, chosen)
                self.assertEqual((f['game'], f['look'], f['look_update'], f['update']), ('tekken3', look, update, update),
                                 (look, chosen))
            self.assertNotIn('look', next(f for f in launcher.status(None, os.path.join(d, 'm'))['fighters']
                                          if f['name'] == 'kazumi'))

    def test_the_look_wanted(self):
        """--look (the launcher's look switch): look_update compares his pack's look with the one wanted, not with
        the one the 3DS image chosen would give; the image is still checked (the launcher shows its path)."""
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, HOME=d, TTT2_CHARACTERS=os.path.join(d, 'packs')):
            for look, chosen, wanted, update in (('3ds', True, 'tekken3', True), ('tekken3', True, 'tekken3', False),
                                                 ('tekken3', True, '3ds', True), ('3ds', True, '3ds', False),
                                                 ('3ds', None, 'tekken3', True), ('tekken3', None, '3ds', False),
                                                 ('3ds', False, 'tekken3', True), ('3ds', False, '3ds', False),
                                                 ('tekken3', False, '3ds', False)):
                f = self.gon(d, look, chosen, wanted)
                self.assertEqual((f['look'], f['look_update'], f['update']), (look, update, update),
                                 (look, chosen, wanted))
        self.assertEqual(launcher.wanted('tekken3', {'found': True, 'kind': None}), 'tekken3')
        self.assertEqual(launcher.wanted(None, {'found': True, 'kind': None}), '3ds')
        self.assertEqual(launcher.wanted('3ds', {'found': False, 'kind': 'none'}), 'tekken3')
        self.assertIsNone(launcher.wanted('3ds', {'found': False, 'kind': 'missing'}))

    def test_look_argument(self):
        """The status takes --look (the launchers pass it with --3ds) and still says where the image is."""
        with tempfile.TemporaryDirectory() as home:
            env = {k: v for k, v in os.environ.items() if not k.startswith(('TTT2_', 'XDG_'))}
            env.update(HOME=home, XDG_DATA_HOME=os.path.join(home, 'data'))
            r = subprocess.run([sys.executable, os.path.join(HERE, 'launcher.py'), 'status', '--3ds',
                                os.path.join(home, 'gon.3ds'), '--look', 'tekken3'], env=env, capture_output=True,
                               text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)['look3ds']['path'], os.path.join(home, 'gon.3ds'))
            r = subprocess.run([sys.executable, os.path.join(HERE, 'launcher.py'), 'status', '--look', 'other'],
                               env=env, capture_output=True, text=True, timeout=60)
            self.assertNotEqual(r.returncode, 0)


class Pack(unittest.TestCase):
    def test_look_line(self):
        g = importer.definition('gon')
        self.assertIn('look = 3ds\n', pack.character_ini(g, 0, look='3ds'))
        self.assertNotIn('look', pack.character_ini(g, 0))
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'gon'))
            with open(os.path.join(d, 'gon', 'character.ini'), 'w') as f:
                f.write(pack.character_ini(g, 0, look='tekken3'))
            self.assertEqual(pack.installed(d)[0]['look'], 'tekken3')
            with open(os.path.join(d, 'gon', 'character.ini'), 'w') as f:
                f.write(pack.character_ini(g, 0))
            self.assertIsNone(pack.installed(d)[0]['look'])


if __name__ == '__main__':
    unittest.main()
