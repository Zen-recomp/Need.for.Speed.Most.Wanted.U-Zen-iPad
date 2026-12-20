#include "title/subtitles.h"

#include "title/text.h"

#include <algorithm>
#include <map>
#include <string>
#include <utility>

namespace cafe::title::subtitles {
namespace {

constexpr size_t kEnglishEntry = 1;

struct PolishLine {
    std::string_view key;
    std::u8string_view text;
};

constexpr PolishLine kPolish[] = {
#include "title/subtitles_polish.inc"
    {}, // (the end: the table may be empty)
};

constexpr PolishLine kStory[] = {
#include "title/subtitles_story_polish.inc"
    {}, // (the end: the table may be empty)
};

constexpr PolishLine kEnding[] = {
#include "title/subtitles_ending_polish.inc"
    {}, // (the end: the table may be empty)
};

constexpr PolishLine kOpening[] = {
#include "title/subtitles_opening_polish.inc"
    {}, // (the end: the table may be empty)
};

std::vector<Line> lines_of(std::span<const PolishLine> table) {
    std::vector<Line> out;
    for (const PolishLine& l : table) {
        if (!l.key.empty()) out.push_back({l.key, {reinterpret_cast<const char*>(l.text.data()), l.text.size()}});
    }
    return out;
}

// A line's timing around its words (UTF-8): U+FFFB show U+FFFC hide U+FFF5 U+0001 before, U+FFFB U+0001 U+FFFC
// U+FFFF after.
constexpr std::string_view kShow = "\xEF\xBF\xBB", kStart = "\xEF\xBF\xB5\x01",
                           kEnd = "\xEF\xBF\xBB\x01\xEF\xBF\xBC\xEF\xBF\xBF";

// Where a timed line's words begin and end; nothing when it is not a timed line.
std::optional<std::pair<size_t, size_t>> words_in(std::string_view text) {
    const size_t start = text.find(kStart);
    if (!text.starts_with(kShow) || start == std::string_view::npos || !text.ends_with(kEnd) ||
        start + kStart.size() > text.size() - kEnd.size()) {
        return std::nullopt;
    }
    return std::pair{start + kStart.size(), text.size() - kEnd.size()};
}

// The text with `words` in its words' place, the old words' closing line breaks kept (in every language they
// lift a line over the picture's own text, as the English one's place); nothing when it is not a timed line.
std::optional<std::string> with_words(std::string_view text, std::string_view words) {
    const auto in = words_in(text);
    if (!in) return std::nullopt;
    const std::string_view old = text.substr(in->first, in->second - in->first);
    size_t lift = 0;
    while (lift < old.size() && old[old.size() - 1 - lift] == '\n') ++lift;
    return std::string(text.substr(0, in->first)) + std::string(words) + std::string(old.substr(old.size() - lift)) +
           std::string(kEnd);
}

uint32_t be32(const std::vector<uint8_t>& b, size_t at) {
    return uint32_t{b[at]} << 24 | uint32_t{b[at + 1]} << 16 | uint32_t{b[at + 2]} << 8 | b[at + 3];
}

void put_be32(std::vector<uint8_t>& b, size_t at, uint32_t v) {
    for (int i = 0; i < 4; ++i) b[at + i] = static_cast<uint8_t>(v >> (24 - 8 * i));
}

void pad16(std::vector<uint8_t>& b) { b.resize((b.size() + 15) & ~size_t{15}, 0); }

// {offset, size} of each of a table's entries (a u32 count, then the pairs), each within `limit`; nothing if one
// is not.
std::optional<std::vector<std::pair<size_t, size_t>>> table_of(const std::vector<uint8_t>& b, size_t limit) {
    if (b.size() < 4) return std::nullopt;
    const size_t count = be32(b, 0);
    if (4 + 8 * count > b.size()) return std::nullopt;
    std::vector<std::pair<size_t, size_t>> out;
    for (size_t i = 0; i < count; ++i) {
        const size_t offset = be32(b, 4 + 8 * i), size = be32(b, 8 + 8 * i);
        if (offset > limit || size > limit - offset) return std::nullopt;
        out.push_back({offset, size});
    }
    return out;
}

// A record's flag in its bank's index (table 1's word, the low bits): its line is spoken in the bank's own
// language, and the title does not show it (English's bank has it on the lines said in English).
constexpr uint32_t kSpoken = 0x8;

// The bank with every record's line shown (kSpoken taken off); how many were hidden.
size_t show_spoken(std::vector<uint8_t>& bank) {
    if (bank.size() < 0x20) return 0;
    const size_t index = be32(bank, 16);
    if (index > bank.size() - 4) return 0;
    const size_t count = be32(bank, index);
    if (count > (bank.size() - index - 4) / 16) return 0;
    size_t shown = 0;
    for (size_t i = 0; i < count; ++i) {
        const size_t at = index + 4 + 16 * i + 12;
        const uint32_t word = be32(bank, at);
        if (!(word & kSpoken)) continue;
        put_be32(bank, at, word & ~kSpoken);
        ++shown;
    }
    return shown;
}

// The texts of a bank, by record.
std::vector<std::string> texts_of(const std::vector<uint8_t>& bank) {
    std::vector<std::string> texts;
    text::with_texts(bank, [&](size_t, std::string_view text) -> std::optional<std::string> {
        texts.emplace_back(text);
        return std::nullopt;
    });
    return texts;
}

// The first text of a bank, or nothing.
std::optional<std::string> first_text(const std::vector<uint8_t>& bank) {
    std::vector<std::string> texts = texts_of(bank);
    if (texts.empty()) return std::nullopt;
    return std::move(texts.front());
}

// A line's container with Polish in its English entry, or nothing to keep it; `counts` counts its texts.
std::optional<std::vector<uint8_t>> container_in_polish(const std::vector<uint8_t>& container, size_t entry,
                                                        const std::map<std::string, std::string_view>& ours,
                                                        bool& added, Polish& counts) {
    const auto banks = table_of(container, container.size());
    if (!banks || banks->size() <= kPolishEntry) return std::nullopt;
    const auto bank = [&](size_t k) {
        const auto [offset, size] = (*banks)[k];
        return std::vector<uint8_t>(container.begin() + static_cast<ptrdiff_t>(offset),
                                    container.begin() + static_cast<ptrdiff_t>(offset + size));
    };
    std::vector<uint8_t> out = container;
    // an added fighter's own Polish
    // (the importer's: its language byte the entry's + 1 and a timed text; the title's own entry 10 holds " ",
    // and an added fighter's entries without a text of their own are its English bank)
    const std::vector<uint8_t> own = bank(kPolishEntry);
    const std::optional<std::string> polish = first_text(own);
    if (text::bank_language(own) == kPolishEntry + 1 && (*banks)[kPolishEntry] != (*banks)[kEnglishEntry] && polish &&
        with_words(*polish, "")) {
        put_be32(out, 4 + 8 * kEnglishEntry, static_cast<uint32_t>((*banks)[kPolishEntry].first));
        put_be32(out, 8 + 8 * kEnglishEntry, static_cast<uint32_t>((*banks)[kPolishEntry].second));
        added = true;
        return out;
    }
    // (the records with words in a language of the title's, entries 0 to 9: English's own, or captions its
    // picture shows that the others' fill)
    std::vector<bool> worded;
    for (size_t k = 0; k < kPolishEntry; ++k) {
        const std::vector<std::string> texts = texts_of(bank(k));
        worded.resize(std::max(worded.size(), texts.size()));
        for (size_t r = 0; r < texts.size(); ++r) {
            const auto in = words_in(texts[r]);
            if (in && in->second > in->first) worded[r] = true;
        }
    }
    // ours, with the English line's timing
    const auto changed = text::with_texts(bank(kEnglishEntry), [&](size_t record, std::string_view text) {
        counts.worded += worded[record];
        const std::string key = std::to_string(entry) + (record == 0 ? "" : "." + std::to_string(record));
        const auto our = ours.find(key);
        std::optional<std::string> line = our == ours.end() ? std::nullopt : with_words(text, our->second);
        counts.texts += line && *line != text;
        return line;
    });
    if (!changed) return std::nullopt;
    // (nothing is said in Polish: the lines English's bank hides as said in English show too, ours or English)
    std::vector<uint8_t> english = std::move(*changed);
    counts.spoken += show_spoken(english);
    if (english == bank(kEnglishEntry)) return std::nullopt;
    pad16(out);
    put_be32(out, 4 + 8 * kEnglishEntry, static_cast<uint32_t>(out.size()));
    put_be32(out, 8 + 8 * kEnglishEntry, static_cast<uint32_t>(english.size()));
    out.insert(out.end(), english.begin(), english.end());
    return out;
}

} // namespace

std::span<const Line> polish_lines() {
    static const std::vector<Line> lines = lines_of(kPolish);
    return lines;
}

std::span<const MovieFile> movie_files() {
    static const std::vector<Line> story = lines_of(kStory), ending = lines_of(kEnding), opening = lines_of(kOpening);
    static const MovieFile files[] = {
        {kStoryFile, "Fight Lab story", story},
        {kEndingFile, "ending movies", ending},
        {kOpeningFile, "opening movies", opening},
    };
    return files;
}

std::optional<Polish> in_polish(const std::vector<uint8_t>& file, std::span<const Line> ours) {
    const auto entries = table_of(file, file.size());
    if (!entries) return std::nullopt;
    std::map<std::string, std::string_view> by_key;
    for (const Line& l : ours) by_key.emplace(std::string(l.key), l.text);
    Polish polish;
    std::vector<uint8_t>& out = polish.file;
    out.assign(4 + 8 * entries->size(), 0);
    put_be32(out, 0, static_cast<uint32_t>(entries->size()));
    pad16(out);
    for (size_t i = 0; i < entries->size(); ++i) {
        const auto [offset, size] = (*entries)[i];
        std::vector<uint8_t> entry(file.begin() + static_cast<ptrdiff_t>(offset),
                                   file.begin() + static_cast<ptrdiff_t>(offset + size));
        bool added = false;
        const size_t texts = polish.texts;
        if (auto changed = container_in_polish(entry, i, by_key, added, polish)) {
            entry = std::move(*changed);
            if (added || polish.texts > texts) ++(added ? polish.added : polish.ours);
        }
        put_be32(out, 4 + 8 * i, static_cast<uint32_t>(out.size()));
        put_be32(out, 8 + 8 * i, static_cast<uint32_t>(entry.size()));
        out.insert(out.end(), entry.begin(), entry.end());
        pad16(out);
    }
    return polish;
}

} // namespace cafe::title::subtitles
