#!/usr/bin/env bash
# Fighters and Settings as they move and as they are used, offscreen, against the stubs of tests/stub (never the
# real importer or game), each run in a scratch home of its own below WORK:
#
#   screens.sh LAUNCHER STUB WORK PYTHON
#
# Every frame of every run is checked by the launcher itself ("@audit failed ...": everything painted keeps the
# gutter from its half's seam, inside its plate; once settled the focus frame is on the focused item; no id is
# declared twice in a frame and nothing pressed goes unhandled: either would be a button that does nothing). On top:
# - frame sequences with no input after a tab or section change, at several sizes and scales;
# - Settings' sections and Fighters at 1280x800, 1920x1080, 2560x1440, each at scale 1, 1.25, 1.5 and 2 where
#   that leaves the window's minimum of 960x600 points;
# - a fighter tile's drill-in lock by keys, pad and pointer (the pointer crosses the locked tiles without
#   taking the focus; a click on a tile unlocks onto it; the blue buttons take clicks);
# - the blue side shows the focused fighter only (no second fighter's name);
# - the same walk with Text size 125 and 150 % at 1280x800 and 960x640;
# - the Steam Controller's double reports (each button is the pad's AND a key Steam types, in either order) on a
#   tile, Back in a drill-in and on a page, a dialog's opening: one action each;
# - choosing a key (a key, Esc, the 10 s countdown) and the Steam Controller's double report on a key row
#   (its A is the pad button AND an Enter typed by Steam, in either order: one press, the Enter is not taken as the
#   key, the pad's report is not B);
# - typing the player's name (Settings > Game): the keyboard's text and keys (Enter keeps it, Esc does not, a
#   character it refuses), the on-screen keys with a pad (B, X, Y, Start), the Steam Controller's A on the row and on
#   a key (one press: never Done), a tab change while typing (the name as it was), game.ini as written;
# - the Language row below it: Left and Right change it on the row, the pad's A takes the next one, language:
#   sets one, each written in game.ini;
# - Tekken 3's fighter: each button that chooses his disc image or 3DS image (group header, his panel) opens the
#   browser for it, by pointer, Enter and the pad;
# - a click on the locked crimson side (a fighter's tile drilled in) on a button: it does what it says at once;
# - Settings > Keyboard with both its notes; Enter on the task's details log (things that once did nothing);
# - adding and removing a character with the stub importer, and Cancel while it runs;
# - "Stop and quit?" while an add runs (its percent the strip's), the focus after an add or remove ends (never on
#   Remove), a failed remove's Details (its whole reason and log) by every route;
# - Remove asks first (Keep focused; Escape, B and Keep keep them; Remove removes them once), by pointer, Enter and
#   the pad, drilled in or not; a drill-in from a tile never lands on Remove; the quit question during a task keeps
#   the drill-in; Forget 3DS Image leaves the focus on Choose 3DS Image..., never on Remove; Gon's look switch on one
#   line with his whole panel in view at 1280x800, during a task too.
set -u
LAUNCHER=$1 STUB=$2 WORK=$3 PYTHON=$4
rm -rf "$WORK" && mkdir -p "$WORK"
failures=0
as_user=() # (a run that needs a folder's mode to count: see Settings > Keyboard's notes)
fail() {
    echo "FAILED: $*" >&2
    failures=$((failures + 1))
}

# home NAME: a scratch home with the game installed (by this kit)
home() {
    local h=$WORK/$1
    mkdir -p "$h/.config/ttt2" "$h/run" "$h/Games" && chmod 700 "$h/run"
    local g="$h/Games/Tekken Tag Tournament 2"
    mkdir -p "$g"
    printf '#!/usr/bin/env bash\nexit 0\n' > "$g/Tekken Tag Tournament 2"
    chmod +x "$g/Tekken Tag Tournament 2"
    echo "$g" > "$h/.config/ttt2/installed"
    touch "$g/.ttt2-install"
    echo "kit $(head -n1 "$STUB/kit/VERSION")" > "$g/.ttt2-build"
    echo "$h"
}

