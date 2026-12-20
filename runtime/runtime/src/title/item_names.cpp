#include "title/item_names.h"

#include "title/text.h"

#include <algorithm>
#include <cstring>
#include <map>
#include <string>
#include <unordered_map>

namespace cafe::title::item_names {
namespace {

struct PolishName {
    uint64_t english;
    std::u8string_view text;
};

constexpr PolishName kPolish[] = {
#include "title/item_names_polish.inc"
    {}, // (the end: the table may be empty)
};

constexpr size_t kHeader = 0x20, kNode = 28, kAttribute = 8;
constexpr uint32_t kNone = 0xFFFFFFFF;

uint32_t be32(const std::vector<uint8_t>& b, size_t at) {
    return uint32_t{b[at]} << 24 | uint32_t{b[at + 1]} << 16 | uint32_t{b[at + 2]} << 8 | b[at + 3];
}

void put_be32(std::vector<uint8_t>& b, size_t at, uint32_t v) {
    for (int k = 0; k < 4; ++k) b[at + k] = static_cast<uint8_t>(v >> (24 - 8 * k));
}

// A text's markup without its line breaks.
std::u32string markup_unbroken(std::string_view text) {
    std::u32string marks = text::markup(text);
    std::erase(marks, U'\n');
    return marks;
}

} // namespace

std::span<const Name> polish_names() {
    static const std::vector<Name> names = [] {
        std::vector<Name> out;
        for (const PolishName& n : kPolish) {
            if (!n.text.empty()) out.push_back({n.english, {reinterpret_cast<const char*>(n.text.data()), n.text.size()}});
        }
        return out;
    }();
    return names;
}

std::optional<Polish> in_polish(const std::vector<uint8_t>& file, std::span<const Name> ours) {
    if (file.size() < kHeader || !std::equal(file.begin(), file.begin() + 4, "BXML") || be32(file, 4) != file.size()) {
        return std::nullopt;
    }
    const size_t strings = be32(file, 8), count = be32(file, 16);
    if (strings > file.size() || count > (strings - kHeader) / kNode) return std::nullopt;
    const size_t attributes_at = kHeader + kNode * count;
    if ((strings - attributes_at) % kAttribute != 0) return std::nullopt;
    const size_t attributes = (strings - attributes_at) / kAttribute;
    // a string of the table, or nothing when its offset is not one
    const auto string_at = [&](uint32_t offset) -> std::optional<std::string_view> {
        if (offset >= file.size() - strings) return std::nullopt;
        const auto* begin = reinterpret_cast<const char*>(file.data() + strings + offset);
        const auto* end = static_cast<const char*>(std::memchr(begin, 0, file.size() - strings - offset));
        if (end == nullptr) return std::nullopt;
        return std::string_view(begin, static_cast<size_t>(end - begin));
    };
    std::unordered_map<uint64_t, std::string_view> by_hash;
    for (const Name& n : ours) by_hash.emplace(n.english, n.text);

    Polish polish;
    std::vector<uint8_t>& out = polish.file;
    out.assign(file.begin(), file.begin() + static_cast<ptrdiff_t>(strings));
    std::string table;
    std::map<std::string, uint32_t, std::less<>> offsets;
    const auto intern = [&](std::string_view s) {
        const auto found = offsets.find(s);
        if (found != offsets.end()) return found->second;
        const auto at = static_cast<uint32_t>(table.size());
        offsets.emplace(std::string(s), at);
        table.append(s);
        table.push_back('\0');
        return at;
    };
    std::vector<bool> done(attributes);
    for (size_t i = 0; i < count; ++i) {
        const size_t node = kHeader + kNode * i;
        const auto tag = string_at(be32(file, node));
        if (!tag) return std::nullopt;
        put_be32(out, node, intern(*tag));
        const size_t n = be32(file, node + 20), first = be32(file, node + 24);
        if (n == 0) continue;
        if (first == kNone || first > attributes || n > attributes - first) return std::nullopt;
        const bool english = *tag == "English", move = *tag == "English_tech";
        for (size_t a = first; a < first + n; ++a) {
            const size_t at = attributes_at + kAttribute * a;
            const auto name = string_at(be32(file, at)), value = string_at(be32(file, at + 4));
            if (!name || !value || done[a]) return std::nullopt;
            done[a] = true;
            put_be32(out, at, intern(*name));
            std::string_view text = *value;
            std::optional<std::string> filled; // (ours with its references to the English text filled)
            if ((english || move) && *name == "name" && !text.empty()) {
                const auto our = by_hash.find(english_hash(text));
                if (our != by_hash.end()) filled = text::with_english(our->second, text);
                if (our != by_hash.end() && !filled) {
                    ++polish.broken;
                } else if (filled && *filled != text) {
                    if (markup_unbroken(*filled) == markup_unbroken(text)) {
                        text = *filled;
                        ++(english ? polish.names : polish.moves);
                    } else {
                        ++polish.kept;
                    }
                }
            }
            put_be32(out, at + 4, intern(text));
        }
    }
    if (std::find(done.begin(), done.end(), false) != done.end()) return std::nullopt; // (an attribute no node has)
    out.insert(out.end(), table.begin(), table.end());
    put_be32(out, 4, static_cast<uint32_t>(out.size()));
    return polish;
}

} // namespace cafe::title::item_names
