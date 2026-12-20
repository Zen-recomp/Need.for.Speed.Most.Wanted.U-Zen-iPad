"""The Tekken 3 fighter's effects (tekken3/effects3.py): the look fighter's effects, his unblockables' start-up
flashes, on made-up data.

    python3 -m unittest discover tools/characters/tests -p 'test_tekken3_effects.py'
"""
import os
import struct
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

from ttt2char.convert import itemdb, particles, tagsystem      # noqa: E402
from ttt2char.tekken3 import effects3                           # noqa: E402
from ttt2char.ttt2 import alo, bxml                             # noqa: E402
from ttt2char.ttt2.archive import key_of                        # noqa: E402

END = dict(frame=0, id=0, value=0)


def el(tag, attrs=(), children=()):
    return dict(tag=tag, attrs=list(attrs), children=list(children))


def database(params):
    """A made-up item database whose character effect Instance maps params [(id, bone, name)]."""
    effects = el('Instance', [('label', itemdb.EFFECT_INSTANCE), ('index', '1')],
                 [el('Model', [('section', 'A')], [el('EffectGroup', [('Filename', n)]) for _, _, n in params]),
                  el('EffectParameters', [], [el('Parameter', [('id', str(i)), ('bone', b), ('effect', n)])
                                              for i, b, n in params])])
    other = el('Instance', [('label', 'abc_upb_1p'), ('index', '2')], [el('Model', [('section', 'A')])])
    return bxml.write([el('InstanceInfo', [], [other, effects]), el('OffsetInfo')])


class FakeArchives:
    def __init__(self, files):
        self.files = files

    def read_name(self, name):
        return self.files[name]

    def has(self, key):
        return any(key_of(n) == key for n in self.files)


class LookEffects(unittest.TestCase):
    def setUp(self):
        db = database([(0, itemdb.ANY_BONE, 'eff_koyuu00'), (1, itemdb.ANY_BONE, 'eff_koyuu_poison00'),
                       (3, itemdb.ANY_BONE, 'eff_koyuu_fire00'), (4, itemdb.ANY_BONE, 'eff_koyuu_fire01'),
                       (2, 'ATAMA_jnt_assist', 'eff_koyuu_charge00'), (100, itemdb.ANY_BONE, 'eff_koyuu_beam00')])
        self.archives = FakeArchives({'xyz.xml': db, 'xyz/alo/eff_koyuu00.alo': b'0',
                                      'xyz/alo/eff_koyuu_fire00.alo': b'3', 'xyz/alo/eff_koyuu_fire01.alo': b'4',
                                      'xyz/alo/eff_koyuu_charge00.alo': b'2', 'xyz/alo/eff_koyuu_beam00.alo': b'b'})

    def test_map_of_the_database(self):
        got = effects3.effect_map(self.archives.read_name('xyz.xml'))
        self.assertEqual(sorted(got), [0, 1, 2, 3, 4, 100])
        self.assertEqual(got[2], [('eff_koyuu_charge00', 'ATAMA_jnt_assist')])

    def test_every_own_file_but_the_fighters_flash(self):
        got = effects3.look_effects(self.archives, 'xyz')
        self.assertEqual(got, {3: [('xyz/alo/eff_koyuu_fire00.alo', None)],
                               4: [('xyz/alo/eff_koyuu_fire01.alo', None)],
                               2: [('xyz/alo/eff_koyuu_charge00.alo', 'ATAMA_jnt_assist')],
                               100: [('xyz/alo/eff_koyuu_beam00.alo', None)]})   # (no poison file: left out)