# run HOME CASE [VAR=value...] -- [arguments]: the launcher's output in HOME/out.txt (no session bus, no sound)
run() {
    local h=$1 case=$2
    shift 2
    local vars=()
    while [ $# -gt 0 ] && [ "$1" != "--" ]; do
        vars+=("$1")
        shift
    done
    [ "${1:-}" = "--" ] && shift
    env -u DISPLAY -u WAYLAND_DISPLAY -u APPIMAGE -u APPDIR -u TTT2_LAUNCHER_TEST_ACTIONS -u DBUS_SESSION_BUS_ADDRESS \
        HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_DATA_HOME="$h/.local/share" XDG_CACHE_HOME="$h/.cache" \
        XDG_RUNTIME_DIR="$h/run" TTT2_SAVE_DIR="$h/saves" SDL_AUDIO_DRIVER=dummy \
        TTT2_KIT="$STUB/kit" TTT2_IMPORTER="$STUB/importer" TTT2_PYTHON="$PYTHON" \
        TTT2_STUB_CASE="$STUB/../../../model/tests/golden/$case/case.json" \
        TTT2_LAUNCHER_RELEASES="file://$h/no-release.json" TTT2_LAUNCHER_TEST_CUES=1 \
        "${vars[@]}" "${as_user[@]}" timeout 240 "$LAUNCHER" "$@" > "$h/out.txt" 2>&1
    echo $? > "$h/code.txt"
}
has() { grep -q -- "$2" "$1/out.txt" || fail "$1: no '$2' in its output: $(tail -n 5 "$1/out.txt")"; }
hasnt() { grep -q -- "$2" "$1/out.txt" && fail "$1: '$2' in its output: $(grep -m 2 -- "$2" "$1/out.txt")"; }
# clean HOME [FRAMES]: exit 0, no audit problem, no failed step; FRAMES: that many "@frames ... ok", none failed.
clean() {
    local h=$1
    [ "$(cat "$h/code.txt")" = 0 ] || fail "$h: exit code $(cat "$h/code.txt"): $(tail -n 5 "$h/out.txt")"
    grep -q '@audit failed' "$h/out.txt" && fail "$h: $(grep -m 3 '@audit failed' "$h/out.txt")"
    grep -q '@test .* failed' "$h/out.txt" && fail "$h: $(grep -m 3 '@test .* failed' "$h/out.txt")"
    if [ -n "${2:-}" ]; then
        grep -q '@frames .* failed' "$h/out.txt" && fail "$h: $(grep -m 3 '@frames .* failed' "$h/out.txt")"
        local n
        n=$(grep -c '@frames .* ok' "$h/out.txt")
        [ "$n" = "$2" ] || fail "$h: $n frames ok of $2"
    fi
}

# No input after a tab or section change: every frame laid out for the drawn seam, the focus frame on its item.
for spec in "1280x800 1 tab:fighters" "2560x1440 1.5 tab:settings;press:c" "1920x1080 1.25 tab:settings;press:c;press:c" \
    "2560x1440 2 tab:fighters;tab:settings" "2560x1440 1.25 tab:settings;tab:fighters" \
    "1920x1080 1 tab:settings;press:z"; do
    read -r size scale actions <<< "$spec"
    name=f1-$size-$scale-$(echo "$actions" | tr -c 'a-z0-9\n' '-')
    h=$(home "$name")
    run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=$actions" -- --frames "$h/frames" --size "$size" --scale "$scale"
    clean "$h" 7
done

# Each Settings section, its rows walked, and Fighters, at every size and scale (every frame audited).
# (Game first: its name typed on the keyboard and with a pad down to the last keys, then left as it was.)
walk="tab:settings;press:Down;press:Right;press:Left;press:Up;press:Return;type:Zorbax;pad:down;pad:down;pad:down"
walk+=";pad:down;pad:east;press:c;press:Down;press:Down;press:Right;press:Left;press:c;press:Down;press:Right;press:c"
walk+=";press:Down;press:Down;press:Right;press:Left;press:c;tab:fighters;press:Down;press:Right;press:Down;press:Down;quit"
# (Only the windows a player can have: at least 960x600 points, the window's minimum.)
for size in 1280x800 1920x1080 2560x1440; do
    for scale in 1 1.25 1.5 2; do
        awk -v s="$size" -v k="$scale" 'BEGIN { split(s, d, "x"); exit !(d[1] / k >= 960 && d[2] / k >= 600) }' ||
            continue
        h=$(home "f5-$size-$scale")
        run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=$walk" -- --size "$size" --scale "$scale"
        clean "$h"
        [ "$(grep -c '@test .* ok' "$h/out.txt")" -ge 32 ] || fail "f5-$size-$scale: the walk stopped early"
    done
done
# The same walk with a larger Text size at the Steam Deck's 1280x800 and at 960x640: laid out for at
# least the Deck's 1280x800 at 150 % (853x533 points, ui_scale's tests), every frame audited.
for size in 1280x800 960x640; do
    for text in 125 150; do
        h=$(home "text-$size-$text")
        printf 'text_size=%s\n' "$text" > "$h/.config/ttt2/launcher.ini"
        run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=$walk" -- --size "$size"
        clean "$h"
        [ "$(grep -c '@test .* ok' "$h/out.txt")" -ge 32 ] || fail "text-$size-$text: the walk stopped early"
    done
done

# Accept on a tile gives the focus to its blue actions and locks the tiles until Back or a click on them.
h=$(home f4-keys)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;focus:tile:josie;press:Return" -- --frames "$h/frames" \
    --size 1920x1080 --scale 1.5
clean "$h" 7
has "$h" '@cue drill-in'
has "$h" '@frames idle ok (focus fighter:josie,'
h=$(home f4-pad)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;focus:tile:josie;pad:south;pad:east" -- --frames "$h/frames"
clean "$h" 7
has "$h" '@cue drill-out'
has "$h" '@frames idle ok (focus tile:josie,'
h=$(home f4-pointer)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;click:tile:josie;hover:tile:kazumi;hover:tile:reina" -- \
    --frames "$h/frames" --size 2560x1440 --scale 2
clean "$h" 7
has "$h" '@frames idle ok (focus fighter:josie,'
[ "$(sed -n '/@cue drill-in/,$p' "$h/out.txt" | grep -c '@cue move')" = 0 ] ||
    fail "f4-pointer: the pointer moved the focus on the locked tiles"
h=$(home f4-unlock)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;click:tile:josie;click:tile:kazumi" -- --frames "$h/frames"
clean "$h" 7
has "$h" '@cue drill-out'
has "$h" '@frames idle ok (focus tile:kazumi,'
h=$(home f4-blue-click)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;click:tile:kazumi;click:outfits:kazumi;wait:0.6" -- \
    --frames "$h/frames"
clean "$h" 7
has "$h" '@frames idle ok (focus outfits:kazumi,'
hasnt "$h" '@cue drill-out'

# The Steam Controller's A and B, each a pad button AND a key Steam types, in either order (the key first: the pad's
# report comes at the next poll, after the key's frame): one Accept or Back wherever it lands, never a second one on
# what the first opened.
for how in steam steam-key; do
    h=$(home "$how-drill-in")
    run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;focus:tile:josie;$how:south;wait:0.5" -- --frames "$h/frames"
    clean "$h" 7
    [ "$(sed -n '/@cue drill-in/,$p' "$h/out.txt" | grep -v '@cue move' | grep -c '@cue')" = 1 ] ||
        fail "$how-drill-in: $(grep '@cue' "$h/out.txt" | grep -v move | tr '\n' '|')"
    has "$h" '@frames idle ok (focus fighter:josie,'
    h=$(home "$how-drill-out")
    run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;focus:tile:josie;pad:south;wait:0.4;$how:east;wait:0.5" -- \
        --frames "$h/frames"
    clean "$h" 7
    [ "$(sed -n '/@cue drill-out/,$p' "$h/out.txt" | grep -v '@cue move' | grep -c '@cue')" = 1 ] ||
        fail "$how-drill-out: $(grep '@cue' "$h/out.txt" | grep -v move | tr '\n' '|')"
    has "$h" '@frames idle ok (focus tile:josie,'
    h=$(home "$how-back-tab")
    run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;$how:east;wait:0.5" -- --frames "$h/frames"
    clean "$h" 7
    [ "$(grep -c '@cue tab' "$h/out.txt")" = 2 ] || fail "$how-back-tab: $(grep -c '@cue tab' "$h/out.txt") tab changes"
    # (Back on Home's slab: UPDATE, the installed case has a fighter to update.)
    has "$h" '@frames idle ok (focus update-everything,'
    h=$(home "$how-dialog")
    run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=focus:uninstall;$how:south;wait:0.6" -- --frames "$h/frames"
    clean "$h" 7
    [ "$(grep -c '@cue accept' "$h/out.txt")" = 1 ] || fail "$how-dialog: the dialog's button was pressed too"
    has "$h" '@frames idle ok (focus uninstall-cancel,'
done

# Choosing a key.
h=$(home keys-take)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:settings;press:c;press:c;press:Return;press:j;quit"
clean "$h"
has "$h" '@capture start key:dpad_up'
has "$h" '@capture end D-pad Up is J'
grep -q '^dpad_up *= *13' "$h/.config/ttt2/keyboard.ini" || fail "keys-take: keyboard.ini has $(grep dpad_up "$h/.config/ttt2/keyboard.ini")"
h=$(home keys-esc)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:settings;press:c;press:c;press:Return;press:Escape;quit"
clean "$h"
has "$h" '@capture end cancelled with Esc'
h=$(home keys-timeout)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:settings;press:c;press:c;press:Return;wait:10.6;quit"
clean "$h"
has "$h" '@capture end no key was taken yet'
# The Steam Controller's A on a key row: the pad's press starts choosing; the Enter Steam types for it 4 ms later is
# not taken as the key (and starts nothing else); B then stops choosing with D-pad Up still W.
h=$(home keys-steam)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:settings;press:c;press:c;steam:south;wait:0.5;pad:east;quit"
clean "$h"
has "$h" '@capture start key:dpad_up'
has "$h" '@capture end no key was taken yet'
[ "$(grep -c '@capture start' "$h/out.txt")" = 1 ] || fail "keys-steam: one A started choosing more than once"
hasnt "$h" 'is Return'
# The other order: the Enter Steam types arrives first and starts choosing; the pad's report of the same
# A, read at the next poll 30 ms later, is not the pad's B: choosing goes on, the next key is taken.
h=$(home keys-steam-key)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:settings;press:c;press:c;steam-key:south;wait:0.5;press:j;quit"
clean "$h"
has "$h" '@capture start key:dpad_up'
has "$h" '@capture end D-pad Up is J'
[ "$(grep -c '@capture' "$h/out.txt")" = 2 ] || fail "keys-steam-key: $(grep '@capture' "$h/out.txt" | tr '\n' '|')"
hasnt "$h" '@cue back'
# A key it refuses (F11 stays with the game): its note, a refusal cue, choosing goes on until a key it takes.
h=$(home keys-refuse)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:settings;press:c;press:c;press:Return;press:F11;press:j;quit"
clean "$h"
has "$h" '@cue refuse'
has "$h" '@capture end D-pad Up is J'

# Typing the player's name (Settings > Game, its row first). The keyboard: its text, Backspace, a character it
# refuses (said, a refusal cue, typing goes on), Enter keeps the name in game.ini.
name_is() {
    grep -q "^player_name = $2\$" "$1/.config/ttt2/game.ini" ||
        fail "$1: game.ini has $(grep player_name "$1/.config/ttt2/game.ini" 2>/dev/null || echo 'no name')"
}
h=$(home name-keys)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:settings;press:Return;type:Zorbax;press:BackSpace;type:é;type:Q;press:Return;quit"
clean "$h"
has "$h" '@name start'
has "$h" '@cue refuse'
has "$h" '@name end game.ini: player name ZorbaQ'
name_is "$h" ZorbaQ
# Esc, and a tab changed while typing: the name as it was.
h=$(home name-esc)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=player-name:Kept;press:Return;type:Other;press:Escape;press:Return;type:Gone;tab:home;wait:0.3;quit"
clean "$h"
# (Esc says the name kept; Home leaves Settings, typing ends with it.)
has "$h" '@name end kept: game.ini: player name Kept'
[ "$(grep -c '@name end' "$h/out.txt")" = 2 ] ||
    fail "name-esc: $(grep '@name' "$h/out.txt" | tr '\n' '|')"
name_is "$h" Kept
# A pad on the on-screen keys: A types (a capital first), X deletes, Y types a space, Start keeps the name.
h=$(home name-pad)
run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:settings;pad:south;pad:south;pad:west;pad:right;pad:south;pad:north;pad:south;pad:start;quit"
clean "$h"
has "$h" '@name end game.ini: player name W w'
name_is "$h" "W w"
# The Steam Controller's A (its pad's A AND an Enter Steam types, in either order), on the row and on a key: one
# press each, the Enter never taken as Done (the name goes on being typed).
for how in steam steam-key; do
    h=$(home "name-$how")
    run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:settings;$how:south;wait:0.5;$how:south;wait:0.5;type:x;pad:start;quit"
    clean "$h"
    [ "$(grep -c '@name start' "$h/out.txt")" = 1 ] || fail "name-$how: $(grep '@name' "$h/out.txt" | tr '\n' '|')"
    name_is "$h" Qx
done
# The Language row (Settings > Game, below Player name): Right and Left change it on the row, the pad's A takes the
# next one, language: sets one, each saved in game.ini (fr, de, fr, it, es, then it).
h=$(home language)
run "$h" installed \
    "TTT2_LAUNCHER_TEST_ACTIONS=tab:settings;press:Down;press:Right;press:Right;press:Left;language:IT;pad:south;press:Left;quit"
clean "$h"
has "$h" '@test language:IT ok'
grep -q '^language = it$' "$h/.config/ttt2/game.ini" ||
    fail "language: game.ini has $(grep language "$h/.config/ttt2/game.ini" 2>/dev/null || echo 'no language')"

# Tekken 3's fighter, no disc image chosen yet: every button that chooses one of his copies opens the browser for it,
# the TEKKEN 3 group header's and his own panel's, by pointer, Enter and the pad. (The panel's button once had the
# header's id: an id declared twice in a frame does nothing the second time, and the panel's did nothing.)
t3=$WORK/tekken3-case.json
"$PYTHON" -I - "$STUB/../../../model/tests/golden/installed/case.json" "$t3" <<'PY'
import json, sys
case = json.load(open(sys.argv[1]))
case['status']['fighters'].append({
    'name': 'gon', 'display': 'Gon', 'code': 'gon', 'game': 'tekken3', 'dlc': None, 'installed': False,
    'outdated': False, 'newer': False, 'update': False, 'moveset_saved': True, 'outfits': 0, 'outfits_added': False,
    'needs_game': False, 'look': None, 'look_update': False})
case['status']['tekken3'] = {'found': False, 'path': None, 'error': 'No disc image chosen', 'kind': 'none',
                             'title': None}
case['status']['look3ds'] = {'found': False, 'path': None, 'error': 'No 3DS game image chosen', 'kind': 'none',
                             'title': 'A 3DS game'}
json.dump(case, open(sys.argv[2], 'w'))
PY
i=0
for way in "tekken3 click:choose-tekken3" "tekken3 focus:choose-tekken3;press:Return" "3ds click:choose-3ds" \
    "3ds focus:choose-3ds;pad:south" "tekken3 focus:tile:gon;click:tile:gon;click:fv/choose-tekken3" \
    "tekken3 focus:tile:gon;press:Return;press:Return" "tekken3 focus:tile:gon;pad:south;pad:south" \
    "tekken3 focus:tile:gon;click:tile:gon;click:choose-tekken3" "3ds focus:tile:gon;press:Return;click:choose-3ds"; do
    set -- $way
    i=$((i + 1))
    h=$(home "tekken3-$i")
    run "$h" installed "TTT2_STUB_CASE=$t3" "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;$2;ids;quit" -- --size 1280x800
    clean "$h"
    has "$h" "@picker $1"
done

# Both of his images read, Gon added with his 3DS look: his panel's look switch updates him at once with the other
# look (one import, --look tekken3; launcher.ini keeps look3ds_use=no), by pointer and by the pad drilled in; his
# panel's own Forget 3DS Image (Enter, drilled in) forgets it without an import; Choose 3DS Image opens its browser,
# and closing it leaves the list where it was: his tile in view (the list once came back at its top).
t3look=$WORK/tekken3-look-case.json
"$PYTHON" -I - "$t3" "$t3look" <<'PY'
import json, sys
case = json.load(open(sys.argv[1]))
next(f for f in case['status']['fighters'] if f['name'] == 'gon').update(installed=True, look='3ds')
case['status']['tekken3'] = {'found': True, 'path': '/games/t3.cue', 'error': None, 'kind': None, 'title': 'Tekken 3'}
case['status']['look3ds'] = {'found': True, 'path': '/games/gon.3ds', 'error': None, 'kind': None,
                             'title': 'A 3DS game'}
json.dump(case, open(sys.argv[2], 'w'))
PY
i=0
# (Forget 3DS Image goes with the image: the focus then on Choose 3DS Image..., where it was; once it fell on Remove.)
for way in "flip focus:tile:gon;click:look:tekken3" "flip focus:tile:gon;pad:south;focus:look:tekken3;pad:south" \
    "forget focus:tile:gon;press:Return;focus:fv/forget-3ds;press:Return" "forget focus:tile:gon;click:fv/forget-3ds" \
    "forget focus:tile:gon;focus:fv/forget-3ds;pad:south" "choose focus:tile:gon;click:fv/choose-3ds" \
    "back focus:tile:gon;click:fv/choose-3ds;press:Escape;rows:tile:gon:0"; do
    set -- $way
    i=$((i + 1))
    h=$(home "tekken3-look-$i")
    printf 'tekken3_copy=/games/t3.cue\nlook3ds_copy=/games/gon.3ds\n' > "$h/.config/ttt2/launcher.ini"
    run "$h" installed "TTT2_STUB_CASE=$t3look" "TTT2_STUB_STATE=$h/stub-state.json" \
        "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;$2;focused;ids;quit" -- --size 1280x800
    clean "$h"
    imports=$(cat "$h/stub-state.json.log" 2> /dev/null | wc -l)
    case $1 in
    flip)
        [ "$imports" = 1 ] || fail "$h: $imports imports, not one"
        grep -qs -- '--look tekken3' "$h/stub-state.json.log" || fail "$h: not imported with --look tekken3"
        grep -qx 'look3ds_use=no' "$h/.config/ttt2/launcher.ini" || fail "$h: launcher.ini kept no look3ds_use=no" ;;
    forget)
        [ "$imports" = 0 ] || fail "$h: forgetting the 3DS image imported"
        grep -q 'look3ds_copy' "$h/.config/ttt2/launcher.ini" && fail "$h: launcher.ini still names the 3DS image"
        has "$h" "@test focused ok focus fv/choose-3ds" ;;
    choose) has "$h" "@picker 3ds" ;;
    back) has "$h" "@test rows:tile:gon:0 ok 1 in view" ;;
    esac
