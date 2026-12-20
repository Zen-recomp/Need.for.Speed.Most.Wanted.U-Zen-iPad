#include "title/command_list.h"

#include "title/text.h"

#include <algorithm>
#include <cstring>
#include <map>
#include <sstream>
#include <unordered_map>

namespace cafe::title::command_list {
namespace {

struct PolishPhrase {
    uint64_t english;
    std::u8string_view text;
};

constexpr PolishPhrase kPolish[] = {
#include "title/command_phrases_polish.inc"
    {}, // (the end: the table may be empty)
};

constexpr size_t kHeader = 0x20, kEntry = 92, kKind = 68;
constexpr uint32_t kTitleLine = 8;
constexpr char32_t kFrame = 0x25A0; // the square a title line's text stands between

using ByHash = std::unordered_map<uint64_t, std::string_view>;

uint32_t be16(const std::vector<uint8_t>& b, size_t at) { return uint32_t{b[at]} << 8 | b[at + 1]; }

uint32_t be32(const std::vector<uint8_t>& b, size_t at) {
    return uint32_t{b[at]} << 24 | uint32_t{b[at + 1]} << 16 | uint32_t{b[at + 2]} << 8 | b[at + 3];
}

void put_be32(std::vector<uint8_t>& b, size_t at, uint32_t v) {
    for (int k = 0; k < 4; ++k) b[at + k] = static_cast<uint8_t>(v >> (24 - 8 * k));
}

// The code point at `at` and its length in bytes (one byte, U+FFFD, where the UTF-8 is broken).
char32_t decode(std::string_view s, size_t at, size_t& length) {
    const auto byte = [&](size_t k) { return static_cast<uint8_t>(s[at + k]); };
    const uint8_t first = byte(0);
    length = first < 0x80 ? 1 : first >= 0xF0 ? 4 : first >= 0xE0 ? 3 : first >= 0xC0 ? 2 : 0;
    if (length == 0 || at + length > s.size()) {
        length = 1;
        return first < 0x80 ? first : 0xFFFD;
    }
    char32_t c = length == 1 ? first : first & (0x7F >> length);
    for (size_t k = 1; k < length; ++k) {
        if ((byte(k) & 0xC0) != 0x80) {
            length = 1;
            return 0xFFFD;
        }
        c = c << 6 | (byte(k) & 0x3F);
    }
    return c;
}

// What splits a command into phrases: its glyphs, line breaks and the symbols that stand for inputs.
bool separates(char32_t c) {
    return (c >= 0xE000 && c <= 0xF8FF) || c == U'\n' || c == 0x3010 || c == 0x3011 || c == 0x2606 || c == 0x2191 ||
           c == 0x2193;
}

// Whether a phrase has letters (Latin, Greek or Cyrillic: an English command's), not only digits and signs.
bool has_letters(std::string_view s) {
    for (size_t at = 0, length = 1; at < s.size(); at += length) {
        const char32_t c = decode(s, at, length);
        if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= 0xC0 && c <= 0x4FF && c != 0xD7 && c != 0xF7)) {
            return true;
        }
    }
    return false;
}

// (title: a title line's text, whose frame's squares split it too)
std::string phrases_by(std::string_view english, const ByHash& ours, Counts& counts, bool title = false) {
    std::string out;
    out.reserve(english.size());
    const auto run = [&](std::string_view r) {
        const size_t first = r.find_first_not_of(" \t\r");
        if (first == std::string_view::npos) {
            out.append(r);
            return;
        }
        const size_t last = r.find_last_not_of(" \t\r") + 1;
        const std::string_view phrase = r.substr(first, last - first);
        const auto our = ours.find(phrase_hash(phrase));
        // (ours with its references to the English phrase filled; English where one does not fit)
        const auto filled = our != ours.end() ? text::with_english(our->second, phrase) : std::nullopt;
        out.append(r.substr(0, first));
        if (filled) {
            out.append(*filled);
            ++counts.phrases;
        } else {
            out.append(phrase);
            if (our != ours.end()) {
                ++counts.broken;
            } else if (has_letters(phrase)) {
                ++counts.left;
            }
        }
        out.append(r.substr(last));
    };
    size_t start = 0;
    for (size_t at = 0; at < english.size();) {
        size_t length = 1;
        const char32_t c = decode(english, at, length);
        if (separates(c) || (title && c == kFrame)) {
            run(english.substr(start, at - start));
            out.append(english.substr(at, length));
            start = at + length;
        }
        at += length;
    }
    run(english.substr(start));
    return out;
}

