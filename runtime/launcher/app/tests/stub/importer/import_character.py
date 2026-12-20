#!/usr/bin/env python3
"""Stub of tools/characters/import_character.py for the launcher's tests: the progress lines only, in the real one's
order: an add's fighters (each said added after it), then what they share (with how far it is); a remove's shared
step first, then the packs going; --only-shared that step alone, then the fighters named said added. With
$TTT2_STUB_STATE (a JSON file) it also notes what it added or removed there, and the look a fighter with a 3DS look was
made with (the real one's rule: --3ds gives it unless --look tekken3), which the stub launcher.py status then says;
each run's arguments go on a line of $TTT2_STUB_STATE.log. A fighter's step says its parts as the real one's does
("@progress 2 6 pictures"). With $TTT2_STUB_IMPORT_FAIL it fails at once, as the real one does when the game's folder cannot
be read: a few log lines, "@error <that text>", exit 1."""
import json
import os
import sys
import time


def main():
    args = sys.argv[1:]
    remove = bool(args) and args[0] == "--remove"
    only_shared = "--only-shared" in args
    # (The names: neither an option nor an option's value, as --outfits none or --tekken3 <path>.)
    valued = ("--outfits", "--game", "--tekken3", "--3ds", "--look", "--build-dir", "--config", "--cancel-file")
    rest = args[1:] if remove else args
    names = [a for i, a in enumerate(rest) if not a.startswith("--") and (i == 0 or rest[i - 1] not in valued)]
    names = names[: next((i for i, a in enumerate(names) if "/" in a), len(names))]
    pause = float(os.environ.get("TTT2_STUB_STEP_SECONDS", "0.05"))
    option = lambda name: args[args.index(name) + 1] if name in args[:-1] else None
    look = "3ds" if option("--3ds") and option("--look") != "tekken3" else "tekken3"
    state_file = os.environ.get("TTT2_STUB_STATE", "")
    state = {}
    if state_file and os.path.exists(state_file):
        with open(state_file, encoding="utf-8") as f:
            state = json.load(f)

    fail = os.environ.get("TTT2_STUB_IMPORT_FAIL", "")
    if fail:
        if state_file:
            with open(state_file + ".log", "a", encoding="utf-8") as f:   # (a failed run's arguments too)
                f.write(" ".join(args) + "\n")
        print("Checking the installed game ...", flush=True)
        print("import_character: %s" % fail, file=sys.stderr, flush=True)
        print("@error %s" % fail, flush=True)
        return 1

    def shared():
        print("@step shared", flush=True)
        for k in range(1, 4):
            time.sleep(pause / 3)
            print("@progress %d 3" % k, flush=True)

    def said(name, word):
        print("@%s %s" % (word, name), flush=True)
        if word == "removed":
            state[name] = {"installed": False, "look": None}
        elif not only_shared or name not in state:
            state[name] = {"installed": True, "look": look}
    if remove:
        shared()
        for name in names:
            said(name, "removed")
    elif only_shared:
        shared()
        for name in names:
            said(name, "added")
    else:
        for i, name in enumerate(names):
            print("@step fighter %s %d %d" % (name, i + 1, len(names)), flush=True)
            for k, part in enumerate(("reading", "model", "pictures", "voice", "moves", "writing")):
                time.sleep(pause / 6)
                print("@progress %d 6 %s" % (k, part), flush=True)
            said(name, "added")
        shared()
    if state_file:
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump(state, f)
        with open(state_file + ".log", "a", encoding="utf-8") as f:   # (each run's arguments, one line each)
            f.write(" ".join(args) + "\n")
    print("@done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
