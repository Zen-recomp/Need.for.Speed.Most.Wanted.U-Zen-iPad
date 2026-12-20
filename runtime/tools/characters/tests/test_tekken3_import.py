"""The Tekken 3 fighter's import wiring (tekken3/importer3.py and the importer's Tekken 3 routes), on made-up data
only: the definition (game, codes, command list keys), the copy's checks (source.tekken3_copy, launcher.tekken3), the
importer's and the command line's routes, and importer3's pieces (still hit points, the breath's hit line and beam
rows, the command list's names, the costume renders, the body size in character.ini, the outfits).

    python3 -m unittest discover tools/characters/tests -p 'test_tekken3_import.py'
"""
import contextlib
import io
import os
import re
import struct
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)

import import_character                                         # noqa: E402
import launcher                                                 # noqa: E402
from ttt2char import InputError, importer, pack, source         # noqa: E402
from ttt2char.characters import CHARACTERS, GAMES, definition, game_of     # noqa: E402
from ttt2char.convert import outfits, weapons                   # noqa: E402
from ttt2char.tekken3 import importer3, skeleton3               # noqa: E402
from ttt2char.ttt2 import bone                                  # noqa: E402

GON = definition('gon')


def write(path, text=''):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)


def read(path):
    with open(path) as f:
        return f.read()


class Definition(unittest.TestCase):
    def test_a_tekken3_fighter(self):
        self.assertEqual(game_of(GON), 'tekken3')
        self.assertEqual(GAMES['tekken3'], 'Tekken 3')
        self.assertIn('gon', CHARACTERS)
        self.assertEqual(game_of(definition('kazumi')), 'tekken7')
        self.assertEqual(game_of(definition('reina')), 'tekken8')
        made_up = types.SimpleNamespace(TEKKEN3_CODE='abc', TEKKEN8_CODE='xyz')
        self.assertEqual(game_of(made_up), 'tekken8')               # (a Tekken 8 code wins, as before)

    def test_what_moveset3_and_pack_need(self):
        self.assertEqual(set(GON.MOVESET), {'name', 'fid', 'bounds'})
        # (bounds: his own moves by the converter's names, prefix_mNNN; all of them bounds)
        self.assertTrue(all(re.fullmatch(r'Go_m\d{3}', n) and v is True for n, v in GON.MOVESET['bounds'].items()))
        self.assertEqual(GON.MOVESET['fid'], GON.TEKKEN3['fid'])
        self.assertEqual(GON.BODY, 'tekken3')                                        # Tekken 3's rules (with_body)
        self.assertIsNone(importer3.body_values(GON.BODY))                           # (no `body`: a man's size)
        self.assertFalse(GON.WARDROBE)
        self.assertEqual(GON.PRESETS, ())
        for kind in ('bust', 'body', 'select'):
            path, face = GON.ART[kind]
            self.assertEqual(len(face), 3)

    def test_outfit_codes_are_free(self):
        others = {definition(n).CODE for n in CHARACTERS} | set(outfits.PREFIXES)
        for name in CHARACTERS:
            if game_of(definition(name)) == 'tekken7':
                others |= set(outfits.codes(definition(name)))
        self.assertEqual(len(GON.OUTFITS), len(GON.TEKKEN3['slots']))
        for code in GON.OUTFITS:
            self.assertRegex(code, '^[a-z]{3}$')
            self.assertNotIn(code, others)

    def test_command_list_keys(self):
        for x in GON.COMMANDS:
            if isinstance(x, str):
                continue
            key, entry = x[0], x[1]
            self.assertRegex(key, r'^[mc]\d+$')
            self.assertIsInstance(entry, int)
            self.assertGreaterEqual(entry, 0)

    def test_command_list_moves_distinct(self):
        # one move shows under one name of his list (two names on one move = two entries with the same input), and
        # an entry's options are ones the list knows (a state his list names, a demo distance)
        entries = {}
        for x in GON.COMMANDS:
            if isinstance(x, str):
                continue
            entries.setdefault(x[0], set()).add(x[1])
            options = x[2] if len(x) > 2 else {}
            self.assertLessEqual(set(options), {'state', 'distance'})
            self.assertIn(options.get('state', 'crouch'), ('crouch', 'jump'))
        self.assertEqual({k: v for k, v in entries.items() if len(v) > 1}, {})

    def test_hit_point_slots(self):
        slots = [s for _, found in GON.TEKKEN3['points'].values() for s in found]
        self.assertEqual(sorted(slots), list(range(weapons.POINTS)))


