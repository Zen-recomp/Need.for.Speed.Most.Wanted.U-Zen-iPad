#pragma once

// What the importer tells about the player's PC (launcher.py status and
// owned, see tools/characters/launcher.py), read into plain structures.

#include <cstdint>
#include <filesystem>
#include <map>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace launcher {

// The games characters come from, as the importer names them.
inline constexpr const char* kTekken7 = "tekken7";
inline constexpr const char* kTekken8 = "tekken8";
// Its characters are read from the player's own PlayStation disc image, which the player chooses (nothing looks for
// one): Gon. He can wear his look from a 3DS game instead, from its image, chosen too (optional).
inline constexpr const char* kTekken3 = "tekken3";
// The looks a Tekken 3 character's pack can be made with.
inline constexpr const char* kLook3ds = "3ds";

struct Fighter {
    std::string name;            // the importer's name: "kazumi"
    std::string display;         // "Kazumi Mishima"
    std::string code;            // their pack's code ("kzm"; empty from an importer before 0.9)
    std::string game = kTekken7; // the game they come from
    int64_t dlc = 0;             // the Steam app id of their game's DLC that has them, 0 for the game's own
    bool installed = false; // their pack is there
    // Their pack is an older importer's: the game skips it, and adding them
    // again replaces it. (Only with `installed`.)
    bool outdated = false;
    // Their pack is a newer importer's: the game skips it too (it needs
    // updating), and this importer does not replace it. (Only with
    // `installed`, never with `outdated`.)
    bool newer = false;
    // Their pack is in the game, but an older version made it: adding them
    // again gives them what this version adds (outfits, fixes). (Only with
    // `added()`.)
    bool update = false;
    // Their moveset is saved (a Tekken 8 fighter's: their own, whole), so
    // adding them needs neither Steam nor their game running.
    bool moveset_saved = false;
    // (Tekken 8) Their pack fights with a stand-in's moves (Heihachi's): their
    // own could not be saved when they were added. `update` tells whether
    // their own can be had now. (Only with `added()`.)
    bool stand_in = false;
    // (Tekken 7) Their intro and win subtitles are saved: adding them needs
    // no Steam for those. An older importer says nothing: saved.
    bool subtitles_saved = true;
    // Their pack was made without those subtitles (not saved then): `update`
    // is true for it. (Only with `added()`.)
    bool without_subtitles = false;
    // (Tekken 7) Their pack has those subtitles in English but not in every
    // other language the game shows (not saved then): `update` is true for
    // it. (Only with `added()`, never with `without_subtitles`.)
    bool partial_subtitles = false;
    // How many outfits adding them can make (import_character.py
    // --outfits), 0 for none.
    int outfits = 0;
    // Their pack in the game has its outfits. (Only with `added()`.)
    bool outfits_added = false;
    // What all added characters share needs their game whenever it is made
    // again (a character added or removed): their pack, made by an older
    // version, keeps no copy of their pictures and name call, and, their game
    // gone, the shared pictures there have none of theirs. (Only with
    // `added()`.)
    bool needs_game = false;
    // (Tekken 3) They can wear another game's look (Gon: his 3DS game's), the
    // look their pack was made with ("3ds", "tekken3", empty: none there, or
    // a pack made before packs said) and whether adding them again changes
    // it to the one the chosen copies give now (`update` is true then too).
    bool looks = false;
    std::string look;
    bool look_update = false;
    // What all added characters share was not made for their pack as it is
    // now: adding or updating them was stopped before it was made again (the
    // game shows them without their pictures, or with their earlier pack's).
    // `update` is true then too; updating them only makes that again
    // (`update_pack` false) unless their pack is to be made again too.
    // (Only with `added()`.)
    bool unshared = false;
    // Their pack itself is to be made again (an older version's, their
    // subtitles, a stand-in, their look): `update` without `unshared`.
    bool update_pack = false;

    // In the game: a pack it loads.
    bool added() const { return installed && !outdated && !newer; }
    // To update only for what all added characters share: making that again finishes it.
    bool only_unshared() const { return unshared && !update_pack; }
    bool of(std::string_view g) const { return game == g; }
};

// A copy the player chose (launcher.py's "tekken3" and "look3ds").
struct ChosenCopy {
    bool found = false;
    std::string path;  // empty: none chosen
    std::string error; // why it cannot be used, in the player's language (with what to choose instead)
    std::string kind;  // the reason's key ("none": none chosen), empty when found
    std::string title; // what it is ("Tekken 3 (Europe, SCES-01237), ..."; the 3DS game the look is read from)
    bool chosen() const { return !path.empty(); }
};

