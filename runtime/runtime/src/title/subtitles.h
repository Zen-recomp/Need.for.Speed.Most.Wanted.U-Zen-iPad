#pragma once

// The fighters' intro and win subtitles in Polish, which the title has
// none of (see language.h).
//
// The title's subtitle file (entry 917395eb; with added fighters the
// importer's copy, shared/keys/) holds a language container per line (a
// fighter id's 30 lines): u32 16, 16 x {u32 offset, u32 size} of its text
// banks, one bank per text language (entry = the title's text language -
// 1: 1 English, 3 French, ... 9 Russian; 10 to 15 the title leaves unused,
// a " " each). A bank holds the line's text (one or more, spoken in turn)
// with its timing: U+FFFB show U+FFFC hide U+FFF5 U+0001, the words,
// U+FFFB U+0001 U+FFFC U+FFFF. The file itself (big-endian): u32 count,
// count x {u32 offset, u32 size}, each entry 16-aligned; an empty one is
// four bytes 0xFF.
//
// With Polish the title runs in English (entry 1); each line's entry 1
// then shows Polish where there is one: the added fighters' own (the
// importer writes it to entry 10: a timed text there), else ours for the
// title's own lines (subtitles_polish.inc, by entry), with the English
// line's timing (roster.h: prepare_subtitles serves it). A bank's index
// marks the lines said in its own language (a flag in the record's word),
// which the title does not show: English's marks the lines said in
// English. Nothing is said in Polish, so entry 1 then shows every line,
// ours or, where there is none, English's.
//
// The movies' lines are files of the same kind: per movie a language
// container whose banks hold that movie's lines, one timed record each. The
// Fight Lab story's (entry 9dc7a6fa, its two parts): one movie for every
// language, its captions (places, the time skip) in English in the picture;
// English's bank leaves those records empty, the others' fill them. The
// fighters' ending movies' (entry b84749b2, a movie by fighter id * 2) and
// the opening movies' (entry dc9d9d2f) are read at start-up as the story's.
// With Polish each record of a movie's entry 1 shows ours (by "movie" /
// "movie.record"), captions included, with the English timing and closing
// line breaks (in every language they lift a line over a title in the
// picture) (presentation.cpp serves them: movie_files).

#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>
#include <vector>

namespace cafe::title::subtitles {

// The subtitle file's entry in the title's archives.
inline constexpr uint32_t kFile = 0x917395EB;

// The movies' subtitle files': the Fight Lab story's, the ending movies', the
// opening movies'.
inline constexpr uint32_t kStoryFile = 0x9DC7A6FA;
inline constexpr uint32_t kEndingFile = 0xB84749B2;
inline constexpr uint32_t kOpeningFile = 0xDC9D9D2F;

// The container entry an added fighter's Polish line is in.
inline constexpr size_t kPolishEntry = 10;

// A line of ours: `key` the file's entry ("12"), or its k-th text ("12.1").
struct Line {
    std::string_view key, text;
};

// Our Polish for the title's own lines (subtitles_polish.inc).
std::span<const Line> polish_lines();

// A movies' subtitle file and our Polish for its lines.
struct MovieFile {
    uint32_t hash;               // its entry in the title's archive (data003)
    std::string_view name;       // what the log calls it
    std::span<const Line> lines; // "movie" / "movie.record"
};

// The movies' subtitle files with our Polish: the Fight Lab story's
// (subtitles_story_polish.inc), the ending movies' (subtitles_ending_polish.inc)
// and the opening movies' (subtitles_opening_polish.inc).
std::span<const MovieFile> movie_files();

struct Polish {
    std::vector<uint8_t> file;
    size_t ours = 0;   // the title's lines (a file's entries) shown in our Polish
    size_t added = 0;  // lines shown in their own Polish (entry 10)
    size_t texts = 0;  // texts (an entry's records) shown in our Polish
    size_t worded = 0; // texts with words in English or in another of the title's languages (entries 0 to 9)
    size_t spoken = 0; // texts English's bank hides as said in English, shown
};

// The subtitle file with each line's English entry showing its Polish (see
// above); nothing when the file is not as described.
std::optional<Polish> in_polish(const std::vector<uint8_t>& file, std::span<const Line> ours = polish_lines());

} // namespace cafe::title::subtitles