class Copy(unittest.TestCase):
    def test_none_given(self):
        with self.assertRaises(InputError) as caught:
            source.tekken3_copy(None)
        self.assertIn('give --tekken3', str(caught.exception))
        self.assertEqual(source.tekken3_reason(''), 'no Tekken 3 copy chosen')

    def test_not_there_or_not_the_game(self):
        with tempfile.TemporaryDirectory() as d:
            gone = os.path.join(d, 'gone.cue')
            self.assertIn('is not there', source.tekken3_reason(gone))
            with self.assertRaises(InputError) as caught:
                source.tekken3_copy(gone)
            self.assertIn('--tekken3 %s' % gone, str(caught.exception))
            other = os.path.join(d, 'other.iso')
            write(other, 'not a disc image')
            why = source.tekken3_reason(other)
            self.assertTrue(why)
            with self.assertRaises(InputError):
                source.tekken3_copy(other)

    def test_launcher_status_part(self):
        # (the launcher's words, in its language: none chosen yet)
        self.assertEqual(launcher.tekken3(None), {'found': False, 'path': None, 'title': None, 'kind': 'none',
                                                  'error': 'No Tekken 3 disc image chosen'})
        with tempfile.TemporaryDirectory() as d:
            other = os.path.join(d, 'other.bin')
            write(other, 'x' * 5000)
            found = launcher.tekken3(other)
            self.assertEqual(set(found), {'found', 'path', 'error', 'kind', 'title'})
            self.assertEqual(found['kind'], 'not_cd')            # (5000 bytes of 'x': no CD's sectors)
            self.assertFalse(found['found'])
            self.assertTrue(found['error'])
            self.assertIsNone(found['title'])
            self.assertIn('There is no file', launcher.tekken3(os.path.join(d, 'gone.bin'))['error'])
        with mock.patch('ttt2char.tekken3.disc.check',
                        return_value={'found': True, 'path': '/x.cue', 'error': None, 'title': 'T', 'more': 1}), \
                mock.patch.object(os.path, 'exists', return_value=True):
            self.assertEqual(launcher.tekken3('/x.cue'), {'found': True, 'path': '/x.cue', 'error': None,
                                                          'kind': None, 'title': 'T'})

    def test_status_names_the_game_of_the_fighter(self):
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, HOME=home, XDG_DATA_HOME=os.path.join(home, 'data'),
                                XDG_CONFIG_HOME=os.path.join(home, 'config')), \
                mock.patch.object(launcher, 'tekken7', return_value={'found': False, 'path': None, 'error': 'no',
                                                                      'readable': False}), \
                mock.patch.object(launcher, 'tekken8', return_value={'found': False, 'path': None, 'error': 'no',
                                                                      'run_error': None}), \
                mock.patch.object(launcher, 'steam', return_value={}):
            os.environ.pop('TTT2_CHARACTERS', None)
            s = launcher.status()
        self.assertEqual(s['tekken3']['error'], 'No Tekken 3 disc image chosen')
        gon = next(f for f in s['fighters'] if f['name'] == 'gon')
        self.assertEqual((gon['game'], gon['dlc'], gon['moveset_saved'], gon['outfits']), ('tekken3', None, True, 0))


