"""A fighter's own step said as it goes (importer.Phases): the @progress lines import_character.py --progress prints
after "@step fighter", with the part each is in, which the launcher shows (launcher/core/protocol.cpp phase_text).

    python3 -m unittest discover tools/characters/tests -p 'test_fighter_phases.py'
"""
import contextlib
import io
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

import import_character                                         # noqa: E402
from ttt2char import importer, pack, source                     # noqa: E402
from ttt2char.characters import CHARACTERS, definition, game_of # noqa: E402
from ttt2char.tekken3 import importer3                          # noqa: E402

# The parts the launcher has words for (protocol.cpp phase_text): any other is said with no words.
KNOWN = {'reading', 'model', 'pictures', 'voice', 'moves', 'outfits', 'writing'}
PROTOCOL = os.path.join(HERE, '..', '..', '..', 'launcher', 'core', 'protocol.cpp')


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class PhasesTest(unittest.TestCase):
    def phases(self, parts):
        said, clock = [], Clock()
        return importer.Phases(lambda *line: said.append(line), parts, clock=clock), said, clock

    def test_parts_in_their_order_never_go_back(self):
        p, said, clock = self.phases([('reading', 'reading', 1), ('model', 'model', 30), ('outfits', 'outfits', 12 * 4),
                                      ('writing', 'writing', 3)])
        self.assertEqual(p.total, 10 + 300 + 480 + 30)
        p('reading')
        p('model')
        for i in range(4):
            clock.now += 1
            p('outfits', i, 4)
        p('writing')
        self.assertEqual(said, [(0, 820, 'reading'), (10, 820, 'model'), (310, 820, 'outfits', 1, 4),
                                (430, 820, 'outfits', 2, 4), (550, 820, 'outfits', 3, 4),
                                (670, 820, 'outfits', 4, 4), (790, 820, 'writing')])
        done = [line[0] for line in said]
        self.assertEqual(done, sorted(done))

    def test_a_long_part_says_a_few_lines_a_second(self):
        """A part counted inside without its count shown (his clips): at most one line per 0.2 s, its first always,
        the next part at once."""
        p, said, clock = self.phases([('clips', 'moves', 22), ('effects', 'moves', 1)])
        for i in range(100):
            clock.now += 0.01
            p('clips', i, 100, counted=False)
        p('effects')
        self.assertEqual(said[0], (0, 230, 'moves'))
        self.assertLessEqual(len(said), 1 + 1 + 5 + 1)
        self.assertEqual(said[-1], (220, 230, 'moves'))
        self.assertTrue(all(len(line) == 3 for line in said))

    def test_nothing_said_without_progress_or_for_an_unplanned_part(self):
        importer.Phases(None, [('model', 'model', 1)])('model')        # (no progress: nothing to call)
        p, said, _ = self.phases([('model', 'model', 1)])
        p('tiger')
        self.assertEqual(said, [])

    def test_every_fighters_parts_are_known_to_the_launcher(self):
        for name in CHARACTERS:
            d = definition(name)
            for outfits in (True, False):
                p = (importer3.phases_of('/gon.3ds', None) if game_of(d) == 'tekken3'
                     else importer.phases_of(d, outfits, None))
                self.assertTrue({part for _, part, _ in p.parts} <= KNOWN, name)
                self.assertEqual(len({key for key, _, _ in p.parts}), len(p.parts), name)
        if os.path.isfile(PROTOCOL):            # (the launcher's sources: the full repository, not tools/ alone)
            with open(PROTOCOL, encoding='utf-8') as f:
                said = set(re.findall(r'if \(id == "([a-z]+)"\) return tr\("phase\.', f.read()))
            self.assertEqual(said, KNOWN)

    def test_outfits_weigh_with_their_number(self):
        with_presets = [n for n in CHARACTERS if game_of(definition(n)) == 'tekken7'
                        and getattr(definition(n), 'PRESETS', ())]
        d = definition(with_presets[0])
        made = importer.phases_of(d, True, None)
        bare = importer.phases_of(d, False, None)
        self.assertEqual(dict((k, w) for k, _, w in made.parts)['outfits'], 120 * len(d.PRESETS))
        self.assertNotIn('outfits', [k for k, _, _ in bare.parts])


class LinesTest(unittest.TestCase):
    def test_a_fighters_step_says_its_parts(self):
        """import_character.py --progress: the importer's parts as "@progress <done> <total> <part> [i n]" lines
        between the fighter's "@step fighter" and its "@added"."""
        with tempfile.TemporaryDirectory() as folder:
            args = types.SimpleNamespace(tekken7=None, tekken8=None, movesets=None, files=None, game='g', out=folder,
                                         no_shared=False, tekken8_movesets=None, all=False, remove=False,
                                         outfits=set(), tekken3='/t3.cue', look3ds=None, look=None)

            def run(name, t7, movesets, game, out, progress=None, **more):
                p = importer3.phases_of(None, progress)
                p('reading')
                p('model')
                p('writing')
                return pack.write(folder, definition(name), {'.nud': b'nud'}, 0)
            with mock.patch.object(import_character, 'needs_packages'), \
                    mock.patch.object(source, 'tekken3_copy', side_effect=lambda p: p), \
                    mock.patch.object(importer, 'run', side_effect=run), \
                    mock.patch.object(importer, 'make_shared'), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                import_character.add(args, ['gon'], import_character.Progress(True))
        lines = [line for line in out.getvalue().splitlines() if line.startswith('@')]
        step = lines.index('@step fighter gon 1 1')
        added = lines.index('@added gon')
        total = importer3.phases_of(None, None).total
        self.assertEqual(lines[step + 1:added], ['@progress 0 %d reading' % total, '@progress 10 %d model' % total,
                                                 '@progress %d %d writing' % (total - 10, total)])


if __name__ == '__main__':
    unittest.main()
