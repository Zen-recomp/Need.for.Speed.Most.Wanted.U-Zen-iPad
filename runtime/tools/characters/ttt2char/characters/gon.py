"""Gon from Tekken 3 (PlayStation, Europe: SCES-01237), small as he is in Tekken 3.

Only numbers, rules and our own words live here; every byte of his model, textures, animations, moveset, voice,
pictures and the names of his command list is read from the player's own Tekken 3 disc image and Tekken Tag
Tournament 2 when the importer runs (tekken3/importer3.py). Tekken 3's formats are its own (a PlayStation game): his
model, skeleton, clips and moveset are rebuilt for TTT2 (tekken3/: body3, skeleton3, motion3, moveset3), grafted onto
the donor's records.

His size: his skeleton is the donor's 154 bones moved onto his joints (skeleton3.build, scale about 0.45: his hips
about 520 mm up as he stands straight); TTT2 plays his clips on it as Tekken 3 plays them.
"""
NAME = 'Gon'
SHORT_NAME = 'GON'            # his name on the 2D screens, cut from TTT2's own letters (TTT2 shows short names)
TEKKEN3_CODE = 'gon'          # (marks a Tekken 3 fighter: characters.game_of; Tekken 3 names its fighters by number)
CODE = 'gon'                  # his three-letter code in the pack (not a code TTT2 or another added fighter has)
SEX = 'male'

# The donor: a TTT2 fighter whose records, item database, voice list layout, sound banks and costume slot he uses.
# Alex, TTT2's own small dinosaur (a tail on the same bones, a man's moves under a costume): his skeleton is the one
# moved onto Gon's joints, his tail's four spring bones carry Gon's tail
DONOR = 'alx'                 # Alex
DONOR_ROW = 51

# ------------------------------------------------------------------------------------------------ Tekken 3
# where his files are in the pinned disc's archive (tekken3/bns.py, by number: disc.py accepts only that pressing)
TEKKEN3 = {
    'fid': 0x13,                # his fighter id (his moveset is BNS 280 + fid)
    # his record in the program's voice table (exe.voice_lists; importer3.voice_record): not his fighter id. The
    # player by ear: his gas move (b+4) says his gas clip and his attacks his fight shouts (Tekken 3's tones 9..14),
    # the buzzing clip almost never; only this record says so (b+4's shout 3 = the gas clip, the buzz = shout 8,
    # said by one move; with the fighter id's record moves name shouts past its list)
    'voice_record': 18,
    'cell': 17,                 # his select-grid cell (his portrait: BNS 14 + cell; the moves' `who` tests)
    'slots': (42, 43),          # his costume slots (BNS 71 + 4 slot + 0..3): the 1P look, the 2P look
    # his still hit points (importer3.points): Tekken 3 hits with places past his model's joints (hit parts 18..27,
    # moveset3.POINTS: codes 70..73 = held item slots 0..3); TTT2 resolves them as points of a still bone the port
    # poses with its parent (bones past the body's own have no world matrix: the parent is a body bone)
    #   tail     under his hips: slot 0 (70) and slot 3 (73, the b+4 spin) at the tail's tip as he stands
    #   head     under his head: slot 1 (71) at the front of his snout, slot 2 (72) the breath's reach ahead of it
    'points': {'tail': ('KOSHI_jnt', (0, 3)), 'head': ('ATAMA_jnt', (1, 2))},
    # point slots placed where his Tekken 3 moves hit with a part (importer3.fitted_points: the part's baked points
    # in his moves' hit shapes, read from the player's disc at import): {slot: hit part}; slot 1 = the snout's part
    'fit': {1: 23},
    # how far his breath reaches ahead of his snout, in mm of TTT2's world (his breath moves hit along the line from
    # his snout to there) [a guess until tuned in a fight: Tekken 3 keeps no length for it]
    'breath_reach': 700,
    # his breath's look: a TTT2 fighter's beam (that fighter's eff_koyuu_beam00 effect and the other effects of its own
    # (tekken3/effects3.look_effects: a fire beam's flames along the line and on the man it burns), the moves' beam
    # rows copied from that fighter's beam move breathed where it stands (importer3.standing_beam): kind, its beam
    # record): Ogre's (code, motion row) fire breath (Tekken 3's disc has no flame picture)
    'breath_look': ('ogr', 41),
    'breath_part': 26,          # the hit part of his breath moves (moveset3.POINTS)
    # how many frames the beam is drawn from the breath's hit on (Tekken 3 hits on one frame and draws its flame
    # longer), at most to the end of the move's clip [a guess until seen in a fight]
    'breath_frames': 20,
    # his gas (tekken3/effects3.gas): the moves hitting with this hit part (moveset3.POINTS: his tail, raised behind
    # him) blow a TTT2 fighter's gas cloud (that fighter's own effects but its flash: Yoshimitsu's poison cloud) from
    # this body bone of his (his hips, under the tail's root), at the opponent, on their first active frame
    # (Tekken 3's disc keeps no cloud picture we know of)
    'gas_part': 27,
    'gas_look': 'yos',
    'gas_at': 'KOSHI_jnt',
}