class Routes(unittest.TestCase):
    def test_importer_hands_a_tekken3_fighter_over(self):
        with mock.patch.object(importer3, 'run', return_value='/packs/gon') as run:
            self.assertEqual(importer.run('gon', None, None, '/game', '/packs', tekken3='/t3.cue'), '/packs/gon')
        run.assert_called_once()
        self.assertEqual(run.call_args[0][:3], ('gon', '/t3.cue', '/game'))
        self.assertFalse(run.call_args[1].get('tekken8'))

    def test_sources_open_the_copy_for_shared(self):
        opened = object()
        with mock.patch.object(importer3, 'open_source', return_value=opened) as found, \
                mock.patch.object(source, 'tekken3_copy', side_effect=lambda p: p):
            sources = source.Sources(tekken3='/t3.cue')
            self.assertIs(sources(GON), opened)
            self.assertIs(sources(GON), opened)                     # (opened once)
        found.assert_called_once_with('/t3.cue')
        with self.assertRaises(InputError):
            source.Sources()(GON)                                    # (no copy given)

    def add(self, folder, fighters, tekken3=None, all_=False, look3ds=None, look=None):
        runs = []
        args = types.SimpleNamespace(tekken7=None, tekken8=None, movesets=None, files=None, game='g', out=folder,
                                     no_shared=False, tekken8_movesets=None, all=all_, remove=False, outfits=set(),
                                     tekken3=tekken3, look3ds=look3ds, look=look)

        def run(name, t7, movesets, game, out, make_shared=True, files=None, tekken8=None, outfits=True,
                tekken3=None, **more):
            runs.append((name, tekken3) + ((more['look3ds'],) if 'look3ds' in more else ()))
            return pack.write(folder, definition(name), {'.nud': b'nud'}, 0)
        with mock.patch.object(import_character, 'needs_packages'), \
                mock.patch.object(import_character, 'tekken7_ready', side_effect=lambda f, *a, **k: f), \
                mock.patch('ttt2char.tekken7.autodump.tekken7_library', return_value=(None, None, '/t7')), \
                mock.patch.object(importer, 'tekken7_paks'), \
                mock.patch.object(source, 'tekken3_copy', side_effect=lambda p: p if p else
                                  (_ for _ in ()).throw(InputError('give --tekken3 with a copy'))), \
                mock.patch.object(importer, 'run', side_effect=run), \
                mock.patch.object(importer, 'make_shared') as shared, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            import_character.add(args, list(fighters), import_character.Progress(True))
        return runs, shared, out.getvalue()

    def test_added_from_the_copy_given(self):
        with tempfile.TemporaryDirectory() as d:
            runs, shared, out = self.add(d, ['gon'], tekken3='/t3.cue')
        self.assertEqual(runs, [('gon', '/t3.cue')])
        self.assertEqual(shared.call_args[1].get('tekken3'), '/t3.cue')
        self.assertIn('@added gon', out)

    def test_3ds_look_handed_over_only_when_given(self):
        with tempfile.TemporaryDirectory() as d:
            runs, _, _ = self.add(d, ['gon'], tekken3='/t3.cue', look3ds='/gon.3ds')
        self.assertEqual(runs, [('gon', '/t3.cue', '/gon.3ds')])
        with tempfile.TemporaryDirectory() as d:
            runs, _, _ = self.add(d, ['gon'], tekken3='/t3.cue', look3ds='')
        self.assertEqual(runs, [('gon', '/t3.cue')])                    # (the call as without the option)
        with mock.patch.object(importer3, 'run', return_value='/packs/gon') as run:
            importer.run('gon', None, None, '/game', '/packs', tekken3='/t3.cue', look3ds='/gon.3ds')
        self.assertEqual(run.call_args[1].get('look3ds'), '/gon.3ds')
        self.assertEqual(import_character.look3ds_arg(types.SimpleNamespace(look3ds='~/g.3ds')),
                         os.path.expanduser('~/g.3ds'))
        self.assertIsNone(import_character.look3ds_arg(types.SimpleNamespace()))
        # (--look tekken3, the launcher's switch on his Tekken 3 look: the image given is not handed over)
        self.assertIsNone(import_character.look3ds_arg(types.SimpleNamespace(look3ds='/g.3ds', look='tekken3')))
        self.assertEqual(import_character.look3ds_arg(types.SimpleNamespace(look3ds='/g.3ds', look='3ds')), '/g.3ds')
        with tempfile.TemporaryDirectory() as d:
            runs, _, _ = self.add(d, ['gon'], tekken3='/t3.cue', look3ds='/gon.3ds', look='tekken3')
        self.assertEqual(runs, [('gon', '/t3.cue')])

    def test_alone_without_a_copy_fails(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                self.add(d, ['gon'])

    def test_with_others_without_a_copy_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            runs, _, out = self.add(d, ['kazumi', 'gon'])
        self.assertEqual([name for name, _ in runs], ['kazumi'])
        self.assertIn('@skipped gon no Tekken 3 copy chosen', out)

    def test_all_without_a_copy_leaves_him_out(self):
        with tempfile.TemporaryDirectory() as d:
            runs, _, out = self.add(d, ['kazumi', 'gon'], all_=True)
        self.assertEqual([name for name, _ in runs], ['kazumi'])
        self.assertNotIn('@skipped gon', out)
        self.assertIn('Left out gon', out)

    def test_tekken3_arg(self):
        self.assertIsNone(import_character.tekken3_arg(types.SimpleNamespace(tekken3=None)))
        self.assertIsNone(import_character.tekken3_arg(mock.Mock()))           # (not a path)
        self.assertEqual(import_character.tekken3_arg(types.SimpleNamespace(tekken3='~/t3.cue')),
                         os.path.expanduser('~/t3.cue'))


def skeleton():
    """A made-up five-bone skeleton: hips, belly, head, a tail of two (TTT2 names; scale 0.5)."""
    names = ['cha:HARA_ROT1', 'cha:KOSHI_jnt', 'cha:ATAMA_jnt', 'cha:OPT650_SIPPO', 'cha:OPT651_SIPPO']
    t = np.array([[0, 500, 0], [0, 0, 0], [0, 200, 50], [0, 0, -100], [0, 0, -200]], np.float32)
    return dict(names=names, names_raw=None, parent=[-1, 0, 0, 1, 3], t=t, r=np.zeros((5, 3), np.float32),
                s=np.ones((5, 3), np.float32), opt=[650, 651], scale=0.5)


class Points(unittest.TestCase):
    def test_tail_snout_and_breath(self):
        polys = [types.SimpleNamespace(slot=skeleton3.HEAD, pos=np.array([[10, -700, -90], [-10, -700, -90],
                                                                           [0, -800, -40]], float)),
                 types.SimpleNamespace(slot=skeleton3.PELVIS, pos=np.array([[0, -500, -400]], float))]
        tp = types.SimpleNamespace(tail=[np.array([0, 500, -100.0]), np.array([0, 450, -700.0])])
        d = types.SimpleNamespace(TEKKEN3=dict(points={'tail': ('KOSHI_jnt', (0, 3)), 'head': ('ATAMA_jnt', (1, 2))},
                                               breath_reach=300))
        with mock.patch('ttt2char.tekken3.body3.bind_polys', return_value=polys):
            skel, numbers, at = importer3.points(skeleton(), tp, None, d, log=lambda line: None)
        # (game space -> TTT2's: y and z turned over; the snout: the middle of the frontmost corners)
        np.testing.assert_allclose(at[1], [0, 700, 90])
        np.testing.assert_allclose(at[2], [0, 700, 90 + 300 / 0.5])
        np.testing.assert_allclose(at[0], [0, 450, -700])
        np.testing.assert_allclose(at[3], at[0])
        world = bone.world_matrices(skel)
        names = skel['names']
        for slot, want in at.items():
            i = next(k for k, n in enumerate(names) if n.startswith('cha:OPT85') and n.endswith('_%d' % slot))
            np.testing.assert_allclose(world[i][:3, 3], want, atol=1e-3)
        found = weapons.of_skeleton(skel)
        self.assertEqual([(k, names[up][4:], sorted(s for _, s in p)) for k, up, p, _ in found],
                         [(20, 'KOSHI_jnt', [0, 3]), (21, 'ATAMA_jnt', [1, 2])])
        self.assertEqual(len(numbers), 6)                       # (two still bones, four points: their springs)
        self.assertEqual(weapons.points_of(names), {70: 70, 71: 71, 72: 72, 73: 73})

    def test_fitted_slot(self):
        polys = [types.SimpleNamespace(slot=skeleton3.HEAD, pos=np.array([[0, -700, -90]], float))]
        turn = np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], float)      # the head slot turned a quarter round
        tp = types.SimpleNamespace(tail=[np.array([0, 450, -700.0])],
                                   world={skeleton3.HEAD: (turn, np.array([0, -600, -20.0]))})
        d = types.SimpleNamespace(TEKKEN3=dict(points={'tail': ('KOSHI_jnt', (0, 3)), 'head': ('ATAMA_jnt', (1, 2))},
                                               breath_reach=300))
        lines = []
        with mock.patch('ttt2char.tekken3.body3.bind_polys', return_value=polys):
            _, _, at = importer3.points(skeleton(), tp, None, d, log=lines.append,
                                        fitted={1: (skeleton3.HEAD, np.array([0, 50, -80.0]))})
        # game space: (0, -600, -20) + turn @ (0, 50, -80) = (-80, -550, -20) -> TTT2's: y and z turned over
        np.testing.assert_allclose(at[1], [-80, 550, 20])
        np.testing.assert_allclose(at[2], [-80, 550, 20 + 300 / 0.5])        # the breath's reach ahead of it
        np.testing.assert_allclose(at[0], [0, 450, -700])                     # the others as before
        self.assertTrue(any('slot 1' in line for line in lines))


