#!/usr/bin/env python3
"""Stub of tools/characters/launcher.py for the launcher's tests: answers from $TTT2_STUB_CASE (a golden case). With
$TTT2_STUB_STATE (what the stub import_character.py made or removed), status says those fighters as it left them, and a
fighter with a 3DS look ("look_update" in the case) gets its look and look_update as the real one's: his pack's look
against the look wanted (--look tekken3, else the 3DS look when --3ds is given and the case finds that image); with
$TTT2_STUB_STATE, a status asked without --3ds finds no 3DS image (none chosen)."""
import json
import os
import sys


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    case_file = os.environ.get("TTT2_STUB_CASE", "")
    case = {}
    if case_file:
        with open(case_file, encoding="utf-8") as f:
            case = json.load(f)
    if what == "status" and isinstance(case.get("status_fail"), str):
        print("Traceback (most recent call last):", file=sys.stderr)
        print(case["status_fail"], file=sys.stderr)
        return 1
    answer = case.get(what)
    if answer is None:
        print(json.dumps({"error": "not in the fixture"}))
        return 1 if what == "main" else 0
    state_file = os.environ.get("TTT2_STUB_STATE", "")
    args = sys.argv[2:]
    option = lambda name: args[args.index(name) + 1] if name in args[:-1] else None
    # (Stateful, the 3DS image as the launcher gives it: none without --3ds, as the real one says once it is forgotten.)
    if what == "status" and state_file and answer.get("look3ds") and not option("--3ds"):
        answer["look3ds"] = dict(answer["look3ds"], found=False, path=None, kind="none",
                                 error="No 3DS game image chosen")
    if what == "status" and state_file and os.path.exists(state_file):
        with open(state_file, encoding="utf-8") as f:
            state = json.load(f)
        found = (answer.get("look3ds") or {}).get("found")
        wanted = "tekken3" if option("--look") == "tekken3" or not option("--3ds") else "3ds" if found else None
        for fighter in answer.get("fighters", []):
            made = state.get(fighter.get("name"))
            if made is None:
                continue
            fighter["installed"] = made["installed"]
            fighter["update"] = fighter["outdated"] = fighter["newer"] = False
            if "look_update" in fighter:
                fighter["look"] = made["look"]
                fighter["look_update"] = bool(made["installed"] and wanted and made["look"] != wanted)
                fighter["update"] = fighter["look_update"]
    print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