# his body to the fight as Tekken 3 makes it (importer3.with_body, title/giant_body.cpp): Tekken 3 has no rule of its
# own for him, his body makes him small: his 14 hurt cylinders as Tekken 3 sizes them against a man's (character.ini
# `hurt`, read from the player's Tekken 3 at import) and a high passing over him while he is on his feet (`small = 1`:
# Tekken 3's highs fly at a man's head, the title lowers its own towards a short fighter's). A man's push spheres.
BODY = 'tekken3'
# his height in mm as he stands (his top about 1.12 m up) for the port's cameras (character.ini `camera`,
# title/fight_camera.cpp): the Arcade intro's and win poses' shots, made for a man's height, are fitted to him
CAMERA = 1100

# his materials (tekken3/body3.py): Alex's body material, and for the texels his textures leave out (cut-out) Alex's
# lizard head's alpha-tested one: (file name or (pack key, member), mesh, polygon)
TEMPLATES = {
    'skin': ('alx.nud', 'MODEL_dummy', 0),
    'skin_alpha': ((0xF5594F46, 2), 'alx_hed_rizard_head', 0),
}
TEMPLATE_TEXTURES = ['alx.nut']

# his two Tekken 3 costumes as the costume chooser's outfits (character.ini outfits, one complete body each: the 1P
# look, then the 2P look), codes no other fighter has
OUTFITS = ('ora', 'orb')

# no Customize wardrobe (TTT2's garments are not made for his body), no Tekken 7 preset outfits
WARDROBE = False
PRESETS = ()