class FittedPoint(unittest.TestCase):
    """importer3.fitted_point on a made-up fighter: two moves hitting with part 23 (one also from slot 0), one with
    another virtual part; a model of a root slot and a head slot that turns with the frame."""

    def setUp(self):
        from ttt2char.tekken3 import moves3
        self.offset = np.array([300.0, 10.0, 60.0])
        self.moves3 = moves3

        def head(fr):
            c, s = np.cos(0.1 * fr), np.sin(0.1 * fr)
            return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]), np.array([0.0, -600.0 + fr, 40.0 * fr])

        def fk(local, root):
            fr = local['frame']
            return {0: (np.eye(3), np.asarray(root[1])), skeleton3.HEAD: head(fr)}

        self.model = types.SimpleNamespace(scale_percent=100, rest_rotations=lambda: {}, fk=fk)
        clip = types.SimpleNamespace(frames=40, local=lambda f, c: types.SimpleNamespace(
            local={'frame': f}, root=np.zeros(3)))
        self.animations = {'a': clip}
        turned = np.array([-1.0, 1.0, -1.0])

        def at_head(fr, jitter=0.0):     # a baked point at the move's frame fr (clip frame fr - 1), turned half round
            r, t = head(fr - 1)
            return tuple((t + r @ self.offset + jitter) * turned)

        def at_root(fr):
            return (0, 0, 0)
        mv = lambda first, last, ht=moves3.MID: types.SimpleNamespace(hit_type=ht, first_active=first,
                                                                      last_active=last)
        moves = [mv(5, 6), mv(10, 10), mv(3, 3), mv(8, 8, ht=moves3.NO_HIT)]
        parts = {0: (23, 0, 0, 0), 1: (0, 23, 0, 0), 2: (21, 0, 0, 0), 3: (23, 0, 0, 0)}
        points = {0: [[at_head(5), at_root(5)], [at_head(6, 3.0)]], 1: [[at_head(10, -2.0)]],
                  2: [[(900, 900, 900)]], 3: [[(5000, 0, 0)]]}
        self.f = types.SimpleNamespace(own=types.SimpleNamespace(moves=moves),
                                       hit_parts=lambda ref: parts[ref.index],
                                       hit_points=lambda ref: points[ref.index], anim_ref=lambda ref: 'a')

    def test_offset_on_the_slot_that_agrees(self):
        slot, offset, spread, n = importer3.fitted_point(self.f, self.model, self.animations, None, 23)
        self.assertEqual(slot, skeleton3.HEAD)
        self.assertEqual(n, 3)                    # the root slot's point and the other part's / no attack's left out
        np.testing.assert_allclose(offset, self.offset, atol=3.5)
        self.assertLess(spread, 4.0)

    def test_none_without_points(self):
        self.assertIsNone(importer3.fitted_point(self.f, self.model, self.animations, None, 25))


