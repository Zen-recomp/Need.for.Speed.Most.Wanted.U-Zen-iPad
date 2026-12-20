"""A Tekken 3 fighter's command list (the in-game move list) read from the player's disc image at import time: each
entry's name and its command, in the list's order. Nothing of it is stored in this project.

Where it is. Part 4 of a costume slot's container (file C) holds the list; the game copies LIST_SIZE bytes of it per
player (0x800784CC). Byte 0 is the number of entries; then for each entry its name and its command, each ended by a
0 byte. Both are drawn by the program's text renderer (0x8007770C), byte by byte:

    0x01-0x1F, 0xA1-0xC3    a word image (Word): a whole word drawn from the costume's font texture (below)
    0x20-0x7F               a character of the font
    0x80-0x87, 0x88-0x8F    an arrow (d/b, d, d/f, b, f, u/b, u, u/f), the second set another look of it (held)
    0x90                    the neutral mark (N)
    0x91-0xA0               a button picture: bits of (byte - 0x91) = buttons 1, 2, 3, 4
    0xFB                    a tab (10 characters wide)
    0xFC                    a new line (a name's second line: a note such as the throw mark)
    0xFD, 0xFE              a narrow (2) and a normal space
    0xFF + code             a format escape (0xFF 0xFF: the character 0xFF)
A command begins with text (the state the move is made from, if any) up to its first arrow or button, then the
inputs: ' or ' between alternatives, '(x or y)' for a choice inside one, '(or x)' for an input that may be left out.

The words. The font and the word images share one 4-bit texture without a CLUT in the costume's textures (the TIM
placed at FONT_PLACE): each of its 4 bit planes is a 1-bit picture (the game draws it with a CLUT that shows one
plane). Character c: i = c - 0x20, column i & 15, plane (i >> 4) & 3, row i >> 6, in CELL-sized cells. Word token t
(k = t - 1 below 0x20, else t - 0x82): it is WIDTHS[k] characters wide (the program's table, read now); for k below
SECOND_COLUMN it starts at x 0, row (k + 6) >> 2, plane (k + 6) & 3, else (j = k - SECOND_COLUMN) at x
SECOND_X, row (j + 8) >> 2, plane j & 3. The word images are drawn in the same font, so Words reads each one by
matching its cells against the font's characters (read only when every cell matches exactly; else it is left for
the caller's own words, MoveList.text(own=)). '@' followed by '#', '$' or '%' draws a circled 1, 2 or 3 (the
glyphs' two halves [read from their pixels]): a move that a later entry continues from.

Which arrow set means a held direction is read from the lists' use [not proven]: plain motions (d, d/f, f) are drawn
with the first set, a direction pressed with a button mostly with the second; notation() writes the second
uppercase (Tekken's held), the first lowercase.

Written for this project from the program's own code and the files themselves (no third-party code).
"""
import collections

import numpy as np

from .. import InputError
from . import bns, model3
from .disc import ASK

LIST_PART = 4                   # the slot container's part with the command list
TEXTURE_PART = 0                # ... and the one with the costume's textures
LIST_SIZE = 0x1A0               # bytes of it the game keeps per player
WIDTHS = 0x800989C0             # the program's word widths (u8 each, in characters)
WORD_COUNT = 0x42
FONT_PLACE = (80, 16)           # the font and words texture: its VRAM place (x, y)
CELL = (6, 12)                  # a character's width, height (pixels)
SECOND_COLUMN, SECOND_X = 0x22, 60
FIRST_LOW, LAST_LOW, FIRST_HIGH, LAST_HIGH = 0x01, 0x1F, 0xA1, 0xC3
ARROW, HELD, NEUTRAL, BUTTON, LAST_BUTTON = 0x80, 0x88, 0x90, 0x91, 0xA0
TAB, NEWLINE, NARROW, SPACE, ESCAPE = 0xFB, 0xFC, 0xFD, 0xFE, 0xFF
DIRECTIONS = ('d/b', 'd', 'd/f', 'b', 'f', 'u/b', 'u', 'u/f')
CIRCLED = {'#': 1, '$': 2, '%': 3}          # after '@'