done

# Things pressed that once did nothing: Settings > Keyboard's two notes (a key given to two inputs, a folder that
# cannot be written: both once had one id, the second did nothing), Enter on the task's details log (its own: it opens
# the log's file where there is one).
# (Root, as in CI's container, writes in a folder whatever its mode: the launcher runs without that right.)
h=$(home knotes)
printf 'dpad_up = 7\ndpad_right = 7\n' > "$h/.config/ttt2/keyboard.ini"
chmod 555 "$h/.config/ttt2"
drop=-dac_override,-dac_read_search
if [ "$(id -u)" = 0 ] && setpriv --inh-caps=$drop --bounding-set=$drop true 2> /dev/null; then
    as_user=(setpriv --inh-caps=$drop --bounding-set=$drop --)
fi
if [ "$(id -u)" = 0 ] && [ ${#as_user[@]} = 0 ]; then
    echo "SKIPPED: Settings > Keyboard's two notes (root, and setpriv cannot drop its right to write anywhere)" >&2
else
    run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:settings;press:c;press:c;click:key:face_top;press:p;quit"
    clean "$h"
    # (The key chosen was not saved: the note that says so was there, beside the one about the key given twice.)
    grep -q 'face_top' "$h/.config/ttt2/keyboard.ini" && fail "$h: keyboard.ini was written: its note was not tested"
    grep -q 'dpad_right = 7' "$h/.config/ttt2/keyboard.ini" || fail "$h: keyboard.ini lost its key given twice"
fi
as_user=()
chmod 755 "$h/.config/ttt2"
h=$(home details-log)
echo "kit $(head -n1 "$STUB/kit/VERSION" | sed 's/-.*//')-111111111111" > "$h/Games/Tekken Tag Tournament 2/.ttt2-build"
run "$h" installed \
    "TTT2_LAUNCHER_TEST_ACTIONS=update-everything;focus:details;press:Return;focus:task/log;press:Return;pad:south;quit"
clean "$h"
has "$h" '@test update-everything ok'

# Adding and removing with the stub importer: the fighter's own progress, the task strip; Cancel.
h=$(home add)
run "$h" installed TTT2_STUB_STEP_SECONDS=0.3 "TTT2_LAUNCHER_TEST_SHOTS=$h/shots" \
    "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;focus:tile:kazumi;add:kazumi;remove:lucky_chloe;quit"
clean "$h"
has "$h" '@test add:kazumi ok'
has "$h" '@test remove:lucky_chloe ok'
h=$(home add-cancel)
run "$h" installed TTT2_STUB_STEP_SECONDS=1 TTT2_LAUNCHER_TEST_CANCEL=0 \
    "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;add-all:tekken7;quit"
has "$h" '@test add-all:tekken7 failed'
grep -q '@audit failed' "$h/out.txt" && fail "add-cancel: $(grep -m 3 '@audit failed' "$h/out.txt")"

# "Stop and quit?" while an add runs: its percent is the running task's, the task strip's number (it once counted the
# game builder's steps over the import's log: 87 % at the start).
h=$(home quit-percent)
run "$h" installed TTT2_STUB_STEP_SECONDS=3 TTT2_LAUNCHER_TEST_QUIT_AT=0.15 \
    "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;add:kazumi;quit"
clean "$h"
has "$h" '@test quit-while-running asks'
read -r dialog strip <<< "$(sed -n 's/^@quit-percent dialog=\([0-9]*\) strip=\([0-9]*\)$/\1 \2/p' "$h/out.txt")"
[ -n "${dialog:-}" ] && [ "$dialog" = "$strip" ] && [ "$dialog" -lt 60 ] ||
    fail "$h: the question's percent is not the strip's: $(grep -m 1 '@quit-percent' "$h/out.txt")"

# An add or remove that ended: the focus is never left on Remove (the panel's main button becomes it), by pointer,
# Enter and the pad, drilled in or not: their tile has it.
i=0
# (A remove asks first: its Remove pressed by the same route.)
for way in "kazumi focus:tile:kazumi;click:fighter:kazumi" "kazumi focus:tile:kazumi;press:Return;press:Return" \
    "kazumi focus:tile:kazumi;pad:south;pad:south" \
    "lucky_chloe focus:tile:lucky_chloe;click:fighter:lucky_chloe;click:remove-confirm" \
    "lucky_chloe focus:tile:lucky_chloe;pad:south;focus:fighter:lucky_chloe;pad:south;pad:right;pad:south" \
    "josie focus:tile:josie;press:Return;focus:remove:josie;press:Return;press:Right;press:Return"; do
    set -- $way
    i=$((i + 1))
    h=$(home "ended-focus-$i")
    run "$h" installed "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;$2;focused;quit" -- --size 1280x800
    clean "$h"
    has "$h" "@test focused ok focus tile:$1"
done

# A remove that failed: its whole reason and its log, from the task strip's Details (pointer, Enter, the pad, and after
# one started from the drilled-in panel), on Home's task screen; Close goes back to Fighters.
long="Cannot remove the characters: the folder /games/example/Tekken Tag Tournament 2/game is not an installed game"
long+=" built by this launcher (no game program and no content in it). Choose the game's folder again on Home, or"
long+=" install it again, then try once more: nothing was changed."
i=0
for way in "click:strip/details" "focus:strip/details;press:Return" "focus:strip/details;pad:south" \
    "focus:tile:lucky_chloe;press:Return;focus:fighter:lucky_chloe;press:Return;press:Right;press:Return;focus:strip/details;pad:south"; do
    i=$((i + 1))
    h=$(home "failed-details-$i")
    start="focus:tile:lucky_chloe;remove:lucky_chloe;"
    case $way in focus:tile:*) start= ;; esac
    run "$h" installed "TTT2_STUB_IMPORT_FAIL=$long" \
        "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;${start}$way;focused;ids;press:Return;focused;quit" -- --size 1280x800
    [ "$(cat "$h/code.txt")" = 0 ] || fail "$h: exit code $(cat "$h/code.txt")"
    grep -q '@audit failed' "$h/out.txt" && fail "$h: $(grep -m 3 '@audit failed' "$h/out.txt")"
    grep -q '@test focused ok focus task/close' "$h/out.txt" || fail "$h: Details did not open the task screen"
    grep '^@ids' "$h/out.txt" | grep -q ' task/log' || fail "$h: no log on the task screen"
    grep '^@ids' "$h/out.txt" | grep -q ' task/again' || fail "$h: no Try Again for the remove"
    [ "$(grep -c '@test focused ok' "$h/out.txt")" = 2 ] || fail "$h: the walk stopped early"
    # (Close: Fighters again, the strip gone with the task, the focus back where it was before the strip.)
    grep '@test focused ok' "$h/out.txt" | tail -n 1 | grep -q 'focus tile:lucky_chloe$' ||
        fail "$h: Close left the focus on $(grep '@test focused ok' "$h/out.txt" | tail -n 1)"
done
# Its Try Again (pointer, Enter, the pad): the same remove once more, back on Fighters; Close by pointer goes back too.
i=0
for way in "click:task/again" "focus:task/again;press:Return" "focus:task/again;pad:south" "click:task/close"; do
    i=$((i + 1))
    h=$(home "failed-again-$i")
    run "$h" installed "TTT2_STUB_IMPORT_FAIL=$long" "TTT2_STUB_STATE=$h/stub-state.json" \
        "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;focus:tile:lucky_chloe;remove:lucky_chloe;click:strip/details;$way;focused;quit" \
        -- --size 1280x800
    [ "$(cat "$h/code.txt")" = 0 ] || fail "$h: exit code $(cat "$h/code.txt")"
    grep -q '@audit failed' "$h/out.txt" && fail "$h: $(grep -m 3 '@audit failed' "$h/out.txt")"
    runs=$(grep -c -- '--remove' "$h/stub-state.json.log" 2> /dev/null)
    case $way in *again*) want=2 ;; *) want=1 ;; esac
    [ "$runs" = "$want" ] || fail "$h: $runs removes, not $want"
    has "$h" '@test focused ok focus tile:lucky_chloe'
