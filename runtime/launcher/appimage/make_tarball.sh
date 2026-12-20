#!/bin/bash
# Makes the release's Linux launcher as a folder, for systems where AppImages don't start (no FUSE): the AppDir's
# usr/ (what make_appimage.sh packed into the AppImage) and a start script, as a .tar.gz.
#
#   launcher/appimage/make_tarball.sh APPDIR OUTPUT
#
# APPDIR  the AppDir make_appimage.sh made (BUILD_DIR/AppDir)
# OUTPUT  the .tar.gz to write (Golden_Fist_Launcher-x86_64.tar.gz for a release); it unpacks to one folder named
#         as OUTPUT without .tar.gz, with usr/ and golden-fist-launcher, which starts usr/bin/ttt2-launcher (also
#         through a link to it: the launcher finds its kit and importer beside the program it runs as)
#
# Before packing, the folder is checked as a player starts it: its --version (as an old launcher asks it, without
# a display), and a start through a link to the script with test actions (offscreen, in a scratch home, no
# network) whose start line names the folder's kit and importer. The files are owned by root (0:0) in the archive,
# in name order. The folder doesn't update itself (the AppImage does).

set -eu

die() {
    echo "make_tarball.sh: $*" >&2
    exit 1
}

if [ $# -ne 2 ]; then
    echo "usage: $0 APPDIR OUTPUT" >&2
    exit 2
fi
appdir=$(realpath -e -- "$1") || die "$1 is not there"
output=$(realpath -m -- "$2")
case $output in
    *.tar.gz) ;;
    *) die "$2 does not end in .tar.gz" ;;
esac
name=$(basename "$output" .tar.gz)
[ -d "$(dirname "$output")" ] || die "$(dirname "$output") is not a folder"
[ -x "$appdir/usr/bin/ttt2-launcher" ] || die "$appdir has no usr/bin/ttt2-launcher: give make_appimage.sh's AppDir"
[ -x "$appdir/usr/lib/ttt2/kit/bin/ttt2-build" ] || die "$appdir has no kit (usr/lib/ttt2/kit)"
[ -f "$appdir/usr/share/ttt2/characters/launcher.py" ] || die "$appdir has no importer (usr/share/ttt2/characters)"
repo=$(cd "$(dirname "$0")/../.." && pwd -P)
version=$(sed -n 's/^set(TTT2_LAUNCHER_VERSION \([0-9.]*\))$/\1/p' "$repo/launcher/builder/CMakeLists.txt")
[ -n "$version" ] || die "no TTT2_LAUNCHER_VERSION in launcher/builder/CMakeLists.txt"

work=$(mktemp -d "${TMPDIR:-/tmp}/ttt2-tarball.XXXXXX")
trap 'rm -rf "$work"' EXIT
# (Without links: the launcher names the folders it found from its program's real path.)
work=$(cd "$work" && pwd -P)
folder=$work/pack/$name
mkdir -p "$folder"
cp -a "$appdir/usr" "$folder/"
cat >"$folder/golden-fist-launcher" <<'EOF'
#!/bin/sh
# Starts Golden Fist Launcher from this folder (it finds its kit beside it, in usr/).
here=$(dirname "$(readlink -f "$0")")
exec "$here/usr/bin/ttt2-launcher" "$@"
EOF
chmod 755 "$folder/golden-fist-launcher"

# What an old launcher asks before it switches to a new one: its version, without a display, exactly.
clean=(env -u DISPLAY -u WAYLAND_DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u APPIMAGE -u APPDIR -u TTT2_KIT
    -u TTT2_IMPORTER -u TTT2_PYTHON -u TTT2_LAUNCHER_TEST_SMOKE -u TTT2_LAUNCHER_CONTINUE)
said=$("${clean[@]}" "$folder/golden-fist-launcher" --version) || die "golden-fist-launcher --version failed"
[ "$said" = "ttt2-launcher $version" ] || die "golden-fist-launcher --version says \"$said\", not \"ttt2-launcher $version\""

# A start as a player's, through a link to the script elsewhere (a menu entry's, ~/bin's): the launcher's start
# line names the kit and importer it found, which must be the folder's.
home=$work/home
mkdir -p "$home/bin" "$home/run" && chmod 700 "$home/run"
ln -s "$folder/golden-fist-launcher" "$home/bin/golden-fist-launcher"
code=0
"${clean[@]}" HOME="$home" XDG_CONFIG_HOME="$home/.config" XDG_DATA_HOME="$home/.local/share" \
    XDG_CACHE_HOME="$home/.cache" XDG_RUNTIME_DIR="$home/run" TTT2_SAVE_DIR="$home/saves" \
    TTT2_LAUNCHER_RELEASES="file://$home/no-release.json" TTT2_LAUNCHER_TEST_INSTANCE="ttt2-tarball-$$" \
    SDL_AUDIO_DRIVER=dummy TTT2_LAUNCHER_TEST_AUDIO=dummy TTT2_LAUNCHER_TEST_ACTIONS=quit \
    timeout 120 "$home/bin/golden-fist-launcher" >"$work/start.txt" 2>&1 || code=$?
start_line="ttt2-launcher $version: kit $folder/usr/lib/ttt2/kit, importer $folder/usr/share/ttt2/characters,"
if [ "$code" -ne 0 ] || ! grep -qF -- "$start_line" "$work/start.txt" || ! grep -q '^@test quit ok' "$work/start.txt"; then
    cat "$work/start.txt" >&2
    die "the launcher started through a link to golden-fist-launcher (exit $code) did not find the folder's kit and importer (\"$start_line\") or did not quit"
fi
echo "make_tarball.sh: started as a player's: $(grep -F "ttt2-launcher $version: kit" "$work/start.txt")"

tar -C "$work/pack" --sort=name --owner=0 --group=0 --numeric-owner -czf "$output.part" "$name"
# Read back: one folder, the script executable.
listing=$(tar -tvzf "$output.part")
[ -z "$(tar -tzf "$output.part" | grep -v "^$name/")" ] || die "the archive holds files outside $name/"
grep -Eq "^-rwxr-xr-x 0/0 .* $name/golden-fist-launcher\$" <<<"$listing" ||
    die "the archive's $name/golden-fist-launcher is not an executable owned by 0/0"
mv -f "$output.part" "$output"
echo "Made $output ($(du -h "$output" | cut -f1))"