class ListError(InputError):
    """The command list is not of the layout above, or is cut short."""


Word = collections.namedtuple('Word', 'code')               # a word image token
Glyph = collections.namedtuple('Glyph', 'code')             # an arrow, the neutral mark or a button picture
Escape = collections.namedtuple('Escape', 'code')           # 0xFF + code
Step = collections.namedtuple('Step', 'direction held buttons')     # direction: DIRECTIONS / 'n' / None


def word_index(code):
    """A word token's index in the widths table (0 .. WORD_COUNT - 1), or None when `code` is not one."""
    if FIRST_LOW <= code <= LAST_LOW:
        return code - FIRST_LOW
    if FIRST_HIGH <= code <= LAST_HIGH:
        return code - FIRST_HIGH + LAST_LOW
    return None


def tokens(raw):
    """A name's or command's bytes -> [str (text: characters, spaces, tabs as '\\t', new lines as '\\n') | Word |
    Glyph | Escape]."""
    out = []
    i = 0
    while i < len(raw):
        c = raw[i]
        if word_index(c) is not None:
            out.append(Word(c))
        elif ARROW <= c <= LAST_BUTTON:
            out.append(Glyph(c))
        elif c == ESCAPE and (i + 1 >= len(raw) or raw[i + 1] != ESCAPE):
            out.append(Escape(raw[i + 1] if i + 1 < len(raw) else None))
            i += 1
        else:
            if c == ESCAPE:                     # (0xFF 0xFF: the character)
                i += 1
            text = {TAB: '\t', NEWLINE: '\n', NARROW: ' ', SPACE: ' '}.get(c, chr(c))
            if out and isinstance(out[-1], str):
                out[-1] += text
            else:
                out.append(text)
        i += 1
    return out


def steps(glyphs):
    """Arrow, neutral and button tokens (Glyph codes) -> [Step]: an arrow or the neutral mark followed by a button
    picture is one step."""
    out, i = [], 0
    while i < len(glyphs):
        c = glyphs[i]
        buttons = ()
        if ARROW <= c <= NEUTRAL:
            direction = 'n' if c == NEUTRAL else DIRECTIONS[c & 7]
            held = c == NEUTRAL or c >= HELD
            if i + 1 < len(glyphs) and BUTTON <= glyphs[i + 1] <= LAST_BUTTON:
                buttons = _buttons(glyphs[i + 1])
                i += 1
            out.append(Step(direction, held, buttons))
        else:
            out.append(Step(None, False, _buttons(c)))
        i += 1
    return out


def _buttons(c):
    mask = c - BUTTON
    return tuple(b + 1 for b in range(4) if mask >> b & 1)


def notation(alternative):
    """[Step] -> 'd, d/f, f+2' (held directions uppercase, 'N' the neutral mark)."""
    parts = []
    for s in alternative:
        d = '' if s.direction is None else 'N' if s.direction == 'n' else s.direction.upper() if s.held else \
            s.direction
        parts.append('+'.join(([d] if d else []) + [str(b) for b in s.buttons]) or '?')
    return ', '.join(parts)


def _split(items, word):
    """Items (tokens) split at text `word` outside parentheses -> [[items]]."""
    out, cur, depth = [], [], 0
    for t in items:
        if not isinstance(t, str):
            cur.append(t)
            continue
        text = t
        while text:
            cut = [(text.find(x), x) for x in ('(', ')', word) if text.find(x) >= 0]
            if not cut:
                cur.append(text)
                break
            at, x = min(cut)
            if at:
                cur.append(text[:at])
            if x == '(':
                depth += 1
                cur.append('(')
            elif x == ')':
                depth -= 1
                cur.append(')')
            elif depth:
                cur.append(word)
            else:
                out.append(cur)
                cur = []
            text = text[at + len(x):]
    out.append(cur)
    return out


