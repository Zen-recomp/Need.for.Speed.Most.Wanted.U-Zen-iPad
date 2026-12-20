"""The player's 3DS game image for a Tekken 3 fighter's other look (a definition's LOOK_3DS, look3ds.py): where its
model lies (find_model) and what the launchers say of the image the player chose (check), quickly and without numpy
(launcher.py status asks at every refresh: the header, then the archives' indexes and the model part's bytes)."""
import os

from .. import InputError
from ..ctr import container, irarc


def find_model(romfs, size, sha1):
    """The bytes of the archive part of `size` bytes and SHA-1 `sha1` in any packed archive of the RomFS
    (irarc.find_in), or None."""
    for index, data in irarc.find_in(romfs):
        try:
            archive = irarc.Archive(romfs.read(index), romfs.window(data))
        except irarc.ArchiveError:
            continue
        parts = archive.find(size, sha1)
        if parts:
            return archive.read(parts[0])
    return None


# what the launchers say of the chosen 3DS game (check()'s 'error'), by its kind ({path}, {why}: the detail; the
# launchers tell it in the player's language by the kind: launcher.py look3ds)
MESSAGES = {
    'missing': 'there is no file {path}',
    'folder': '{path} is a folder, not the game\'s .3ds, .cci or .cxi file',
    'not_3ds': '{path} is not a 3DS game image ({why})',
    'encrypted': '{path} is encrypted: only a decrypted image can be read (no key is ever used)',
    'other_game': '{path} is another 3DS game ({why})',
    'no_model': '{path} holds no model of {name} known to this importer (another version?)',
    'unreadable': '{path} cannot be read ({why})',
}


def check(path, d):
    """What a launcher says about `path` as the 3DS game for the definition d's LOOK_3DS (quickly: its header, then its
    model found as open_look finds it): {'found': bool, 'path', 'error': the player's message or None, 'kind':
    MESSAGES' key or None, 'why': its detail or None, 'title': the game's description (LOOK_3DS['game'])}. An image
    whose product code is not LOOK_3DS['product'] is another game (a bare RomFS has none: its model decides)."""
    spec = d.LOOK_3DS
    path = os.path.abspath(os.path.expanduser(path))

    def refused(kind, why=None):
        return {'found': False, 'path': path, 'kind': kind, 'why': why, 'title': spec.get('game'),
                'error': MESSAGES[kind].format(path=path, why=why, name=d.NAME.split(' (')[0])}
    if not os.path.exists(path):
        return refused('missing')
    if os.path.isdir(path):
        return refused('folder')
    try:
        image = container.open_image(path)
    except container.ImageEncrypted:
        return refused('encrypted')
    except container.NotCtrImage as error:
        return refused('not_3ds', str(error))
    except (InputError, OSError, ValueError) as error:
        return refused('unreadable', str(getattr(error, 'strerror', None) or error))
    try:
        if image.product and spec.get('product') and image.product != spec['product']:
            return refused('other_game', image.product)
        if find_model(image.romfs, *spec['model']) is None:
            return refused('no_model')
    except (InputError, OSError, ValueError, KeyError, IndexError) as error:
        return refused('unreadable', str(getattr(error, 'strerror', None) or error))
    finally:
        image.close()
    return {'found': True, 'path': path, 'error': None, 'kind': None, 'why': None, 'title': spec.get('game')}
