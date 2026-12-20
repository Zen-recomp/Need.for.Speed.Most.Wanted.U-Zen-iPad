#pragma once

// The Practice command lists' words in Polish, which the title has none of
// (see language.h).
//
// A command list (MVLT: data018's `<code>.mvl`, an added fighter's from its
// pack, written by tools/characters convert/movelist.py) is big-endian:
// "MVLT", u16 2, u16 0, u32 entries, u32 demos, then the offsets of the
// string block (0x20), the entries, the demos and their inputs; the strings
// are NUL-ended UTF-8. An entry (92 bytes) starts with 12 u32 offsets from
// the string block: [0] its Japanese name, [1] its English name (every other
// language shows that one too), [2] the reading, [3..11] the command in
// Japanese, English, French, Italian, German, Spanish, Russian, Korean and
// Chinese; then its demos and kind (at 68: 8 a title line, which frames its
// text in the names and in the commands but the Japanese and English ones,
// left empty). Demos name their inputs by number, so the strings can grow.
//
// With Polish the title shows the English command. Its words are phrases
// between glyphs: each run between private-use glyphs (U+E000..U+F8FF), line
// breaks and the input symbols 【 】 ☆ ↑ ↓, its spaces at either end aside,
// gets ours by a hash of its English (phrase_hash; a name in ours is a
// reference to that English, text::with_english); glyphs, spaces and a run
// without ours stay as they were. A title line's English command is empty,
// as its text is in the names (shown in yellow above the command in every
// language, as the moves' names): its English name with its phrases in ours
// (the squares ■ of its frame split them too) becomes its command, as the
// other languages' have theirs. A list that has Polish of its own (a Tekken
// 8 fighter's: its pack's character.ini command_languages names the slot,
// one the title never shows) gives its own command instead, where it has
// one. The file keeps every other byte; the new strings follow the old ones
// and the entries, demos and inputs move up.

#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace cafe::title::command_list {

// The archive the stock fighters' command lists are in.
inline constexpr const char* kArchive = "content/hdd/data018";

// An entry's strings: the English name, the English command, and the slots
// a list may keep its own Polish in (Korean, Chinese: never shown).
inline constexpr size_t kEnglishName = 1, kEnglishCommand = 4, kFirstCommand = 3, kStrings = 12;
inline constexpr size_t kFirstOwnSlot = 10;

// A phrase's hash: 64-bit FNV-1a of its UTF-8 bytes (as item names').
constexpr uint64_t phrase_hash(std::string_view text) {
    uint64_t h = 0xCBF29CE484222325ull;
    for (const char c : text) h = (h ^ static_cast<uint8_t>(c)) * 0x100000001B3ull;
    return h;
}

// Our Polish for an English phrase (by its phrase_hash).
struct Phrase {
    uint64_t english;
    std::string_view text;
};

// Ours (command_phrases_polish.inc).
std::span<const Phrase> polish_phrases();

// The slot of a command list's own Polish from a character.ini
// command_languages (the languages of its 9 commands, in order, e.g.
// "ja en fr it de es ru ko pl"): 0 when it names none the title never shows.
size_t own_polish_slot(std::string_view command_languages);

struct Counts {
    size_t phrases = 0; // phrases given ours
    size_t left = 0;    // phrases with letters left English: none of ours
    size_t broken = 0;  // ... left English: ours has a reference that does not fit (text::with_english)
};

// An English command (or a title line's text: `title`) with its phrases in our Polish.
std::string phrases_in_polish(std::string_view english, std::span<const Phrase> ours, Counts& counts,
                              bool title = false);

struct Polish {
    std::vector<uint8_t> file;
    size_t commands = 0; // English commands given ours
    size_t titles = 0;   // title lines given their text in ours
    size_t own = 0;      // commands and title lines given the list's own
    Counts counts;
};

// The command list with its English commands and title lines in Polish
// (`own_slot`: the slot of its own Polish, 0 none); nothing when it is not a
// command list this reads.
std::optional<Polish> in_polish(const std::vector<uint8_t>& file, size_t own_slot = 0,
                                std::span<const Phrase> ours = polish_phrases());

} // namespace cafe::title::command_list