def alternatives(items):
    """A command's tokens after its state text -> ([[code]] the input alternatives (glyph codes in order), text left
    over (other than spaces, commas and the parentheses' and ' or 's), all of it joined)."""
    found, rest = [], []
    for alt in _split(items, ' or '):
        prefixes = [[]]
        k = 0
        while k < len(alt):
            t = alt[k]
            if t == '(':
                depth, j = 1, k + 1
                while j < len(alt) and depth:
                    depth += {'(': 1, ')': -1}.get(alt[j], 0) if isinstance(alt[j], str) else 0
                    j += 1
                group = list(alt[k + 1:j - 1])
                if group and isinstance(group[0], str) and group[0].lstrip().startswith('or '):
                    group[0] = ' or ' + group[0].lstrip()[3:]        # '(or x)': x or nothing
                inner = alternatives(group)
                rest += [inner[1]] if inner[1] else []
                prefixes = [p + q for p in prefixes for q in inner[0]]
                k = j
                continue
            if isinstance(t, Glyph):
                prefixes = [p + [t.code] for p in prefixes]
            elif isinstance(t, str):
                if t.strip(' ,)'):
                    rest.append(t.strip())
            else:
                rest.append(t)
            k += 1
        found += prefixes
    return found, ' '.join(r if isinstance(r, str) else repr(r) for r in rest)


Entry = collections.namedtuple('Entry', 'index name note state inputs rest raw_name raw_command')
# index: in the list; name, note (its second line), state: tokens; inputs: [[Step]] (alternatives); rest: text of the
# command not understood ('' normally); raw_*: the bytes


def parse(data):
    """A command list's bytes -> [Entry]."""
    data = bytes(data)
    if not data:
        raise ListError('the command list is empty')
    count, at, entries = data[0], 1, []
    for index in range(count):
        fields = []
        for _ in range(2):
            end = data.find(b'\0', at)
            if end < 0:
                raise ListError('the command list is cut short (entry %d of %d)' % (index + 1, count))
            fields.append(data[at:end])
            at = end + 1
        raw_name, raw_command = fields
        name = tokens(raw_name)
        note = []
        for k, t in enumerate(name):
            if isinstance(t, str) and '\n' in t:
                head, tail = t.split('\n', 1)
                note = ([tail] if tail else []) + name[k + 1:]
                name = name[:k] + ([head] if head else [])
                break
        command = tokens(raw_command)
        first = next((k for k, t in enumerate(command) if isinstance(t, Glyph)), len(command))
        state = command[:first]
        # (a '(' just before the first input belongs to the inputs)
        if state and isinstance(state[-1], str) and state[-1].rstrip().endswith('('):
            text = state[-1].rstrip()
            state = state[:-1] + ([text[:-1]] if text[:-1].strip() else [])
            command = command[:first] + ['('] + command[first:]
            first += 1
        codes, rest = alternatives(command[first:])
        entries.append(Entry(index, name, note, state, [steps(c) for c in codes], rest, raw_name, raw_command))
    return entries


def texture_planes(texture):
    """The font and words texture (h, w) of 4-bit values -> its 4 bit planes [(h, w) bool]."""
    t = np.asarray(texture)
    return [((t >> p) & 1).astype(bool) for p in range(4)]


class Words:
    """The word images read with the font they are drawn in: words {code: str} (the words read exactly), unread
    {code: [cells that matched no character]}. planes: texture_planes(); widths: the program's WORD_COUNT widths."""

    def __init__(self, planes, widths):
        self.planes, self.widths = planes, list(widths)
        cw, ch = CELL
        self.font = {}
        for c in range(0x20, 0x80):
            i = c - 0x20
            x, y, p = (i & 15) * cw, (i >> 6) * ch, (i >> 4) & 3
            self.font[chr(c)] = self._cell(p, x, y)
        self.words, self.unread = {}, {}
        for k in range(min(WORD_COUNT, len(self.widths))):
            code = k + FIRST_LOW if k < LAST_LOW else k - LAST_LOW + FIRST_HIGH
            text, bad = self.read(k)
            if bad:
                self.unread[code] = bad
            else:
                self.words[code] = text

    def _cell(self, plane, x, y):
        cw, ch = CELL
        out = np.zeros((ch, cw), bool)
        img = self.planes[plane][y:y + ch, x:x + cw]
        out[:img.shape[0], :img.shape[1]] = img
        return out

    def place(self, k):
        """Word k's (plane, x, y)."""
        if k < SECOND_COLUMN:
            return (k + 6) & 3, 0, ((k + 6) >> 2) * CELL[1]
        j = k - SECOND_COLUMN
        return j & 3, SECOND_X, ((j + 8) >> 2) * CELL[1]

    def read(self, k):
        """Word k -> (its text, [the cells that matched no character exactly])."""
        plane, x, y = self.place(k)
        text, bad = '', []
        for n in range(self.widths[k]):
            cell = self._cell(plane, x + n * CELL[0], y)
            best = min(self.font, key=lambda c: (np.count_nonzero(self.font[c] != cell), c != ' ', c))
            if np.count_nonzero(self.font[best] != cell):
                bad.append(n)
                text += '?'
            else:
                text += best
        return text, bad