done

# "Stop and quit?" during Home's UPDATE of an older install (the builder's steps): the same number as the task strip
# and Home's (Home once gave each of the builder's steps an equal share: 47 % against the strip's 25 %).
h=$(home quit-percent-update)
echo "kit $(head -n1 "$STUB/kit/VERSION" | sed 's/-.*//')-111111111111" > "$h/Games/Tekken Tag Tournament 2/.ttt2-build"
run "$h" installed TTT2_STUB_STEP_SECONDS=0.3 TTT2_LAUNCHER_TEST_QUIT_AT=0.3 \
    "TTT2_LAUNCHER_TEST_ACTIONS=update-everything;quit"
clean "$h"
read -r dialog strip <<< "$(sed -n 's/^@quit-percent dialog=\([0-9]*\) strip=\([0-9]*\)$/\1 \2/p' "$h/out.txt")"
[ -n "${dialog:-}" ] && [ "$dialog" = "$strip" ] ||
    fail "$h: the question's percent is not the strip's: $(grep -m 1 '@quit-percent' "$h/out.txt" || echo none)"

# Remove asks first: "Remove Josie Rizal?" with Keep focused; Keep (pointer), Escape and B keep them, the focus back on
# Remove (drilled in: still drilled in, B then goes back to the tile); its Remove removes them once. By pointer, Enter
# and the pad, drilled in or not.
i=0
for way in "1 focus:tile:josie;click:remove:josie;focused;click:remove-keep;focused;click:remove:josie;click:remove-confirm" \
    "1 focus:tile:josie;focus:remove:josie;press:Return;focused;press:Escape;focused;press:Return;press:Right;press:Return" \
    "1 focus:tile:josie;focus:remove:josie;pad:south;focused;pad:east;focused;pad:south;pad:right;pad:south" \
    "1 focus:tile:josie;press:Return;focus:remove:josie;press:Return;focused;press:Escape;focused;press:Return;press:Right;press:Return" \
    "0 focus:tile:josie;pad:south;focus:remove:josie;pad:south;focused;pad:east;focused;pad:east"; do
    set -- $way
    i=$((i + 1))
    h=$(home "remove-asks-$i")
    run "$h" installed "TTT2_STUB_STATE=$h/stub-state.json" "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;$2;focused;quit" \
        -- --size 1280x800
    clean "$h"
    runs=$(grep -c -- '--remove' "$h/stub-state.json.log" 2> /dev/null)
    [ "${runs:-0}" = "$1" ] || fail "$h: ${runs:-0} removes, not $1"
    seen=$(grep '@test focused ok' "$h/out.txt" | sed 's/.*focus //' | tr '\n' ' ')
    [ "$seen" = "remove-keep remove:josie tile:josie " ] || fail "$h: the focus went $seen"
