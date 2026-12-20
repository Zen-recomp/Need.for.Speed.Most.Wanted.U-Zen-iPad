#!/usr/bin/env python3
"""Tests of release_notes.py (CI's release job's notes): python3 tools/test_release_notes.py"""
from pathlib import Path
import hashlib
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_notes  # noqa: E402

SCRIPT = Path(release_notes.__file__).resolve()

CHANGELOG = """# Changelog

Intro text.

## [1.2.0](https://example.invalid/v1.2.0) - 2026-12-01

**Summary** of 1.2.0.

### The game

- a fix

## [1.1.0](https://example.invalid/v1.1.0) - 2026-11-01

- older

## [1.0.0] - 2026-10-01

- the first

"""


class Section(unittest.TestCase):
    def test_between_headings_without_the_heading(self):
        self.assertEqual(release_notes.section(CHANGELOG, '1.2.0'),
                         '**Summary** of 1.2.0.\n\n### The game\n\n- a fix')

    def test_last_section_to_the_end(self):
        self.assertEqual(release_notes.section(CHANGELOG, '1.0.0'), '- the first')

    def test_missing_version(self):
        with self.assertRaisesRegex(release_notes.NotesError, 'no section for 1.3.0'):
            release_notes.section(CHANGELOG, '1.3.0')

    def test_version_is_whole(self):
        # (1.1 is not 1.1.0, and the dots are dots)
        for version in ('1.1', '1x1x0', '.1.0'):
            with self.assertRaises(release_notes.NotesError, msg=version):
                release_notes.section(CHANGELOG, version)

    def test_two_sections(self):
        with self.assertRaisesRegex(release_notes.NotesError, '2 sections for 1.1.0'):
            release_notes.section(CHANGELOG + '## [1.1.0] - again\n\n- twice\n', '1.1.0')

    def test_empty_section(self):
        with self.assertRaisesRegex(release_notes.NotesError, 'empty'):
            release_notes.section('## [2.0.0]\n\n\n## [1.0.0]\n\n- x\n', '2.0.0')

    def test_real_changelog_0_8_0(self):
        text = (Path(__file__).resolve().parent.parent / 'CHANGELOG.md').read_text(encoding='utf-8')
        got = release_notes.section(text, '0.8.0')
        self.assertTrue(got.startswith('**CUSTOMIZE for added fighters**'), got[:80])
        self.assertIn('\n### The game\n', got)
        self.assertNotIn('## [', got)
        self.assertTrue(got.endswith('instead of the game pausing while their shader is made.'), got[-80:])


