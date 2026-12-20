"""Tekken 3 (PlayStation, Europe: SCES-01237), read-only: the player's own disc image (.cue / .bin / .iso) as a
source of fighters, next to tekken7/ and tekken8/. Nothing of the game is stored in this package; everything is read
from the player's image at import time, in place, and nothing is ever written to it. Only this one pressing is read:
its program and its data archive are pinned by their SHA-1 (disc.py), and any other image is refused with a message.

Tekken 3 is the oldest source so far: a PlayStation game whose data (models, animations, movesets, voices) is in
formats of its own. All its game data sits in one archive (TEKKEN3.BNS) whose table of contents is in the program
(SCES_012.37, a plain PS-X executable). The player's program is read like TTT2's own (ttt2/rpx.py): its tables are
read at import time, never stored.

The copy and its files:
    disc.py       the disc image (.cue, raw 2352-byte .bin, 2048-byte .iso) -> ISO 9660 -> the program and the
                  archive, checked against the pinned hashes (check(): what a launcher says about a path;
                  open_copy(): the copy, or NotTekken3 saying what to choose)
    exe.py        the program (PS-X EXE) by RAM address, and the readers of its move tables (cancel groups, input
                  sequences, reaction records, voice table, hit shapes)
    bns.py        TEKKEN3.BNS entries by number (the program's table of contents) and the containers inside them
    lz.py         the LZ scheme of the 2D items (the select-screen portraits)
    image3ds.py   the 3DS game's image for a fighter's other look (look3ds.py): where its model lies, and check():
                  what a launcher says about a path, quickly and without numpy

Written for this project from the files themselves (no third-party code). Uses the standard library only.
"""