class FakeMoves:
    """A made-up TTT2 moveset as motbin.read gives it: tables and move names."""

    def __init__(self, tables, names):
        self.tables, self.names = tables, names

    def move_name(self, i):
        return self.names[i]


class Breath(unittest.TestCase):
    def setUp(self):
        end = dict(frame=0, id=0, value=0)
        self.other = FakeMoves({
            'moves': [dict(extraprops=None), dict(extraprops=0)],
            'extra_move_properties': [dict(frame=48, id=0x82F9, value=7), dict(frame=48, id=0x8145, value=13),
                                      dict(frame=48, id=0x8146, value=1), dict(frame=104, id=0x8147, value=0), end],
            'pushbacks': [dict(duration=1, displacement=2, loops=1, extradata=0),
                          dict(duration=0, displacement=0, loops=3, extradata=1)],
            'pushback_extras': [{'value': 9}, {'value': 1}, {'value': 2}, {'value': 3}]}, ['Xx_a', 'Xx_fire'])
        self.d = types.SimpleNamespace(DONOR='don', TEKKEN3=dict(breath_look=('xyz', 7, 'Xx_fire'), breath_part=26,
                                                                 breath_frames=20, points={}))
        refs = ['r0', 'r1', 'r2']
        self.c = types.SimpleNamespace(
            T={'moves': [dict(hitbox=bytes([5, 0, 0, 0]), extraprops=0, first_active=10, last_active=10),
                         dict(hitbox=bytes([3, 0, 3, 5]), extraprops=None, first_active=5, last_active=6),
                         dict(hitbox=bytes([70, 0, 0, 0]), extraprops=None, first_active=46, last_active=46)],
               'extra_move_properties': [dict(frame=1, id=0x82F9, value=3), dict(frame=0, id=0, value=0)],
               'pushbacks': [dict(duration=0, displacement=0, loops=0, extradata=0)],
               'pushback_extras': [{'value': 4}]},
            moves=lambda: {r: i for i, r in enumerate(refs)},
            f=types.SimpleNamespace(hit_parts={'r0': (26,), 'r1': (11, 0, 11, 2), 'r2': (26, 0, 0, 0)}.get,
                                    move=lambda ref: types.SimpleNamespace(hit_type=0),      # (no unblockables,
                                    props=lambda ref: []))                                   # no flashes)

    def run_breath(self, frames_of=None):
        from ttt2char.tekken3 import effects3
        from ttt2char.tekken3.importer3 import fx
        fire = {3: [('xyz/alo/eff_koyuu_firepoison00.alo', None)]}      # (the look fighter's other effects)
        with mock.patch.object(fx, 'copy_files', return_value=({'alo/eff_koyuu_beam00.alo': b'a'},
                                                               {100: [('eff_koyuu_beam00', None)]}, [])) as copied, \
                mock.patch.object(effects3, 'look_effects', return_value=fire):
            out = importer3.breath(self.c, None, {7: self.other}, self.d, frames_of=frames_of, log=lambda s: None)
        return out, copied

    def test_hit_line_and_beam_rows(self):
        from ttt2char.convert import tagsystem
        (files, named), copied = self.run_breath(frames_of=lambda i: {0: 25, 2: 200}[i])
        self.assertEqual(copied.call_args[0][3], {3: [('xyz/alo/eff_koyuu_firepoison00.alo', None)],
                                                  100: [('xyz/alo/eff_koyuu_beam00.alo', None)]})
        self.assertEqual(named, {100: [('eff_koyuu_beam00', None)]})
        T = self.c.T
        self.assertEqual(T['moves'][0]['hitbox'], bytes([72, 71, 0, 0]))
        self.assertEqual(T['moves'][2]['hitbox'], bytes([72, 71, 0, 0]))
        self.assertEqual(T['moves'][1]['hitbox'], bytes([3, 0, 3, 5]))            # (not a breath move)
        # the record copied with its extras, the extras kept even
        self.assertEqual(T['pushbacks'][-1], dict(duration=0, displacement=0, loops=3, extradata=1))
        self.assertEqual([e['value'] for e in T['pushback_extras']], [4, 1, 2, 3])
        self.assertEqual(len(T['pushback_extras']) % 2, 0)
        rows0 = [(p['frame'], p['id'], p['value']) for p in tagsystem.props(T, T['moves'][0]['extraprops'])]
        self.assertEqual(rows0, [(1, 0x82F9, 3), (10, 0x8145, 13), (10, 0x8146, 1), (24, 0x8147, 0)])  # (its clip: 25)
        rows2 = [(p['frame'], p['id'], p['value']) for p in tagsystem.props(T, T['moves'][2]['extraprops'])]
        self.assertEqual(rows2, [(46, 0x8145, 13), (46, 0x8146, 1), (66, 0x8147, 0)])
        self.assertIsNone(T['moves'][1]['extraprops'])

    def test_standing_beam_found_by_rule(self):
        # (no move name: the beam move that hits, breathed where the fighter stands)
        self.d.TEKKEN3['breath_look'] = ('xyz', 7)
        self.other.tables['moves'][1]['first_active'] = 48
        (files, named), copied = self.run_breath()
        self.assertEqual(named, {100: [('eff_koyuu_beam00', None)]})
        self.assertEqual(self.c.T['pushbacks'][-1], dict(duration=0, displacement=0, loops=3, extradata=1))

    def test_standing_beam_rule(self):
        end = dict(frame=0, id=0, value=0)
        beam = lambda frame, record: [dict(frame=frame, id=0x8145, value=13), dict(frame=frame, id=0x8146, value=record)]
        other = FakeMoves({
            'moves': [dict(extraprops=0, first_active=44), dict(extraprops=3, first_active=0),
                      dict(extraprops=6, first_active=48), dict(extraprops=None, first_active=5)],
            'extra_move_properties': beam(44, 0) + [end] + beam(82, 1) + [end] + beam(48, 1) + [end],
            'pushbacks': [dict(duration=80, displacement=250, loops=6, extradata=0),
                          dict(duration=0, displacement=0, loops=26, extradata=0)],
            'pushback_extras': []}, ['a', 'b', 'c', 'd'])
        self.assertEqual(importer3.standing_beam(other), 2)       # (0 flies along, 1 never hits, 3 has no beam)
        other.tables['moves'][2]['first_active'] = 0
        self.assertEqual(importer3.standing_beam(other), 0)       # (no standing one: the first that hits)
        other.tables['moves'][0]['first_active'] = 0
        self.assertIsNone(importer3.standing_beam(other))

    def test_no_beam_in_the_move_named(self):
        self.d.TEKKEN3['breath_look'] = ('xyz', 7, 'Xx_a')
        (files, named), copied = self.run_breath()
        self.assertEqual((files, named), ({}, {}))
        copied.assert_not_called()
        self.assertEqual(self.c.T['moves'][0]['hitbox'], bytes([72, 71, 0, 0]))   # (the hit line all the same)


