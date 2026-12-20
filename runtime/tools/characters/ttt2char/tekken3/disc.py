"""The player's Tekken 3 for the PlayStation, read in place from a disc image: a .cue sheet (its first track, the
data track), a raw .bin (2352-byte sectors: one track, or all tracks in one file with the data track first) or an
.iso (2048-byte sectors).

Layers, outside in (each read where it lies; nothing is extracted or written):
    image       raw sectors of 2352 bytes {12-byte sync 00 FF x 10 00, 4-byte header (mode at +15), Mode 1: 2048
                bytes of user data at +16; Mode 2 (CD-ROM XA): an 8-byte subheader at +16, Form 1 user data (2048
                bytes) at +24}, or plain 2048-byte sectors (.iso). The layout is told by the sync pattern at the
                track's start.
    .cue        FILE "name" BINARY, TRACK nn MODE2/2352 | MODE1/2352 | MODE1/2048 | AUDIO, INDEX 01 mm:ss:ff: the
                first track's file (beside the sheet), from its INDEX 01 (75 sectors a second)
    ISO 9660    the primary volume descriptor at sector 16 ({u8 1, 'CD001'}, the volume id at +40, the root folder's
                record at +156); folder records {u8 length, u8, u32 sector (+2), u32 size (+10), u8 flags (+25:
                bit 1 a folder), u8 name length (+32), name ('NAME.EXT;1')}
    the game    SYSTEM.CNF's BOOT line names the program (BOOT); the program
                (/TEKKEN3/SCES_012.37, a PS-X EXE: exe.py) holds the table of contents of the data archive
                (/TEKKEN3/TEKKEN3.BNS: bns.py). The music and movies (TEKKEN3.XAS) and the audio tracks are never read.

Exactly one pressing is read: Tekken 3 for Europe (SCES-01237). Its volume must be TEKKEN3, SYSTEM.CNF must boot
SCES_012.37, and the user data of the program and of the archive must have the sizes and SHA-1s in PINNED (the same
bytes in a .bin, a .cue/.bin and an .iso; the whole image is never hashed, since track layouts, gaps and the
.iso's cut Form 2 sectors differ between copies of the same disc). Anything else (another region's release, a demo,
a modified or cut copy, a compressed image: CHD, PBP, ECM, an archive) is refused with what to choose instead
(check(), open_copy(): NotTekken3).

Uses the standard library only (launcher.py asks about a copy without numpy). Written for this project from the
public ISO 9660 / CD-ROM XA layouts and the files themselves (no third-party code).
"""
import hashlib
import os
import re
import struct

from .. import InputError
from . import bns as bns_
from .exe import Exe

SECTOR = 2048
RAW = 2352
SYNC = b'\x00' + b'\xff' * 10 + b'\x00'
PVD = 16                                # sector of the primary volume descriptor
CHUNK = 1024                            # sectors read at a time
VOLUME = 'TEKKEN3'
BOOT = 'SCES_012.37'
EXE_PATH = '/TEKKEN3/SCES_012.37'
BNS_PATH = '/TEKKEN3/TEKKEN3.BNS'
PINNED = {                              # path: (size, SHA-1 of the file's user data)
    EXE_PATH: (1208320, 'a3beaf2ee654ab0c8472c68fdc6ecdd99e31063f'),
    BNS_PATH: (38125568, 'f7a69426729e1b8854ab14189a22847d47cd294d'),
}
TITLE = 'Tekken 3 (Europe, SCES-01237)'
CUE_LIMIT = 1 << 16                     # bytes of a .cue sheet read
COMPRESSED = ((b'MComprHD', 'a CHD image'), (b'\x00PBP', 'a PBP package'), (b'ECM\x00', 'an ECM image'),
              (b'PK\x03\x04', 'a ZIP archive'), (b'7z\xbc\xaf\x27\x1c', 'a 7-Zip archive'), (b'Rar!', 'a RAR archive'),
              (b'\x1f\x8b', 'a gzip archive'), (b'\xfd7zXZ\x00', 'an xz archive'))