done
# A drill-in from a tile never lands on Remove while anything else is there: Lucky Chloe (up to date: her row's main
# button removes her) gets her Outfits, Gon (up to date, both images) his look switch on the look he has.
installed=$STUB/../../../model/tests/golden/installed/case.json
i=0
for way in "outfits:lucky_chloe $installed focus:tile:lucky_chloe;press:Return" \
    "outfits:lucky_chloe $installed focus:tile:lucky_chloe;pad:south" "look:3ds $t3look focus:tile:gon;pad:south" \
    "look:3ds $t3look focus:tile:gon;press:Return"; do
    set -- $way
    i=$((i + 1))
    h=$(home "drill-target-$i")
    printf 'tekken3_copy=/games/t3.cue\nlook3ds_copy=/games/gon.3ds\n' > "$h/.config/ttt2/launcher.ini"
    run "$h" installed "TTT2_STUB_CASE=$2" "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;$3;focused;quit" -- --size 1280x800
    clean "$h"
    has "$h" "@test focused ok focus $1"
done
# The quit question while a task runs keeps a drill-in: Keep Running, then B goes back to the tile (it once went
# Home). (Steps of 3 s: the update still runs when the question has been shown and answered.)
h=$(home quit-keeps-drill)
printf 'tekken3_copy=/games/t3.cue\nlook3ds_copy=/games/gon.3ds\n' > "$h/.config/ttt2/launcher.ini"
run "$h" installed "TTT2_STUB_CASE=$t3look" "TTT2_STUB_STATE=$h/stub-state.json" TTT2_STUB_STEP_SECONDS=3 \
    TTT2_LAUNCHER_TEST_QUIT_AT=0.3 \
    "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;focus:tile:gon;pad:south;focus:look:tekken3;pad:south;pad:east;focused;quit" \
    -- --size 1280x800