class Notes(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        here = Path(self.folder.name)
        self.files = []
        for name, data in (('B.exe', b'windows'), ('A.AppImage', b'linux'), ('C.tar.gz', b'folder')):
            (here / name).write_bytes(data)
            self.files.append(here / name)

    def test_section_then_footer_with_version_and_table(self):
        footer = '\n## Downloads\n\nAll are {version}.\n\n{checksums}\n\nCheck {version}.\n\n'
        got = release_notes.notes(CHANGELOG, footer, '1.1.0', self.files)
        table = '\n'.join(['| File | SHA-256 |', '| --- | --- |'] +
                          ['| `%s` | `%s` |' % (f.name, hashlib.sha256(f.read_bytes()).hexdigest()) for f in self.files])
        self.assertEqual(got, "## What's new\n\n- older\n\n## Downloads\n\nAll are 1.1.0.\n\n" + table +
                         '\n\nCheck 1.1.0.\n')

    def test_whats_new_after_the_summary(self):
        # (as the releases' notes had it up to 0.8.0: "### The game" and so on under "## What's new")
        got = release_notes.notes(CHANGELOG, '## Downloads\n\n{checksums}', '1.2.0', self.files)
        want = "**Summary** of 1.2.0.\n\n## What's new\n\n### The game\n\n- a fix\n\n## Downloads\n"
        self.assertTrue(got.startswith(want), got[:120])

    def test_whats_new_only_once_and_not_over_own_headings(self):
        self.assertEqual(release_notes.under_whats_new('Sum.\n\n### A\n\n- a\n\n### B\n\n- b'),
                         "Sum.\n\n## What's new\n\n### A\n\n- a\n\n### B\n\n- b")
        self.assertEqual(release_notes.under_whats_new("Sum.\n- a"), "Sum.\n\n## What's new\n\n- a")
        for text in ("Sum.\n\n## What's fixed\n\n- a", 'Only a paragraph.', 'Sum.\n\n  - indented only'):
            self.assertEqual(release_notes.under_whats_new(text), text, msg=text)

    def test_footer_without_checksums(self):
        with self.assertRaisesRegex(release_notes.NotesError, r'no \{checksums\}'):
            release_notes.notes(CHANGELOG, 'no table {version}', '1.1.0', self.files)

    def test_missing_or_empty_file(self):
        empty = Path(self.folder.name) / 'empty.exe'
        empty.write_bytes(b'')
        for bad in (Path(self.folder.name) / 'missing.exe', empty):
            with self.assertRaisesRegex(release_notes.NotesError, 'not there or is empty', msg=bad):
                release_notes.notes(CHANGELOG, '{checksums}', '1.1.0', self.files + [bad])

    def test_real_changelog_and_footer(self):
        # (the version the launcher is at: CHANGELOG.md must have its section before it reaches main)
        repo = Path(__file__).resolve().parent.parent
        version = re.search(r'^set\(TTT2_LAUNCHER_VERSION ([0-9.]+)\)$',
                            (repo / 'launcher' / 'builder' / 'CMakeLists.txt').read_text(encoding='utf-8'),
                            re.M).group(1)
        names = ('Golden_Fist_Launcher-x86_64.exe', 'Golden_Fist_Launcher-x86_64.AppImage',
                 'Golden_Fist_Launcher-x86_64.tar.gz')
        files = []
        for name, file in zip(names, self.files):
            files.append(file.rename(file.with_name(name)))
        got = release_notes.notes((repo / 'CHANGELOG.md').read_text(encoding='utf-8'),
                                  (repo / '.github' / 'release' / 'footer.md').read_text(encoding='utf-8'),
                                  version, files)
        self.assertTrue(got.startswith('**'), got[:80])
        headings = [line for line in got.split('\n') if line.startswith('#')]
        self.assertEqual(headings[0], "## What's new")
        self.assertTrue(headings[1].startswith('### '), headings[:2])
        self.assertIn('## Downloads', headings)
        for name, file in zip(names, files):
            self.assertIn('| `%s` | `%s` |' % (name, hashlib.sha256(file.read_bytes()).hexdigest()), got)
        self.assertNotRegex(got, r'\{[a-z]+\}')
        self.assertNotIn('## [', got)

    def test_real_footer_has_its_places(self):
        footer = (Path(__file__).resolve().parent.parent / '.github' / 'release' / 'footer.md').read_text(encoding='utf-8')
        self.assertIn('{checksums}', footer)


class Command(unittest.TestCase):
    """The script as CI's release job runs it."""

    def run_script(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True)

    def test_real_files_0_8_0(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / 'Golden_Fist_Launcher-x86_64.exe'
            exe.write_bytes(b'MZ test')
            done = self.run_script('0.8.0', exe)
            self.assertEqual(done.returncode, 0, done.stderr)
            out = done.stdout.decode('utf-8')
            self.assertTrue(out.startswith('**CUSTOMIZE for added fighters**'), out[:80])
            self.assertIn('| `Golden_Fist_Launcher-x86_64.exe` | `%s` |' % hashlib.sha256(b'MZ test').hexdigest(), out)
            self.assertNotIn('{checksums}', out)
            self.assertNotIn('{version}', out)

    def test_no_section_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / 'x.exe'
            exe.write_bytes(b'x')
            done = self.run_script('99.0.0', exe)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout, b'')
        self.assertIn(b'CHANGELOG.md has no section for 99.0.0', done.stderr)

    def test_version_form(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / 'x.exe'
            exe.write_bytes(b'x')
            done = self.run_script('v0.8.0', exe)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(b'VERSION is like 0.9.0', done.stderr)


if __name__ == '__main__':
    unittest.main()