ByHash by_hash(std::span<const Phrase> ours) {
    ByHash map;
    for (const Phrase& p : ours) map.emplace(p.english, p.text);
    return map;
}

} // namespace

std::span<const Phrase> polish_phrases() {
    static const std::vector<Phrase> phrases = [] {
        std::vector<Phrase> out;
        for (const PolishPhrase& p : kPolish) {
            if (!p.text.empty()) out.push_back({p.english, {reinterpret_cast<const char*>(p.text.data()), p.text.size()}});
        }
        return out;
    }();
    return phrases;
}

size_t own_polish_slot(std::string_view command_languages) {
    std::istringstream words{std::string(command_languages)};
    size_t k = 0;
    for (std::string word; words >> word; ++k) {
        const size_t slot = kFirstCommand + k;
        if (word == "pl") return slot >= kFirstOwnSlot && slot < kStrings ? slot : 0;
    }
    return 0;
}

std::string phrases_in_polish(std::string_view english, std::span<const Phrase> ours, Counts& counts, bool title) {
    return phrases_by(english, by_hash(ours), counts, title);
}

std::optional<Polish> in_polish(const std::vector<uint8_t>& file, size_t own_slot, std::span<const Phrase> ours) {
    if (file.size() < kHeader || std::memcmp(file.data(), "MVLT", 4) != 0) return std::nullopt;
    const uint32_t count = be32(file, 8), strings = be32(file, 16), entries = be32(file, 20), demos = be32(file, 24),
                   inputs = be32(file, 28);
    if (strings != kHeader || entries < strings || demos < entries || inputs < demos || inputs > file.size() ||
        count > (demos - entries) / kEntry) {
        return std::nullopt;
    }
    if (own_slot < kFirstOwnSlot || own_slot >= kStrings) own_slot = 0;
    const size_t block = entries - strings;
    // a string of the block, or nothing when its offset is not one
    const auto string_at = [&](uint32_t offset) -> std::optional<std::string_view> {
        if (offset >= block) return std::nullopt;
        const auto* begin = reinterpret_cast<const char*>(file.data() + strings + offset);
        const auto* end = static_cast<const char*>(std::memchr(begin, 0, block - offset));
        if (end == nullptr) return std::nullopt;
        return std::string_view(begin, static_cast<size_t>(end - begin));
    };
    const ByHash map = by_hash(ours);

    Polish polish;
    std::vector<uint8_t> out = file;
    std::string added; // the new strings, after the block
    std::map<std::string, uint32_t, std::less<>> offsets;
    const auto intern = [&](std::string_view s) {
        const auto found = offsets.find(s);
        if (found != offsets.end()) return found->second;
        const auto at = static_cast<uint32_t>(block + added.size());
        offsets.emplace(std::string(s), at);
        added.append(s);
        added.push_back('\0');
        return at;
    };
    for (size_t i = 0; i < count; ++i) {
        const size_t entry = entries + kEntry * i;
        const size_t name_at = entry + 4 * kEnglishName, command_at = entry + 4 * kEnglishCommand;
        const auto name = string_at(be32(file, name_at)), command = string_at(be32(file, command_at));
        if (!name || !command) return std::nullopt;
        // (a title line: its text stands in its names; the other languages show theirs below the English name, in
        // their command, which English leaves empty)
        const bool title = be16(file, entry + kKind) == kTitleLine && command->empty();
        if (own_slot != 0) {
            const auto own = string_at(be32(file, entry + 4 * own_slot));
            if (!own) return std::nullopt;
            if (!own->empty() && *own != (title ? *name : *command)) {
                put_be32(out, command_at, intern(*own));
                ++polish.own;
                continue;
            }
        }
        if (title) {
            const std::string text = phrases_by(*name, map, polish.counts, true);
            if (text == *name) continue;
            put_be32(out, command_at, intern(text));
            ++polish.titles;
            continue;
        }
        const std::string text = phrases_by(*command, map, polish.counts);
        if (text == *command) continue;
        put_be32(out, command_at, intern(text));
        ++polish.commands;
    }
    if (!added.empty()) {
        added.resize((added.size() + 3) & ~size_t{3}, '\0');
        const auto grown = static_cast<uint32_t>(added.size());
        out.insert(out.begin() + entries, added.begin(), added.end());
        for (const size_t at : {size_t{20}, size_t{24}, size_t{28}}) put_be32(out, at, be32(file, at) + grown);
    }
    polish.file = std::move(out);
    return polish;
}

} // namespace cafe::title::command_list