# ------------------------------------------------------------------------------------------------ the 3DS look
# his optional look from the player's own Nintendo 3DS game of him, Gon: Baku Baku Baku Baku Adventure (Japan),
# CTR-P-AG7J (tekken3/look3ds.py: the importer's --3ds): that game's model, textures, voice and picture of him on his
# Tekken 3 self (his skeleton, clips, moveset, hit points, hurt cylinders, effects and command list stay Tekken 3's).
# The files are known by their size and hashes (found in the player's image by structure, never by name); any other
# image leaves him with Tekken 3's look
LOOK_3DS = {
    'game': 'Gon: Baku Baku Baku Baku Adventure (Japan, CTR-P-AG7J)',
    'product': 'CTR-P-AG7J',            # its product code (the launchers' check: look3ds.check)
    # his model with its textures: a part of the game's packed archive (its size, its SHA-1)
    'model': (609664, '3d0ad8ab6e5b2e644f61672a669e6f4613864287'),
    # his 3DS look wears the boxing gloves of this TTT2 fighter, read from the player's TTT2, at the size of his
    # Tekken 3 gloves and in each Tekken 3 costume's glove colour (tekken3/gloves3.py; the Tekken 3 look keeps its own)
    'gloves': 'alx',
    # his 3DS look's second costume wears, as his Tekken 3 second costume does, a shell on his back: the one this TTT2
    # fighter wears on its back in one of its own costumes (Mokujin), read from the player's TTT2, at the size and
    # place of his Tekken 3 shell (tekken3/shell3.py; costume 2 then keeps the 3DS colours, the Tekken 3 look its own)
    'shell': 'mok',
    # the voice table record the 3DS look's voice was picked against (its clips below follow that record's lists;
    # the player approved it as it is): the 3DS look keeps it (importer3.voice_record)
    'voice_record': 0x13,
    'voice': {
        'archive': '93e8304edcc0ac58',      # the game's sound archive (ctr/sound.digest)
        # per voice kind, for each Tekken 3 clip of that kind (their order in his Tekken 3 lists) the 3DS wave that
        # takes its place (ctr/sound.digest of the wave; None: Tekken 3's kept); our picks by each wave's role in
        # the 3DS game (a cry, a jump, a bite, a dash, a head jump, a roar ...), matched to the role of the Tekken 3
        # clip; shouts are said by moves as Tekken 3's are (a move's shout n is the n-th)
        'clips': {
            ('atk', 'm'): ['e535c1da637ccc0f', '136fd41abcaacb6a', '06c4539b6f3a6dcd', 'b79cd11df8a0593e',
                           'b0a4bb2beae85adf', '8b84d9573aff2376'],
            ('dmg', 'm'): ['fb66954e4367ac96', 'fb66954e4367ac96', '29c490a06f56a4d8', '8b62c29d025746eb'],
            ('ko', None): ['050d201a74853b73'],
            # (Tekken 3 says the same lines at the start and at the win; the 3DS game has its own for each)
            ('intro', None): ['8b84d9573aff2376', '4a9a61b8a2cad5cc'],
            ('win', None): ['bcd4c1cd6d65af2a', 'a7b505f95a62c129', 'a6d349042c281fcd'],
        },
        # the 3DS look's own sounds on moves Tekken 3 leaves silent (tekken3/look3ds.own_shouts: said as shouts past
        # his Tekken 3 list by the 3DS look's moveset only; the Tekken 3 look's stays silent there): {his move ('m' +
        # its number in his Tekken 3 moveset): [(frame, wave digest)]}, frame 1 as the move starts or 'hit' at its
        # first active frame; our picks by each wave's role in the 3DS game
        'moves': {
            'm55': [(1, '3feba07b20a3bbb7')],      # 1+3 (a throw attempt)
            'm56': [(1, '3feba07b20a3bbb7')],      # 2+4 (a throw attempt)
            'm166': [(1, '8210985da2084ab0')],     # d/b+1+2, as he lies down
            'm131': [('hit', 'ba46967d7f216d09')],   # 1+2, his breath as it comes out
            'm132': [('hit', 'ba46967d7f216d09')],
            'm163': [(1, 'b0a4bb2beae85adf')],     # f,f+3+4
            'm173': [(1, 'ad4d453971c83f0d')],     # d, d/f+3+4: the charge
            'm200': [(1, '4a9a61b8a2cad5cc')],     # f+3+4
            'm212': [(1, 'c46f72fc0a7218af')],     # f+2+3
        },
    },
    # his portrait (tekken3/art3ds.py): the game's one illustration of him, the piece of a 2D picture object of its
    # packed archive (its size, its SHA-1; which piece), placed in the Tekken 3 portrait's frame that ART's positions
    # are in (x0, y0, height of his opaque part): all of him shows above the select screen's strip, his snout clear
    # of the VS card's edge (his raised claw cut by the other edge); the grid cells, team bars and HUD faces show his
    # head close up (art3ds.bust: the same illustration, not ART's 'bust' framing)
    'art': {
        'picture': (1049728, '8d13431b0825a19178e2dfcf7e040228b7385347'),
        'piece': 2,
        'place': (0, 60, 663),
    },
}

