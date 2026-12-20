"""TEKKEN3.BNS, the archive holding all of Tekken 3's game data, by entry number.

The archive has no header: its table of contents is in the program (SCES_012.37), at TOC: ENTRIES x {u32 first
sector (2048-byte sectors from the archive's start), u32 size in bytes}; the entries lie back to back, each on a
sector boundary, and the last one ends in the archive's last sector. Some entries are empty (size 0).

Many entries are containers: 'u32 count, count x {u32 offset, u32 size}' (offsets from the container's start), in
most followed by 0xFFFFFFFF, then the parts (items(), item()).

The entries this port reads (the program's loader tables; disc.py pins the archive by its hash, so the numbers are
fixed):
    14 + grid           the select-screen portrait of select-grid cell `grid`: one LZ stream (lz.py) -> an 8-bit
                        TIM (portrait())
    71 + 4 * slot + k   a fighter costume slot's files, k = 0 A (the model, '3DMK'), 1 B (the voice bank's header,
                        'pBAV'), 2 C (a 5-part container: textures, effect frames, the voice bank's samples, a
                        sound table, the in-game command list), 3 D (the moveset)
    279                 the common moveset (moves every fighter plays: movement, reactions, guards)
    280 + fid           a copy of the moveset of fighter id `fid`

The program loads entries by a load index (LOAD_INDEX: entry = u16 table[load index]); fighter slot files are load
indices 0x5F + 4 * slot + k.
"""
import struct

from . import lz

TOC = 0x80024400                    # program address of the table of contents
ENTRIES = 303
LOAD_INDEX = 0x8009853C             # u16 entry number per load index (ENTRIES of them)
SECTOR = 2048

PORTRAITS = 14                      # + select-grid cell
SLOT_FILES = 71                     # + 4 * slot (+ 0 A, 1 B, 2 C, 3 D)
SLOTS = 52
COMMON_MOVES = 279
MOVESET_COPIES = 280                # + fid
PARTS = ('model', 'voice_header', 'container', 'moveset')
CONTAINER_END = 0xFFFFFFFF


def toc(exe):
    """The table of contents from the program (exe.Exe): [(first sector, size)] for the ENTRIES entries."""
    return exe.array('II', TOC, ENTRIES)


def load_index(exe):
    """The program's load index -> entry number table: [entry] (ENTRIES values)."""
    return exe.array('H', LOAD_INDEX, ENTRIES)


def slot_entry(slot, part):
    """The entry number of fighter costume slot `slot`'s part (0..3 or a PARTS name)."""
    k = PARTS.index(part) if isinstance(part, str) else part
    if not 0 <= slot < SLOTS or not 0 <= k < 4:
        raise ValueError('no fighter slot %r part %r' % (slot, part))
    return SLOT_FILES + 4 * slot + k


class Archive:
    """TEKKEN3.BNS read through read(offset, n) (bytes of the archive), its size and the program's table of contents.
    entry(n) -> the entry's bytes."""

    def __init__(self, read, size, contents):
        self.read, self.size, self.contents = read, size, list(contents)
        for n, (sector, length) in enumerate(self.contents):
            if sector * SECTOR + length > size:
                raise ValueError('BNS entry %d (sector %d, %d bytes) runs past the archive (%d bytes)'
                                 % (n, sector, length, size))

    def __len__(self):
        return len(self.contents)

    def entry(self, n):
        if not 0 <= n < len(self.contents):
            raise IndexError('no BNS entry %d (there are %d)' % (n, len(self.contents)))
        sector, length = self.contents[n]
        return self.read(sector * SECTOR, length) if length else b''

    def portrait(self, grid):
        """Select-grid cell `grid`'s portrait: the TIM file's bytes (LZ-decoded)."""
        return lz.decode(self.entry(PORTRAITS + grid))[0]


def items(data):
    """A container's parts -> [(offset, size)], or None when `data` is not a container (a count of 0 or one so big
    that the table would not fit, a part outside the data)."""
    if data is None or len(data) < 12:
        return None
    n = struct.unpack_from('<I', data, 0)[0]
    if n == 0 or 4 + 8 * n > len(data):
        return None
    out = [struct.unpack_from('<II', data, 4 + 8 * k) for k in range(n)]
    for o, s in out:
        if s and (o < 4 + 8 * n or o + s > len(data)):
            return None
    return out


def item(data, k):
    """Part k of a container (bytes); None when it is missing or empty."""
    found = items(data)
    if found is None or not 0 <= k < len(found) or not found[k][1]:
        return None
    o, s = found[k]
    return data[o:o + s]
