#!/usr/bin/env python3
"""Prints a release's notes: its CHANGELOG.md section and the release footer with the files' checksums.

    python3 tools/release_notes.py [--changelog FILE] [--footer FILE] VERSION FILE...

VERSION is the launcher's (TTT2_LAUNCHER_VERSION in launcher/builder/CMakeLists.txt, the release's tag without
its v). The notes are CHANGELOG.md's section of that version, from its "## [VERSION]" heading to the next "## ["
heading, without the heading itself (the release's title and date say it), with a "## What's new" heading after
its summary (as the releases' notes had it: the section's "### The game" and so on under it, the footer's
"## Downloads" next to it), then the footer (.github/release/footer.md) with {version} as VERSION and {checksums} as
a table of each FILE's name and SHA-256, in the order given. CI's release job (.github/workflows/build.yml) makes
the draft release with them.

Stops with an error (exit 1) when CHANGELOG.md has no section of that version, or an empty one, or two; when
the footer has no {checksums}; or when a FILE is missing or empty.
"""
from pathlib import Path
import argparse
import hashlib
import re
import sys

REPO = Path(__file__).resolve().parent.parent
WHATS_NEW = "## What's new"
CHANGELOG = REPO / 'CHANGELOG.md'
FOOTER = REPO / '.github' / 'release' / 'footer.md'


class NotesError(Exception):
    pass


def section(changelog_text, version, name='CHANGELOG.md'):
    """The lines of `version`'s section, without its heading and the blank lines around it."""
    heading = re.compile(r'## \[' + re.escape(version) + r'\]')
    lines = changelog_text.splitlines()
    starts = [i for i, line in enumerate(lines) if heading.match(line)]
    if not starts:
        raise NotesError('%s has no section for %s (a "## [%s](...) - DATE" heading): write it first'
                         % (name, version, version))
    if len(starts) > 1:
        raise NotesError('%s has %d sections for %s (lines %s)'
                         % (name, len(starts), version, ', '.join(str(i + 1) for i in starts)))
    body = []
    for line in lines[starts[0] + 1:]:
        if line.startswith('## ['): break
        body.append(line)
    text = '\n'.join(body).strip('\n')
    if not text.strip():
        raise NotesError('%s\'s section for %s is empty' % (name, version))
    return text


def under_whats_new(text):
    """The section with WHATS_NEW after its summary: before its first "### " heading or, without one, its first
    list item. A section with "## " headings of its own, or with neither, stays as it is."""
    lines = text.split('\n')
    if any(line.startswith('## ') for line in lines):
        return text
    for i, line in enumerate(lines):
        if line.startswith('### ') or line.startswith('- '):
            before = lines[:i] + ([''] if i and lines[i - 1].strip() else [])
            return '\n'.join(before + [WHATS_NEW, ''] + lines[i:])
    return text


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        for block in iter(lambda: file.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def checksums(files):
    """The markdown table of the files' names and SHA-256."""
    rows = ['| File | SHA-256 |', '| --- | --- |']
    for path in files:
        path = Path(path)
        if not path.is_file() or path.stat().st_size == 0:
            raise NotesError('%s is not there or is empty' % path)
        rows.append('| `%s` | `%s` |' % (path.name, sha256(path)))
    return '\n'.join(rows)


def notes(changelog_text, footer_text, version, files, changelog_name='CHANGELOG.md'):
    if '{checksums}' not in footer_text:
        raise NotesError('the footer has no {checksums} (where the files\' table goes)')
    footer = footer_text.replace('{version}', version).replace('{checksums}', checksums(files))
    return under_whats_new(section(changelog_text, version, changelog_name)) + '\n\n' + footer.strip('\n') + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--changelog', type=Path, default=CHANGELOG)
    parser.add_argument('--footer', type=Path, default=FOOTER)
    parser.add_argument('version')
    parser.add_argument('files', nargs='+', type=Path)
    args = parser.parse_args(argv)
    if not re.fullmatch(r'[0-9]+(\.[0-9]+)+', args.version):
        parser.error('VERSION is like 0.9.0, not %s' % args.version)
    try:
        text = notes(args.changelog.read_text(encoding='utf-8'), args.footer.read_text(encoding='utf-8'),
                     args.version, args.files, args.changelog.name)
    except (NotesError, OSError) as e:
        print('release_notes.py: %s' % e, file=sys.stderr)
        return 1
    sys.stdout.buffer.write(text.encode('utf-8'))
    sys.stdout.buffer.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main())