class CommandList(unittest.TestCase):
    def test_names_from_his_list(self):
        from ttt2char.tekken3.moves3 import Ref
        c = types.SimpleNamespace(moves=lambda: {Ref(False, 5): 100, Ref(True, 2): 101},
                                  defn=types.SimpleNamespace(MOVESET={}))        # (no bounds: no icons)
        d = types.SimpleNamespace(COMMANDS=['Title', ('m5', 0), ('c2', 1, {'distance': 3}), ('m6', 1), ('m5', 9)])
        names = types.SimpleNamespace(names=lambda: [(0, 'First', ['1']), (1, 'Second', ['2'])])
        lines = []
        with mock.patch.object(importer3.motbin, 'read', return_value=types.SimpleNamespace(tables={}, aliases=[])), \
                mock.patch.object(importer3.movelist_rows, 'convert', side_effect=lambda t, a, e, **k: e):
            entries = importer3.command_list(c, d, names, b'', log=lines.append)
        self.assertEqual(entries, ['Title', (100, 'First', {}), (101, 'Second', {'distance': 3})])
        self.assertTrue(any('m6' in line for line in lines))                      # (not in the moveset)
        self.assertTrue(any('no entry 9' in line for line in lines))
        self.assertIsNone(importer3.command_list(c, types.SimpleNamespace(), names, b''))