struct ImporterStatus {
    std::string python_version;
    bool numpy = false, pillow = false;
    // Whether the launcher can get numpy and Pillow for this Python itself
    // (get_python_packages.py: PyPI's wheels into a folder of their own), the
    // bytes it downloads, or why it cannot (another Python version, no glibc).
    bool packages_gettable = false;
    uint64_t packages_size = 0;
    std::string packages_error;
    std::string gamescope, pactl; // their paths, empty when missing
    std::string helper;           // "prebuilt", "mingw", or empty: no way to make Tekken 7's helper
    std::string tekken8_helper;   // the same for Tekken 8's helper
    std::string cc;               // the C compiler Tekken 8's import builds two small parts with, empty: none
    bool steam_installed = false, steam_running = false;
    bool tekken7_found = false;
    std::string tekken7_path;
    std::string tekken7_error; // why Tekken 7 is not usable, empty when it is
    // Its files are there: what the packs share is made from them, even
    // when it cannot run (unknown: taken as usable).
    bool tekken7_readable = false;
    bool tekken8_found = false;
    std::string tekken8_path;
    std::string tekken8_error; // why Tekken 8's files cannot be read, empty when they can
    // Whether it is the build the helper knows, so that a moveset not saved
    // yet can be saved; none when no character needs one.
    std::optional<bool> tekken8_build_known;
    std::string tekken8_run_error; // why it cannot run hidden to save movesets, empty when it can
    ChosenCopy tekken3; // the Tekken 3 disc image chosen: its characters are read from it
    ChosenCopy look3ds; // the 3DS game image chosen for a Tekken 3 character's other look (optional)
    std::string packs_folder;
    bool heihachi_saved = true; // his Tekken 7 moveset, which Tekken 7's imports need (unknown: taken as saved)
    std::string game_error;     // with --game: why the importer cannot read that install
    std::vector<Fighter> fighters;

    // Whether Tekken 7 can be used: found, nothing wrong with it.
    bool tekken7_usable() const { return tekken7_found && tekken7_error.empty(); }
    // Whether Tekken 8's files can be read (its characters added from them).
    bool tekken8_usable() const { return tekken8_found && tekken8_error.empty(); }
    // Whether that game's files can be read, as what the packs share needs.
    bool readable(std::string_view game) const {
        return game == kTekken8 ? tekken8_usable() : game == kTekken3 ? tekken3.found : tekken7_readable;
    }
    bool found(std::string_view game) const {
        return game == kTekken8 ? tekken8_found : game == kTekken3 ? tekken3.found : tekken7_found;
    }
};

std::optional<ImporterStatus> parse_status(std::string_view json, std::string* error = nullptr);

// launcher.py owned: the DLC fighters' ownership, or why it is not known
// (errors: each game Steam could not be asked through, and why; its fighters
// are left out of owned; with error too when both games were asked).
struct Ownership {
    std::map<std::string, bool> owned;
    std::map<std::string, std::string> errors;
    std::string error;
};

Ownership parse_owned(std::string_view json);
// {"owned": {...}} of `owned` (the names are definitions' module names).
std::string ownership_json(const std::map<std::string, bool>& owned);

// launcher.py main: what the repository's main branch has that the launcher's
// build lacks (GitHub's comparison of the build's commit with main), so that
// newer changes are shown before a release brings them. `error` when GitHub
// could not be asked or does not know the commit (then nothing is shown).
struct MainNews {
    int ahead = 0;                     // main's commits the build lacks
    std::string head, page;            // main's commit, and GitHub's page comparing them
    std::vector<std::string> changes;  // the newest commits' titles, newest first
    std::vector<std::string> fighters; // fighters main gives a newer pack revision
    std::vector<std::pair<std::string, std::string>> fresh; // fighters only main has: the name, as shown
    std::string error;
};

MainNews parse_main_news(std::string_view json);
// The commit a kit's VERSION names ("0.4.0-1cab8c68f39b"), empty when none.
std::string build_commit(std::string_view kit_version);

// Steam's last answer, kept (Places::owned_cache) so that the next start
// shows it at once: Steam's first answer after a boot takes most of a
// minute. Only an answer without an error is saved; none when there is none
// or it is not readable.
bool save_ownership(const std::filesystem::path& file, std::string_view json);
std::optional<Ownership> saved_ownership(const std::filesystem::path& file);

} // namespace launcher
