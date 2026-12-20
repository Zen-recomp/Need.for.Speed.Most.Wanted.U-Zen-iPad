"""What to take for each fighter: a module per fighter (asset paths, names and rules, no data), named in CHARACTERS.
They import nothing, so that the launcher's questions (launcher.py) need no numpy.

A fighter comes from Tekken 7 (TEKKEN7_ID, TEKKEN7_CODE, TEKKEN7), from Tekken 8 (TEKKEN8_ID, TEKKEN8_CODE,
TEKKEN8) or from Tekken 3 on the PlayStation (TEKKEN3_CODE, MOVESET['fid']: read from the player's own disc image,
tekken3/): game_of() tells which game's files the importer reads it from (source.py)."""
import importlib

from .. import InputError

CHARACTERS = ('kazumi', 'chloe', 'eliza', 'claudio', 'akuma', 'gigas', 'josie', 'katarina', 'master_raven', 'shaheen',
              'fahkumram', 'leroy', 'lidia', 'kunimitsu2', 'negan', 'geese', 'noctis', 'reina', 'azucena', 'miary_zo', 'victor', 'clive',
              'azazel', 'gon')
GAMES = {'tekken7': 'Tekken 7', 'tekken8': 'Tekken 8', 'tekken3': 'Tekken 3'}  # (the players' names of the games)


def definition(name):
    if name not in CHARACTERS:
        raise InputError('no fighter "%s" to import; the importer knows: %s' % (name, ', '.join(CHARACTERS)))
    return importlib.import_module('.' + name, __name__)


def game_of(d):
    """'tekken8' for a fighter from Tekken 8 (its definition names its TEKKEN8_CODE), 'tekken3' for one from Tekken 3
    (its TEKKEN3_CODE), else 'tekken7'."""
    if isinstance(getattr(d, 'TEKKEN8_CODE', None), str):
        return 'tekken8'
    return 'tekken3' if isinstance(getattr(d, 'TEKKEN3_CODE', None), str) else 'tekken7'