class Render(unittest.TestCase):
    def test_textured_and_transparent(self):
        from ttt2char.tekken3 import model3
        quad = types.SimpleNamespace(pos=np.array([[-100, 0, 0], [100, 0, 0], [-100, -200, 0], [100, -200, 0]], float),
                                     nrm=np.zeros((4, 3)), uv=np.array([[0, 0], [8, 0], [0, 8], [8, 8]], float),
                                     tpage=1, clut=2)
        model = types.SimpleNamespace(fk=lambda local, root: {}, build=lambda world: [quad])
        page = np.zeros((model3.PAGE, model3.PAGE, 4), np.uint8)
        page[:, :4] = (200, 100, 50, 255)                   # (the left half of the quad's texels: a colour)
        vram = types.SimpleNamespace(page=lambda tpage, clut: page)
        img = importer3.render(model, vram, height=108, turn=0.0)
        self.assertEqual(img.dtype, np.uint8)
        self.assertEqual(img.shape[0], 108)
        opaque = img[..., 3] == 255
        self.assertTrue(opaque.any())
        self.assertFalse(opaque.all())                       # (the transparent texels and the margin are not drawn)
        rgb = img[opaque][:, :3].astype(int)
        self.assertTrue((rgb[:, 0] > rgb[:, 1]).all() and (rgb[:, 1] > rgb[:, 2]).all())
        cols = np.nonzero(opaque.any(0))[0]
        self.assertLess(cols.max(), img.shape[1] * 0.6)      # (the texture's transparent half left out)
        empty = types.SimpleNamespace(fk=lambda local, root: {}, build=lambda world: [])
        self.assertEqual(importer3.render(empty, vram).shape, (1, 1, 4))


class CharacterIni(unittest.TestCase):
    def test_body_below_a_mans(self):
        made_up = dict(NAME='X', CODE='abc', DONOR='lar', SEX='male')
        with tempfile.TemporaryDirectory() as d:
            ini = os.path.join(d, 'character.ini')
            write(ini, pack.character_ini(type('D', (), made_up), 3, outfits=('aba', 'abb')))
            importer3.with_body(d, types.SimpleNamespace(BODY=0.5))
            text = read(ini)
            self.assertIn('body = 0.5\noutfits = aba abb\n', text)
            self.assertEqual(pack.read_ini(ini)['body'], '0.5')
            importer3.with_body(d, types.SimpleNamespace(BODY=0.5))                  # (once)
            self.assertEqual(read(ini).count('body ='), 1)
            for size in (None, 1, 1.8, 0.1, '0.5', (1, 1), (1.5, 0.7), (1, 0.1), (1, 0.7, 1)):  # (a giant's: pack.py)
                write(ini, 'code = abc\n')
                importer3.with_body(d, types.SimpleNamespace(BODY=size))
                self.assertNotIn('body', read(ini))
            write(ini, pack.character_ini(type('D', (), made_up), 3, outfits=('aba', 'abb')))
            importer3.with_body(d, types.SimpleNamespace(BODY=(1, 0.7)))               # a man's size, his height
            self.assertIn('body = 1 0.7\noutfits = aba abb\n', read(ini))
            self.assertEqual(pack.read_ini(ini)['body'], '1 0.7')
            self.assertFalse(os.path.exists(ini + '.part'))

    def test_tekken3_rules(self):
        """BODY 'tekken3': `small = 1` and his 14 hurt cylinders against the row most select-grid cells share, read
        from a made-up EXE (the radii table: a pointer per cell to 14 s16)."""
        from ttt2char.tekken3 import exe as exe3
        table, man_at, his_at = 0x80096FB8, 0x80090000, 0x80090040
        image = bytearray(0x10000)
        def put(addr, fmt, *values):
            struct.pack_into('<' + fmt, image, addr - 0x80090000, *values)
        man, his = [100 + 10 * i for i in range(14)], [150 + 20 * i for i in range(14)]
        put(man_at, '14h', *man)
        put(his_at, '14h', *his)
        rows = [man_at] * 22
        rows[5] = his_at
        put(table, '22I', *rows)
        header = bytearray(0x800)
        header[:8] = b'PS-X EXE'
        struct.pack_into('<4I', header, 0x10, 0x80090000, 0, 0x80090000, len(image))
        made_up_exe = exe3.Exe(bytes(header) + bytes(image))
        made_up = dict(NAME='X', CODE='abc', DONOR='lar', SEX='male')
        d3 = types.SimpleNamespace(BODY='tekken3', TEKKEN3={'cell': 5})
        with tempfile.TemporaryDirectory() as d:
            ini = os.path.join(d, 'character.ini')
            write(ini, pack.character_ini(type('D', (), made_up), 3, outfits=('aba', 'abb')))
            importer3.with_body(d, d3, made_up_exe)
            values = pack.read_ini(ini)
            self.assertEqual(values['small'], '1')
            scales = [float(v) for v in values['hurt'].split()]
            self.assertEqual(len(scales), 14)
            for k, a, b in zip(scales, his, man):
                self.assertAlmostEqual(k, a / b, places=2)
            self.assertNotIn('body', values)
            self.assertTrue(read(ini).endswith('outfits = aba abb\n'))             # (before the outfits line)
            importer3.with_body(d, d3, made_up_exe)                                  # (once)
            self.assertEqual(read(ini).count('small ='), 1)
            write(ini, 'code = abc\n')
            importer3.with_body(d, d3)                                               # no EXE: the rule alone
            self.assertEqual(pack.read_ini(ini).get('small'), '1')
            self.assertNotIn('hurt', read(ini))
            write(ini, 'code = abc\n')
            importer3.with_body(d, types.SimpleNamespace(BODY='tekken3', TEKKEN3={'cell': 40}), made_up_exe)
            self.assertNotIn('hurt', read(ini))                                      # (no such cell: no sizes)
            self.assertIn('small = 1', read(ini))