# what the player is told (check()'s 'error', NotTekken3's message), by its kind ({path}, {why}: the detail); the
# launchers tell it in the player's language by the kind (launcher.py tekken3)
ASK = 'choose the Tekken 3 (Europe) disc image (SCES-01237)'
MESSAGES = {
    'missing': 'there is no file {path}',
    'folder': '{path} is a folder, not its .cue, .bin or .iso file',
    'packed': '{path} is {why}, which is not read (a .cue/.bin or .iso file is)',
    'not_cd': '{path} is not a CD image (.cue, .bin or .iso)',
    'cue': '{path} cannot be used ({why})',
    'other_game': '{path} is not Tekken 3 ({why})',
    'other_release': '{path} is another release of Tekken 3 (it starts {why})',
    'modified': '{path} is not the original Tekken 3 (Europe) disc ({why})',
    'partial': '{path} is incomplete ({why})',
    'unreadable': '{path} cannot be read ({why})',
}


class NotTekken3(InputError):
    """The path is not the Tekken 3 (Europe) disc image; the message says what to choose. kind: MESSAGES' key, path,
    why: the detail (English, or None)."""

    def __init__(self, kind, path, why=None):
        self.kind, self.path, self.why = kind, path, why
        super().__init__(MESSAGES[kind].format(path=path, why=why) + ': ' + ASK)


class _Refused(NotTekken3):
    """(inside this module) why a path is refused: the player's message."""