def words_from(texture_tims, widths):
    """Words from a costume's texture TIMs (model3.tims of its container's part 0): the 4-bit TIM without a CLUT at
    FONT_PLACE."""
    from .pictures3 import indices
    for tim in texture_tims:
        if tuple(tim.rect[:2]) == FONT_PLACE and tim.bpp == 4 and tim.clut is None and tim.rect[2]:
            return Words(texture_planes(indices(tim)), widths)
    raise ListError('the costume has no font texture: ' + ASK)


def text_of(parts, words, own=None):
    """Tokens -> text: word images by `own` {code: str} first (the caller's own words), else as read (`words`),
    else '{word 0xNN}'; '@#', '@$', '@%' as '(1)', '(2)', '(3)'; tabs and new lines as spaces."""
    out = ''
    for t in parts:
        if isinstance(t, Word):
            got = (own or {}).get(t.code, words.get(t.code) if words else None)
            out += got if got is not None else '{word 0x%02x}' % t.code
        elif isinstance(t, str):
            out += t.replace('\t', ' ').replace('\n', ' ')
        elif isinstance(t, Glyph):
            out += '[%s]' % notation(steps([t.code]))
        else:
            out += '{escape %s}' % ('0x%02x' % t.code if t.code is not None else '')
    for mark, n in CIRCLED.items():
        out = out.replace('@' + mark, '(%d)' % n)
    return ' '.join(out.split())


class MoveList:
    """A fighter's command list: entries [Entry] (parse), words (Words or None). text(entry, own) -> its name as
    text; names(own) -> [(index, name, [notation of each alternative])]; unread_words() -> the word codes used by
    the list that were not read (for own words to fill)."""

    def __init__(self, data, words=None):
        self.entries = parse(data)
        self.words = words

    def _known(self):
        return self.words.words if self.words is not None else {}

    def text(self, entry, own=None):
        return text_of(entry.name, self._known(), own)

    def note(self, entry, own=None):
        return text_of(entry.note, self._known(), own)

    def state(self, entry, own=None):
        return text_of(entry.state, self._known(), own).rstrip(',').strip()

    def names(self, own=None):
        return [(e.index, self.text(e, own), [notation(a) for a in e.inputs]) for e in self.entries]

    def unread_words(self, own=None):
        known = {**self._known(), **(own or {})}
        used = {t.code for e in self.entries for t in e.name + e.note + e.state if isinstance(t, Word)}
        return sorted(used - set(known))


def read(t3, slot, log=None):
    """The command list of costume slot `slot` of the copy t3 (disc.Tekken3), its words read with the costume's font
    and the program's widths -> MoveList."""
    container = t3.bns(bns.slot_entry(slot, 'container'))
    data = bns.item(container, LIST_PART)
    if not data:
        raise ListError('costume slot %d has no command list' % slot)
    textures = bns.item(container, TEXTURE_PART) or b''
    words = words_from(model3.tims(textures), t3.exe.bytes(WIDTHS, WORD_COUNT))
    moves = MoveList(data[:LIST_SIZE], words)
    if log:
        unread = moves.unread_words()
        log('command list: %d entries, %d word images read%s' % (
            len(moves.entries), len(words.words),
            '; %d used words not read (own words needed)' % len(unread) if unread else ''))
    return moves