class Flashes(unittest.TestCase):
    POINTS = {'tail': ('KOSHI_jnt', (0, 3)), 'head': ('ATAMA_jnt', (1, 2))}

    def test_body_parts(self):
        self.assertEqual(effects3.body_part('KOSHI_jnt'), 3)
        self.assertEqual(effects3.body_part('ATAMA_jnt'), 5)
        self.assertEqual(effects3.body_part('MUNE1'), 1)
        self.assertIsNone(effects3.body_part('tail_tip'))

    def test_hit_parts_of_limbs_and_points(self):
        self.assertEqual(effects3.hit_parts(bytes([0x49, 0, 0, 0]), self.POINTS), [3])        # tail point, slot 3
        self.assertEqual(effects3.hit_parts(bytes([0x48, 0x47, 0, 0]), self.POINTS), [5])     # snout + reach
        self.assertEqual(effects3.hit_parts(bytes([3, 0, 3, 5]), self.POINTS), [3, 5])
        self.assertEqual(effects3.hit_parts(bytes([30, 0, 0, 0]), self.POINTS), [])           # (no body part)

    def test_rows_through_the_start_up(self):
        rows = effects3.flash_rows(26, [3])
        self.assertEqual([(r['frame'], r['id'], r['value']) for r in rows],
                         [(1, effects3.FLASH_PROP, 1), (11, effects3.FLASH_PROP, 3), (21, effects3.FLASH_PROP, 1)])
        self.assertEqual([(r['frame'], r['value']) for r in effects3.flash_rows(2, [5])], [(1, 1)])   # one at least
        self.assertEqual([r['value'] for r in effects3.flash_rows(46, [1, 5])], [1, 5, 1, 5, 1])

    def test_unblockables_get_them_after_their_rows(self):
        UB = 0x607
        refs = ['r0', 'r1', 'r2']
        c = types.SimpleNamespace(
            T={'moves': [dict(hitlevel=0x707, hitbox=bytes([0x49, 0, 0, 0]), first_active=26, extraprops=0),
                         dict(hitlevel=0x217, hitbox=bytes([9, 0, 0, 0]), first_active=10, extraprops=None),
                         dict(hitlevel=0, hitbox=bytes(4), first_active=0, extraprops=None)],
               'extra_move_properties': [dict(frame=0x8001, id=0x82F9, value=7), END]},
            moves=lambda: {r: i for i, r in enumerate(refs)},
            f=types.SimpleNamespace(move=lambda ref: types.SimpleNamespace(hit_type={'r0': UB, 'r1': 0x217,
                                                                                      'r2': UB}[ref]),
                                    props=lambda ref: []))
        self.assertEqual(effects3.flashes(c, UB, self.POINTS, log=lambda s: None), 1)   # (r2 does not hit)
        T = c.T
        rows = [(p['frame'], p['id'], p['value']) for p in tagsystem.props(T, T['moves'][0]['extraprops'])]
        self.assertEqual(rows, [(0x8001, 0x82F9, 7), (1, 0x801D, 1), (11, 0x801D, 3), (21, 0x801D, 1)])
        self.assertIsNone(T['moves'][1]['extraprops'])
        effects3.flashes(c, UB, self.POINTS, log=lambda s: None)                    # (again: not twice)
        rows = [p for p in tagsystem.props(T, T['moves'][0]['extraprops']) if p['id'] == 0x801D]
        self.assertEqual(len(rows), 3)

    def test_tekken3_flashes_its_own_at_its_frames(self):
        refs = ['r0', 'r1']
        own = {'r0': [(2, effects3.T3_FLASH, 2), (10, effects3.T3_FLASH, 11), (5, 0x0B, 3)],    # head, hips; damage
               'r1': [(12, effects3.T3_FLASH, 6)]}                                           # a mid's glint: hand
        c = types.SimpleNamespace(
            T={'moves': [dict(hitlevel=0x707, hitbox=bytes([5, 0, 5, 16]), first_active=2, extraprops=None),
                         dict(hitlevel=0x217, hitbox=bytes([9, 0, 0, 0]), first_active=15, extraprops=None)],
               'extra_move_properties': [END]},
            moves=lambda: {r: i for i, r in enumerate(refs)},
            f=types.SimpleNamespace(move=lambda ref: types.SimpleNamespace(hit_type={'r0': 0x607, 'r1': 0x217}[ref]),
                                    props=own.get))
        self.assertEqual(effects3.flashes(c, 0x607, self.POINTS, log=lambda s: None), 2)
        T = c.T
        got = [[(p['frame'], p['value']) for p in tagsystem.props(T, T['moves'][i]['extraprops'])] for i in (0, 1)]
        self.assertEqual(got, [[(2, 5), (10, 3)], [(12, 9)]])

    def test_tekken3_sparks_on_moves_that_do_not_hit(self):
        refs = ['r0', 'r1']
        own = {'r0': [(12, effects3.T3_FLASH, 11), (8, 10, 17)],          # a build-up: own spark at the hips; a step
               'r1': [(2, 7, 2)]}                                         # the opponent's kind of spark: head
        c = types.SimpleNamespace(
            T={'moves': [dict(hitlevel=0, hitbox=bytes(4), first_active=0, extraprops=None),
                         dict(hitlevel=0, hitbox=bytes(4), first_active=0, extraprops=None)],
               'extra_move_properties': [END]},
            moves=lambda: {r: i for i, r in enumerate(refs)},
            f=types.SimpleNamespace(move=lambda ref: types.SimpleNamespace(hit_type=0), props=own.get))
        self.assertEqual(effects3.flashes(c, 0x607, self.POINTS, log=lambda s: None), 2)
        T = c.T
        got = [[(p['frame'], p['id'], p['value']) for p in tagsystem.props(T, T['moves'][i]['extraprops'])]
               for i in (0, 1)]
        self.assertEqual(got, [[(12, effects3.FLASH_PROP, 3)], [(2, effects3.FLASH_PROP, 5)]])


