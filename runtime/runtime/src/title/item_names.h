#pragma once

// The customization items' names in Polish, which the title has none of
// (see language.h).
//
// data053 holds an item database per fighter (`<code>.xml`, binary XML: the
// title reads a fighter's by a table of keys by its id; an added fighter's
// CUSTOMIZE mode takes the one of the fighter its shop list is of, Jun's or
// Lars's). Each <Item label="..."> has a child per language with its name
// (<Japanease name="...">, <English name="...">, <French name="...">, ...)
// and one per language with how its move is done, when it gives one
// (<English_tech name="...">). With Polish the title reads English's: each
// <English> and <English_tech> name gets ours, by a hash of its English text
// (english_hash; a name in ours is a reference to that English,
// text::with_english), where its markup (text::markup, line breaks aside) is
// the English text's; the rest of the file stays as it was.
//
// The format (big-endian): "BXML", u32 the file's size, u32 where the string
// table starts, u32 0, u32 the node count, three u32 0; the nodes from 0x20,
// 28 bytes each, in pre-order {u32 tag, u32 depth, u32 next sibling, u32 first
// child, u32 0, u32 attribute count, u32 first attribute}; the attributes
// after them, 8 bytes each in the nodes' order {u32 name, u32 value}; then the
// string table (every offset above is into it): NUL-ended UTF-8, each string
// once, in the order the nodes first use them (a node's tag, then its
// attributes' names and values), up to the file's end. A file is rebuilt in
// that order: with no name changed it is the file byte for byte.

#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>
#include <vector>

namespace cafe::title::item_names {

// The archive the item databases are in.
inline constexpr const char* kArchive = "content/hdd/data053";

// A text's hash: 64-bit FNV-1a of its UTF-8 bytes.
constexpr uint64_t english_hash(std::string_view text) {
    uint64_t h = 0xCBF29CE484222325ull;
    for (const char c : text) h = (h ^ static_cast<uint8_t>(c)) * 0x100000001B3ull;
    return h;
}

// Our Polish for an English name or move text (by its english_hash).
struct Name {
    uint64_t english;
    std::string_view text;
};

// Ours (item_names_polish.inc), by hash.
std::span<const Name> polish_names();

struct Polish {
    std::vector<uint8_t> file;
    size_t names = 0;  // <English> names given ours
    size_t moves = 0;  // <English_tech> texts given ours
    size_t kept = 0;   // ... left in English: ours does not keep the English text's markup
    size_t broken = 0; // ... or ours has a reference that does not fit (text::with_english)
};

// The database with its English names and move texts in our Polish; nothing
// when it is not a database this reads.
std::optional<Polish> in_polish(const std::vector<uint8_t>& file, std::span<const Name> ours = polish_names());

} // namespace cafe::title::item_names