# ------------------------------------------------------------------------------------------------------- the image
class Image:
    """A data track's sectors: path (the file holding them), start (the byte where sector 0 lies), raw (2352-byte
    sectors) or not (.iso), user (the user data's offset in a raw sector: 16 Mode 1, 24 Mode 2), sectors (how many
    the file holds from start). read(lba, n) -> the user data of n sectors."""

    def __init__(self, path, start=0, raw=None):
        self.path, self.start = path, start
        self.size = os.path.getsize(path)
        self._fh = open(path, 'rb')
        head = self._at(start, 16)
        if raw is None:
            raw = head[:12] == SYNC
        self.raw = raw
        if raw:
            if head[:12] != SYNC:
                self.close()
                raise _Refused('not_cd', path)
            self.user = 16 if head[15] == 1 else 24
            self.step = RAW
        else:
            self.user, self.step = 0, SECTOR
        self.sectors = max(0, self.size - start) // self.step

    def close(self):
        if self._fh is not None:
            self._fh.close()
            self._fh = None

    def _at(self, off, n):
        self._fh.seek(off)
        return self._fh.read(n)

    def chunks(self, lba, count):
        """The user data of sectors lba .. lba + count - 1, CHUNK sectors at a time (bytes / memoryviews)."""
        end = lba + count
        while lba < end:
            k = min(CHUNK, end - lba)
            data = self._at(self.start + lba * self.step, k * self.step)
            if len(data) < k * self.step:
                raise _Refused('partial', self.path, 'it ends at sector %d' % (lba + len(data) // self.step))
            if not self.raw:
                yield data
            else:
                view = memoryview(data)
                for j in range(k):
                    o = j * RAW + self.user
                    yield view[o:o + SECTOR]
            lba += k

    def read(self, lba, n):
        """n bytes of user data from the start of sector lba."""
        count = (n + SECTOR - 1) // SECTOR
        return b''.join(bytes(c) for c in self.chunks(lba, count))[:n]


def _cue_track(path):
    """A .cue sheet -> (the first track's file, its start byte, raw or not)."""
    with open(path, 'rb') as f:
        text = f.read(CUE_LIMIT).decode('latin1')
    current, track = None, None
    for line in text.splitlines():
        words = line.strip()
        m = re.match(r'FILE\s+(?:"([^"]*)"|(\S+))', words, re.I)
        if m:
            current = m.group(1) if m.group(1) is not None else m.group(2)
            continue
        m = re.match(r'TRACK\s+(\d+)\s+(\S+)', words, re.I)
        if m:
            if track is not None:
                break                       # only the first track is wanted
            if current is None:
                raise _Refused('cue', path, 'a TRACK before any FILE')
            track = [current, m.group(2).upper(), 0]
            continue
        m = re.match(r'INDEX\s+0*1\s+(\d+):(\d+):(\d+)', words, re.I)
        if m and track is not None:
            mm, ss, ff = (int(x) for x in m.groups())
            track[2] = (mm * 60 + ss) * 75 + ff
    if track is None:
        raise _Refused('cue', path, 'it names no track')
    name, mode, first = track
    if mode == 'AUDIO':
        raise _Refused('cue', path, 'its first track is audio, not data')
    if mode not in ('MODE2/2352', 'MODE1/2352', 'MODE1/2048', 'MODE2/2048'):
        raise _Refused('cue', path, 'its first track is %s, a layout that is not read' % mode)
    folder = os.path.dirname(os.path.abspath(path))
    full = os.path.join(folder, name.replace('\\', os.sep))
    if not os.path.isfile(full):
        base = os.path.basename(name.replace('\\', '/')).lower()
        found = [n for n in os.listdir(folder) if n.lower() == base]
        if not found:
            raise _Refused('cue', path, 'its track file %s is missing' % name)
        full = os.path.join(folder, found[0])
    raw = mode.endswith('/2352')
    return full, first * (RAW if raw else SECTOR), raw


def _is_cue(path, head):
    if path.lower().endswith('.cue'):
        return True
    text = head.lstrip(b'\xef\xbb\xbf').lstrip()
    return bool(re.match(rb'(REM|FILE|CATALOG|TITLE|PERFORMER|CDTEXTFILE)\b', text, re.I))


def open_image(path):
    """The data track of the image at `path` (Image), or _Refused with the player's message."""
    if not path or not os.path.exists(path):
        raise _Refused('missing', path or '(none given)')
    if os.path.isdir(path):
        raise _Refused('folder', path)
    with open(path, 'rb') as f:
        head = f.read(64)
    for magic, what in COMPRESSED:
        if head.startswith(magic):
            raise _Refused('packed', path, what)
    if _is_cue(path, head):
        track, start, raw = _cue_track(path)
        image = Image(track, start, raw)
    else:
        image = Image(path)
    if image.sectors <= PVD:
        image.close()
        raise _Refused('not_cd', path)
    return image


# --------------------------------------------------------------------------------------------------------- ISO 9660
class Volume:
    """The ISO 9660 file system of an Image: name (the volume id), find(path) -> (first sector, size) or None,
    read(path) -> the file's user data."""

    def __init__(self, image, path):
        self.image, self.path = image, path
        pvd = image.read(PVD, SECTOR)
        if pvd[1:6] != b'CD001' or pvd[0] != 1:
            raise _Refused('not_cd', path)
        self.name = pvd[40:72].decode('latin1').strip(' \0')
        self.root = struct.unpack_from('<I', pvd, 158)[0], struct.unpack_from('<I', pvd, 166)[0]
        self._folders = {}

    def _folder(self, lba, size):
        """A folder's entries -> {upper-case name without ';1': (sector, size, is a folder)}."""
        key = (lba, size)
        if key not in self._folders:
            if size > 1 << 20 or lba + (size + SECTOR - 1) // SECTOR > self.image.sectors:
                raise _Refused('partial', self.path, 'a folder lies past its end')
            data = self.image.read(lba, size)
            out, o = {}, 0
            while o < len(data):
                n = data[o]
                if n == 0:                              # the rest of this sector is padding
                    o = (o // SECTOR + 1) * SECTOR
                    continue
                if n < 34 or o + n > len(data):
                    break
                nl = data[o + 32]
                name = data[o + 33:o + 33 + nl]
                if name not in (b'\x00', b'\x01'):
                    text = name.decode('latin1').split(';')[0].upper()
                    out[text] = (struct.unpack_from('<I', data, o + 2)[0], struct.unpack_from('<I', data, o + 10)[0],
                                 bool(data[o + 25] & 2))
                o += n
            self._folders[key] = out
        return self._folders[key]

    def find(self, path):
        lba, size, folder = self.root[0], self.root[1], True
        for part in [p for p in path.replace('\\', '/').split('/') if p]:
            if not folder:
                return None
            got = self._folder(lba, size).get(part.split(';')[0].upper())
            if got is None:
                return None
            lba, size, folder = got
        return None if folder else (lba, size)

    def chunks(self, path):
        """The user data of the file at `path` in pieces (raises _Refused when it runs past the image)."""
        lba, size = self.find(path)
        count = (size + SECTOR - 1) // SECTOR
        if lba + count > self.image.sectors:
            raise _Refused('partial', self.path, '%s runs past its end' % path)
        left = size
        for c in self.image.chunks(lba, count):
            if left <= 0:
                break
            yield c[:left] if len(c) > left else c
            left -= len(c)

    def read(self, path):
        return b''.join(bytes(c) for c in self.chunks(path))

    def sha1(self, path):
        h = hashlib.sha1()
        for c in self.chunks(path):
            h.update(c)
        return h.hexdigest()


def _boot(cnf):
    """SYSTEM.CNF's text -> the program's file name it boots ('SCES_012.37'), or None."""
    m = re.search(r'BOOT\s*=\s*cdrom:?\\*([^\r\n;]*)', cnf, re.I)
    if not m:
        return None
    return m.group(1).replace('\\', '/').strip().split('/')[-1].upper()


def _identify(volume, path, pinned=None):
    """None when the volume is the pinned Tekken 3 (Europe) disc, else _Refused with the player's message."""
    pinned = PINNED if pinned is None else pinned
    if volume.name.upper() != VOLUME:
        raise _Refused('other_game', path, 'its volume is %r' % volume.name if volume.name
                       else 'its volume has no name')
    cnf = volume.find('/SYSTEM.CNF')
    if cnf is None or cnf[1] > 1 << 16:
        raise _Refused('other_game', path, 'it has no SYSTEM.CNF')
    boot = _boot(volume.read('/SYSTEM.CNF').decode('latin1'))
    if boot != BOOT:
        raise _Refused('other_release', path, boot or 'no program')
    for name in (EXE_PATH, BNS_PATH):
        size, digest = pinned[name]
        found = volume.find(name)
        if found is None:
            raise _Refused('other_game', path, 'it has no %s' % name)
        if found[1] != size:
            raise _Refused('modified', path, '%s holds %d bytes, not %d' % (name, found[1], size))
        if volume.sha1(name) != digest:
            raise _Refused('modified', path, '%s differs' % name)


# ---------------------------------------------------------------------------------------------------------- the copy
class Tekken3:
    """The player's Tekken 3 (Europe) disc image, identity checked: path, image (Image), volume (Volume), exe (Exe: the
    program), archive (bns.Archive: TEKKEN3.BNS). bns(n) -> entry n's bytes; file(path) -> a file of the image by its
    path ('/TEKKEN3/SCES_012.37'); title() for the log. close() when done (also a context manager)."""

    def __init__(self, path, pinned=None):
        self.path = path
        try:
            self.image = open_image(path)
        except _Refused as e:
            raise NotTekken3(e.kind, e.path, e.why) from None
        except (OSError, ValueError, struct.error) as e:
            raise NotTekken3('unreadable', path, str(getattr(e, 'strerror', None) or e)) from None
        try:
            self.volume = Volume(self.image, path)
            _identify(self.volume, path, pinned)
            self.exe = Exe(self.volume.read(EXE_PATH))
            lba, size = self.volume.find(BNS_PATH)
            self._bns = lba
            self.archive = bns_.Archive(self._bns_read, size, bns_.toc(self.exe))
        except _Refused as e:
            self.close()
            raise NotTekken3(e.kind, e.path, e.why) from None
        except (OSError, ValueError, struct.error) as e:
            self.close()
            raise NotTekken3('unreadable', path, str(getattr(e, 'strerror', None) or e)) from None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if getattr(self, 'image', None) is not None:
            self.image.close()

    def _bns_read(self, off, n):
        first = off // SECTOR
        data = self.image.read(self._bns + first, off - first * SECTOR + n)
        return data[off - first * SECTOR:]

    def bns(self, n):
        """TEKKEN3.BNS entry n (bytes)."""
        return self.archive.entry(n)

    def file(self, path):
        """The user data of the file at `path` in the image (KeyError when there is none)."""
        if self.volume.find(path) is None:
            raise KeyError(path)
        try:
            return self.volume.read(path)
        except _Refused as e:
            raise NotTekken3(e.kind, e.path, e.why) from None

    def title(self):
        """'Tekken 3 (Europe, SCES-01237), .bin (raw sectors)' for the log."""
        kind = 'raw sectors' if self.image.raw else '2048-byte sectors'
        return '%s, %s (%s)' % (TITLE, os.path.basename(self.image.path), kind)


def check(path):
    """What a launcher says about `path` as the player's Tekken 3: {'found': bool, 'path', 'error': the player's
    message or None, 'kind': its MESSAGES key or None, 'why': its detail or None, 'title': the copy's description for
    the log, or None}."""
    try:
        with Tekken3(path) as copy:
            return {'found': True, 'path': path, 'error': None, 'kind': None, 'why': None, 'title': copy.title()}
    except NotTekken3 as e:
        return {'found': False, 'path': path, 'error': str(e), 'kind': e.kind, 'why': e.why, 'title': None}


def open_copy(path):
    """The player's Tekken 3 (Europe) at `path` (Tekken3), or NotTekken3 saying what to choose instead."""
    return Tekken3(path)