clean "$h"
has "$h" '@test quit-while-running asks'
has "$h" '@test focused ok focus tile:gon'

# A task that ends while the quit question is open: the question goes (it would say a finished task is not finished),
# nothing quits, and the focus is on the tile, not on the panel's main button (Remove once he is added).
h=$(home quit-task-ends)
run "$h" installed TTT2_STUB_STEP_SECONDS=0.05 TTT2_LAUNCHER_TEST_QUIT_AT=0.3 \
    "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;focus:tile:kazumi;click:fighter:kazumi;wait:1;focused;ids;quit" \
    -- --size 1280x800
clean "$h"
has "$h" '@test quit-asked yes'
has "$h" '@test focused ok focus tile:kazumi'
hasnt "$h" 'keep-running'

# Gon's panel with his portrait (a made-up one: a plain card of the select portrait's size) at the default 1280x800,
# as the player starts (added with his 3DS look, only the disc image chosen: UPDATE READY): his look switch on one
# line (it once broke in two, 3DS under Tekken 3), his whole panel in view without scrolling, his name to his Remove,
# the focus on his tile and drilled in (the seam leans: another width). And while an update runs with both images
# chosen (Change and Forget 3DS Image too): nothing comes near the seam (every frame audited) and it all stays in view.
packs=$WORK/packs
mkdir -p "$packs/gon/art"
printf '# Gon, from a test\ncode = gon\n' > "$packs/gon/character.ini"
"$PYTHON" -I - "$packs/gon/art/portrait_1p.nut" <<'PY'
import struct, sys
w, h = 356, 612
blocks = ((w + 3) // 4) * ((h + 3) // 4)
data = struct.pack('<HHI', 0x7bef, 0x2945, 0x55555555) * blocks
tex = struct.pack('>IIIH', 0x50 + len(data), 0, len(data), 0x50) + b'\0' * 5 + bytes([0]) + struct.pack('>HH', w, h)
tex += b'\0' * (0x50 - len(tex))
open(sys.argv[1], 'wb').write(b'NTP3' + struct.pack('>HH', 2, 1) + b'\0' * 8 + tex + data)
PY
t3ready=$WORK/tekken3-ready-case.json
t3both=$WORK/tekken3-both-case.json
"$PYTHON" -I - "$t3look" "$t3ready" "$t3both" "$packs" <<'PY'
import json, sys
case = json.load(open(sys.argv[1]))
case['status']['packs_folder'] = sys.argv[4]
gon = next(f for f in case['status']['fighters'] if f['name'] == 'gon')
gon.update(update=True, look_update=True)
json.dump(case, open(sys.argv[3], 'w'))
case['status']['look3ds'] = {'found': False, 'path': None, 'error': 'No 3DS game image chosen', 'kind': 'none',
                             'title': 'A 3DS game'}
json.dump(case, open(sys.argv[2], 'w'))
PY
whole="same-line:look:tekken3,look:3ds;in-view:fv/label;in-view:fv/first;in-view:fv/portrait;in-view:remove:gon"
h=$(home gon-panel)
printf 'tekken3_copy=/games/t3.cue\n' > "$h/.config/ttt2/launcher.ini"
run "$h" installed "TTT2_STUB_CASE=$t3ready" \
    "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;focus:tile:gon;$whole;press:Return;focused;$whole;quit" -- --size 1280x800
clean "$h"
has "$h" '@test focused ok focus fighter:gon'
[ "$(grep -c '@test same-line:look:tekken3,look:3ds ok' "$h/out.txt")" = 2 ] || fail "$h: the look switch is not on one line"
h=$(home gon-panel-task)
printf 'tekken3_copy=/games/t3.cue\nlook3ds_copy=/games/gon.3ds\n' > "$h/.config/ttt2/launcher.ini"
run "$h" installed "TTT2_STUB_CASE=$t3both" "TTT2_STUB_STATE=$h/stub-state.json" TTT2_STUB_STEP_SECONDS=0.3 \
    TTT2_LAUNCHER_TEST_RUNNING_CHECKS="$whole;in-view:fv/progress;in-view:fv/forget-3ds" \
    "TTT2_LAUNCHER_TEST_ACTIONS=tab:fighters;focus:tile:gon;press:Return;press:Return;quit" -- --size 1280x800
clean "$h"
hasnt "$h" '@while-running .* failed'
[ "$(grep -c '@while-running .* ok' "$h/out.txt")" = 7 ] || fail "$h: $(grep '@while-running' "$h/out.txt" | tr '\n' '|')"

if [ "$failures" -gt 0 ]; then
    echo "$failures failed (outputs in $WORK/*/out.txt)" >&2
    exit 1
fi
echo "launcher screens: all passed"
