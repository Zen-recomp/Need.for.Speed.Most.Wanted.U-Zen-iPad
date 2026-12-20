"""Nintendo 3DS formats, read-only: the player's own decrypted 3DS game image as a source of a fighter's look
(model, textures, sounds). Nothing of any game is stored in this package; everything is read from the player's image
at import time, in place, and nothing is ever written to it. Generic formats only: which files of which game are used
is the definition's business (characters/*.py) and the swap step's (e.g. tekken3/look3ds.py).

    container.py  NCSD card image -> NCCH game partition -> RomFS (IVFC level 3) files; encrypted images refused
    irarc.py      a game archive of packed files (.irarc) with its index (.irlst)
    cgfx.py       NintendoWare CTR graphics (CGFX): models (meshes, shapes, vertex buffers, skinning, materials),
                  skeletons, textures
    texture.py    PICA200 texture formats (ETC1, ETC1A4, RGBA8 ... A4) in the 3DS's 8x8 Morton tiling
    sound.py      the CTR sound archive (CSAR) and its wave archives and waves, decoded
    sound_level.py  loudness matching of decoded sounds

Written for this project from the files' structure (no third-party code). container.py and irarc.py use the
standard library only; cgfx.py and texture.py use numpy for vertex and pixel arrays.
"""