# ------------------------------------------------------------------------------------------------ name call
# his name call on the select screen, joined from TTT2's own announcer's calls (convert/namecall.py: needs TTT2
# only): Tekken 3's call of him was recorded at 8 kHz and his 3DS game has none. TTT2's "Ganryu" up to 40 ms past its
# vowel's onset (the g and its turn into the vowel), then "Lee Chao-LAN" from 30 ms past its last vowel's onset to its
# end (the open vowel, the n and its natural ending), a 45 ms crossfade: "Gon" with the vowel of "Bob" (the player
# chose it by ear among the ones made)
NAME_CALL_JOIN = {'start': ('gan', 0.04), 'end': ('lee', 0.03), 'crossfade': 0.045}

# ------------------------------------------------------------------------------------------------ pictures
# his pictures (convert/art.py), from Tekken 3 (tekken3/pictures3.py): his select screen portrait (the only artwork
# of him on the disc) upscaled, the fights' name graphic, and renders of his model (importer3.renders) for the costume
# chooser; each with where his face is in it (x, y and a length, in its pixels)
ART = {
    # (positions in pixels of the portrait as pictures3 returns it: as wide as the game shows it, 4 times as tall)
    'bust': ('portrait', (400, 300, 260)),          # his head fills the HUD and square faces as the stock faces do
    # the VS / loading portraits: his whole head (the window is narrow and he is wide: the picture ends above the
    # window's bottom and fades into its dark panel)
    'body': ('portrait', (385, 221.3, 135)),
    # the select screen's big portrait (the screen shows only its top part, the rest is behind the mode's strip): his
    # whole head, horns to chin, above the strip
    'select': ('portrait', (365, 269, 165)),
    'name': 'name',
    'costume': 'costume1',
}

# ------------------------------------------------------------------------------------------------ moveset
MOVESET = {
    'name': '[GON]',            # the moveset's name (in its header)
    'fid': 0x13,                # his Tekken 3 fighter id (moveset3.converter)
    # TTT2 bounds (Tekken 3 has none; the user's list, both looks): an air hit of these slams the opponent into the
    # floor, once per juggle (moveset3.Graft3.bounds); his moves named by their number in his moveset (Go_mNNN, the
    # converter's names), every hit of each listed input: f,f+1+2 (its two hits: m125, m126 in the same roll),
    # f,f+1+2,1+2 (the string's second hit: m127, which goes into m128 before its own frame, and m128), d+4 (m129),
    # u+3+4 (its two kicks: m192, m193), u/f+1+2 (m196)
    'bounds': dict.fromkeys(('Go_m125', 'Go_m126', 'Go_m127', 'Go_m128', 'Go_m129', 'Go_m192', 'Go_m193',
                             'Go_m196'), True),
}

# ------------------------------------------------------------------------------------------------ command list
# his command list in Practice: the entries of his own Tekken 3 list (by their number in it: the names are read from
# the player's disc when the importer runs, tekken3/names3.py), each with the Tekken 3 move it shows ('m' + the move's
# number in his moveset: the move the entry's input ends on), or our own title text. An entry made from a state
# (crouching, jumping: his list's own state words) says so ({'state': 'crouch' | 'jump'}): the walk of the list
# (convert/movelist_rows.py) starts from the stance, so such an entry shows only when the stance reaches its move,
# else it is left out (4: the crouch's d/b+3+4 starts the d+3+4 move and goes on to its own move while d/b is still
# held; 10: the jump's 3+4 later than m192's frames)
COMMANDS = [
    'Tekken 3',
    ('m206', 0),
    ('m162', 1),
    ('m125', 2),
    ('m127', 3),
    ('m215', 4, {'state': 'crouch'}),
    ('m170', 5),
    ('m200', 6),
    ('m130', 7),
    ('m212', 8),
    ('m129', 9),
    ('m263', 10, {'state': 'jump'}),
    ('m172', 11, {'state': 'crouch'}),
    ('m192', 12),
    ('m131', 13),
    ('m166', 14),
    ('m42', 15),
    ('m150', 16),
    ('m157', 17),
    ('m120', 18),
    ('m121', 18),
    ('m119', 18),
    ('m55', 19),
    ('m56', 19),
]