class Outfits(unittest.TestCase):
    def test_one_body_and_picture_per_costume(self):
        from ttt2char.ttt2 import nut
        d = types.SimpleNamespace(OUTFITS=('aba', 'abb'), ART={'costume': 'costume1', 'bust': 0}, CODE='abc')
        asked = []

        def preview(source, archives, rpx, look, slot):
            asked.append(look.ART['costume'])
            return b'picture'
        with mock.patch.object(importer3.outfits, 'relocate',
                               side_effect=lambda m, t, first: (m + b'@%x' % first, t)), \
                mock.patch.object(importer3.art, 'costume_previews', side_effect=preview), \
                mock.patch.object(nut, 'read', side_effect=lambda b: {'textures': [{'gidx': 0x100, 'ext': 1}]}), \
                mock.patch.object(importer3.nut, 'write', side_effect=lambda textures: textures):
            files = importer3.outfit_files(None, None, None, d, 2, [(b'n1', b't1'), (b'n2', b't2')], b'bon', b'mop',
                                           b'xml', log=lambda s: None)
        self.assertEqual(asked, ['costume1', 'costume2'])
        self.assertEqual(files['aba.nud'], b'n1@%x' % (0x10500000 + 2 * outfits.TEXTURE_STRIDE * 0x1000))
        self.assertEqual(files['abb.nud'], b'n2@%x' % (0x10500000 + (2 * outfits.TEXTURE_STRIDE + 1) * 0x1000))
        for code in d.OUTFITS:
            self.assertEqual((files[code + '.bon'], files[code + '.mop'], files[code + '.xml']),
                             (b'bon', b'mop', b'xml'))
        self.assertEqual([t['gidx'] for t in files['art/costumes.nut']],
                         [0x100 + 128 + 2 * outfits.TEXTURE_STRIDE, 0x100 + 128 + 2 * outfits.TEXTURE_STRIDE + 1])
        self.assertFalse(any('ext' in t for t in files['art/costumes.nut']))



class VoiceRecordTest(unittest.TestCase):
    """importer3.voice_record: the definition's TEKKEN3 voice_record (his fid without one); his 3DS look's voice keeps
    the LOOK_3DS voice_record when the definition names one."""

    def test_records(self):
        d = types.SimpleNamespace(TEKKEN3={'fid': 7})
        self.assertEqual((importer3.voice_record(d), importer3.voice_record(d, True)), (7, 7))
        d = types.SimpleNamespace(TEKKEN3={'fid': 7, 'voice_record': 4})
        self.assertEqual((importer3.voice_record(d), importer3.voice_record(d, True)), (4, 4))
        d.LOOK_3DS = {'voice_record': 7}
        self.assertEqual((importer3.voice_record(d), importer3.voice_record(d, True)), (4, 7))
        d.LOOK_3DS = {}
        self.assertEqual(importer3.voice_record(d, True), 4)


if __name__ == '__main__':
    unittest.main()