def _effect(texture='tfm_test00.nut'):
    """A made-up effect file with one emitter naming `texture`."""
    doc = alo.new()
    alo.add_emitter(doc, alo.new_emitter())
    doc['textures'] = [{'raw': bytes(alo.REF_SIZE), 'name': texture}]
    return alo.write(doc)


class Gas(unittest.TestCase):
    D = types.SimpleNamespace(DONOR='abc', TEKKEN3={'gas_part': 27, 'gas_look': 'xyz', 'gas_at': 'KOSHI_jnt'})

    def setUp(self):
        db = database([(0, itemdb.ANY_BONE, 'eff_koyuu00'), (1, itemdb.ANY_BONE, 'eff_koyuu_poison00'),
                       (1, itemdb.ANY_BONE, 'eff_koyuu_spcharge00'), (100, itemdb.ANY_BONE, 'eff_koyuu_beam00')])
        self.cloud = _effect()
        self.archives = FakeArchives({'xyz.xml': db, 'xyz/alo/eff_koyuu00.alo': _effect('tfm_xyz00.nut'),
                                      'xyz/alo/eff_koyuu_poison00.alo': self.cloud,
                                      'xyz/alo/texture/tfm_test00.nut': b'texture'})

    def run_graft(self):
        refs = ['r0', 'r1', 'r2']
        parts = {'r0': (27, 0, 0, 0), 'r1': (26, 0, 0, 0), 'r2': None}
        return types.SimpleNamespace(
            T={'moves': [dict(first_active=26, extraprops=0), dict(first_active=46, extraprops=None),
                         dict(first_active=0, extraprops=None)],
               'extra_move_properties': [dict(frame=1, id=effects3.FLASH_PROP, value=1), END]},
            moves=lambda: {r: i for i, r in enumerate(refs)},
            f=types.SimpleNamespace(hit_parts=parts.get))

    def test_started_by_itself_in_his_level_frame(self):
        got = effects3.started_level(self.cloud)
        self.assertEqual(struct.unpack_from('>h', got, effects3.AUTOSTART[0])[0], effects3.AUTOSTART[1])
        self.assertEqual(struct.unpack_from('>I', got, particles.LEVEL_MARK[0])[0], particles.LEVEL_MARK[1])
        self.assertEqual(len(got), len(self.cloud))
        same = [k for k in range(len(got)) if not (132 <= k < 134 or 700 <= k < 704)]
        self.assertEqual(bytes(got[k] for k in same), bytes(self.cloud[k] for k in same))   # (nothing else)

    def test_rows_on_the_first_active_frame(self):
        self.assertEqual([(r['frame'], r['id'], r['value']) for r in effects3.gas_rows(26, 3, {1: []})],
                         [(26, effects3.EFFECT_PROP, 0x301)])
        self.assertEqual([(r['frame'], r['value']) for r in effects3.gas_rows(0, 5, {4: [], 1: []})],
                         [(1, 0x501), (1, 0x504)])

    def test_the_moves_hitting_with_its_part_blow_the_looks_cloud(self):
        c = self.run_graft()
        files, named = effects3.gas(c, self.archives, self.D, log=lambda s: None)
        self.assertEqual(named, {1: [('eff_koyuu_poison00', None)]})        # (no spcharge file: left out)
        self.assertEqual(sorted(files), ['alo/eff_koyuu_poison00.alo', 'alo/texture/tfm_test00.nut'])
        self.assertEqual(files['alo/eff_koyuu_poison00.alo'], effects3.started_level(self.cloud))
        T = c.T
        rows = [(p['frame'], p['id'], p['value']) for p in tagsystem.props(T, T['moves'][0]['extraprops'])]
        self.assertEqual(rows, [(1, effects3.FLASH_PROP, 1), (26, effects3.EFFECT_PROP, 3 << 8 | 1)])
        self.assertIsNone(T['moves'][1]['extraprops'])
        self.assertIsNone(T['moves'][2]['extraprops'])

    def test_no_gas_without_a_look(self):
        c = self.run_graft()
        d = types.SimpleNamespace(DONOR='abc', TEKKEN3={'gas_part': 27})
        self.assertEqual(effects3.gas(c, self.archives, d, log=lambda s: None), ({}, {}))
        d = types.SimpleNamespace(DONOR='abc', TEKKEN3={'gas_part': 27, 'gas_look': 'xyz', 'gas_at': 'tail_tip'})
        self.assertEqual(effects3.gas(c, self.archives, d, log=lambda s: None), ({}, {}))
        self.assertEqual(c.T['moves'][0]['extraprops'], 0)


if __name__ == '__main__':
    unittest.main()
