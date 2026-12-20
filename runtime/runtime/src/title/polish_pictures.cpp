#include "title/polish_pictures.h"

#include "title/lettering.h"

#include <algorithm>
#include <cstdarg>
#include <cstdio>
#include <optional>

namespace cafe::title::polish_pictures {

namespace {

using lettering::Align;

constexpr const char* kHudArchive = "content/hdd/data003";
constexpr const char* kTitleArchive = "content/hdd/data007";
constexpr const char* kSpecialArchive = "content/hdd/data055";

// Layouts (LMB) and the texture sets (NTP3) that go with them.
constexpr uint32_t kSelectLayout = 0x3DBB1771, kSelectSet = 0x23CAEC22;             // select screen, English
constexpr uint32_t kGermanSelectLayout = 0xC7AB8865, kGermanSelectSet = 0x39EA28C0; // ... German
constexpr uint32_t kFightLayout = 0x7C26A748, kFightSet = 0x7C8EF99A;               // fight cards, English
constexpr uint32_t kFrenchFightLayout = 0x3E8A5F39, kFrenchFightSet = 0x5BCE14C8;   // ... French
constexpr uint32_t kGermanFightLayout = 0x8636385C, kGermanFightSet = 0x66AE3D78;   // ... German
constexpr uint32_t kSpanishFightLayout = 0x594DF894, kSpanishFightSet = 0xF3CE0C3A; // ... Spanish
constexpr uint32_t kHudSet = 0x7C476BDE; // the fight's screen (timer digits, labels), each label in every language
constexpr uint32_t kEntryLayout = 0x794FFCD9, kEntrySet = 0xFB833313;               // players' entry screen
constexpr uint32_t kBallLayout = 0x891F12CC, kBallSet = 0x96AE8716;                 // Tekken Ball's courses
constexpr uint32_t kMushroomLayout = 0xCBDD64FD, kMushroomSet = 0xC732455A;         // Mushroom Battle's stages

constexpr File kFiles[] = {
    {kTitleArchive, kSelectLayout},   {kTitleArchive, kSelectSet},      {kTitleArchive, kGermanSelectLayout},
    {kTitleArchive, kGermanSelectSet}, {kTitleArchive, kFightLayout},    {kTitleArchive, kFightSet},
    {kTitleArchive, kEntryLayout},    {kTitleArchive, kEntrySet},       {kSpecialArchive, kBallLayout},
    {kSpecialArchive, kBallSet},      {kSpecialArchive, kMushroomLayout}, {kSpecialArchive, kMushroomSet},
    {kTitleArchive, kFrenchFightLayout}, {kTitleArchive, kFrenchFightSet}, {kTitleArchive, kGermanFightLayout},
    {kTitleArchive, kGermanFightSet}, {kTitleArchive, kSpanishFightLayout}, {kTitleArchive, kSpanishFightSet},
    {kHudArchive, kHudSet},
};

constexpr uint8_t nibble(char c) {
    return static_cast<uint8_t>(c <= '9' ? c - '0' : c - 'a' + 10);
}
constexpr std::array<uint8_t, 16> md5_of_hex(const char (&hex)[33]) {
    std::array<uint8_t, 16> out{};
    for (size_t i = 0; i < 16; ++i) out[i] = static_cast<uint8_t>(nibble(hex[2 * i]) << 4 | nibble(hex[2 * i + 1]));
    return out;
}

constexpr uint32_t kBc3 = 0x33;
constexpr Replaced kReplaced[] = {
    {{kSelectSet, 10}, 600, 52, kBc3, md5_of_hex("018940ea117d0f74a677a6b58e939b34")},
    {{kSelectSet, 11}, 600, 52, kBc3, md5_of_hex("d7d5484853b4ac564ad3118375242731")},
    {{kSelectSet, 59}, 512, 512, kBc3, md5_of_hex("31915184aba3c1e70d1db271d680d18d")},
    {{kSelectSet, 64}, 512, 512, kBc3, md5_of_hex("d27f9a8b01aa4906c714e5e013a09b31")},
    {{kSelectSet, 66}, 512, 512, kBc3, md5_of_hex("dfe7bd7001910f5db2d4a717be4ca1f9")},
    {{kSelectSet, 67}, 512, 512, kBc3, md5_of_hex("4f9fe1a8f6e5fe691c9a069dbd70b9cd")},
    {{kSelectSet, 68}, 512, 512, kBc3, md5_of_hex("7f45e2b4f113e3a423833c1eba6e7086")},
    {{kFightSet, 17}, 580, 140, kBc3, md5_of_hex("b245079f49d437a424b8f8729d6da215")},
    {{kFightSet, 23}, 512, 512, kBc3, md5_of_hex("65e4ed17466b48866fb3e0a942e11059")},
    {{kFightSet, 25}, 512, 512, kBc3, md5_of_hex("571f12ebfd6e5f51a38686b4b11e1e8f")},
    {{kEntrySet, 9}, 600, 52, kBc3, md5_of_hex("777afdf44aeec4ddd933173cc77f2450")},
    {{kEntrySet, 21}, 512, 512, kBc3, md5_of_hex("487b7601b2d2062bac942b1ab68df257")},
    {{kBallSet, 2}, 640, 48, kBc3, md5_of_hex("b1198a738752ac030130692b3d99ae6f")},
    {{kBallSet, 7}, 640, 48, kBc3, md5_of_hex("a921649923eb7c9e794cf479c47bbc89")},
    {{kBallSet, 12}, 680, 48, kBc3, md5_of_hex("3377c1abeb113ef6818a9b7ecb041c9b")},
    {{kMushroomSet, 13}, 512, 512, kBc3, md5_of_hex("9ef72224799260889296d6ac5d75473b")},
    {{kMushroomSet, 14}, 512, 512, kBc3, md5_of_hex("10e99cd502a8e6a23b0626099134dba6")},
    {{kHudSet, 239}, 280, 80, kBc3, md5_of_hex("ab1db2b1a745f651b7a27069dfba6806")},
    {{kHudSet, 240}, 232, 80, kBc3, md5_of_hex("ace25ae80abf4c224fb5902aeebf04f5")},
};

enum class Style {
    kChrome, // metal letters in a black edge (lettering::chrome_word)
    kFire,   // the chrome letters' shapes in fire colours (coloured_word)
    kCard,   // the fight cards' sans: one line, or two (lettering::sans_lines)
    kLabel,  // the fight labels' sans: one line
};

// A shape of a layout, or (layout 0) a whole texture of a set: `shape` its
// number.
struct Picture {
    uint32_t layout, set, shape;
    const char* key; // the record whose text it shows
    Style style;
    Align align;
    int stage = 0;      // Mushroom Battle's: "<key's text> <stage>"
    bool learnt = true; // its letters are among those the chrome pictures are made of
    bool two_lines = false;
};

constexpr Picture kPictures[] = {
    // the select screen's modes
    {kSelectLayout, kSelectSet, 189, "common_88", Style::kChrome, Align::kCentre},
    {kSelectLayout, kSelectSet, 191, "online_943", Style::kChrome, Align::kCentre},
    {kSelectLayout, kSelectSet, 193, "online_159", Style::kChrome, Align::kCentre},
    {kSelectLayout, kSelectSet, 195, "common_246", Style::kChrome, Align::kCentre},
    {kSelectLayout, kSelectSet, 197, "online_160", Style::kChrome, Align::kCentre},
    {kSelectLayout, kSelectSet, 199, "online_324", Style::kChrome, Align::kCentre},
    {kSelectLayout, kSelectSet, 201, "common_144", Style::kChrome, Align::kCentre},
    {kSelectLayout, kSelectSet, 203, "online_106", Style::kChrome, Align::kCentre},
    {kSelectLayout, kSelectSet, 205, "online_123", Style::kChrome, Align::kCentre},
    {kSelectLayout, kSelectSet, 207, "online_124", Style::kChrome, Align::kCentre},
    {kSelectLayout, kSelectSet, 209, "online_125", Style::kChrome, Align::kCentre},
    {kSelectLayout, kSelectSet, 211, "Manu_1502", Style::kChrome, Align::kCentre},
    // Tekken Ball's courses
    {kBallLayout, kBallSet, 287, "Manu_1534", Style::kChrome, Align::kLeft},
    {kBallLayout, kBallSet, 304, "Manu_1533", Style::kChrome, Align::kLeft},
    {kBallLayout, kBallSet, 316, "Manu_1532", Style::kChrome, Align::kLeft},
    // Mushroom Battle's stages
    {kMushroomLayout, kMushroomSet, 89, "common_1", Style::kChrome, Align::kLeft, 1},
    {kMushroomLayout, kMushroomSet, 75, "common_1", Style::kChrome, Align::kLeft, 2},
    {kMushroomLayout, kMushroomSet, 61, "common_1", Style::kChrome, Align::kLeft, 3},
    {kMushroomLayout, kMushroomSet, 47, "common_1", Style::kChrome, Align::kLeft, 4},
    {kMushroomLayout, kMushroomSet, 33, "common_1", Style::kChrome, Align::kLeft, 5},
    {kMushroomLayout, kMushroomSet, 19, "common_1", Style::kChrome, Align::kLeft, 6},
    // the fight's cards
    {kFightLayout, kFightSet, 789, "common_102", Style::kFire, Align::kCentre},
    {kFightLayout, kFightSet, 665, "common_715", Style::kCard, Align::kRight},
    {kFightLayout, kFightSet, 667, "common_97", Style::kCard, Align::kRight},
    {kFightLayout, kFightSet, 424, "common_694", Style::kCard, Align::kCentre, 0, true, true},
    {kFightLayout, kFightSet, 642, "common_742", Style::kCard, Align::kCentre, 0, true, true},
    // the players' entry screen of the modes for two or more (its letters not learnt: the pictures above are
    // drawn from the same letters with or without these)
    {kEntryLayout, kEntrySet, 74, "online_943", Style::kChrome, Align::kCentre, 0, false},
    {kEntryLayout, kEntrySet, 76, "common_246", Style::kChrome, Align::kCentre, 0, false},
    {kEntryLayout, kEntrySet, 78, "online_106", Style::kChrome, Align::kCentre, 0, false},
    {kEntryLayout, kEntrySet, 120, "Manu_1502", Style::kChrome, Align::kCentre, 0, false},
    // the fight's labels of a rank to win or lose (textures of their own)
    {0, kHudSet, 239, "common_696", Style::kLabel, Align::kCentre},
    {0, kHudSet, 240, "common_697", Style::kLabel, Align::kCentre},
};

// Pictures whose letters the chrome pictures are made of: the English ones
// above, and German ones with letters English lacks (Z, Ü's dots for Ż).
struct Source {
    uint32_t layout, set, shape;
    const char* key;
};
constexpr Source kGermanSources[] = {
    {kGermanSelectLayout, kGermanSelectSet, 197, "online_160"},
    {kGermanSelectLayout, kGermanSelectSet, 193, "online_159"},
    {kGermanSelectLayout, kGermanSelectSet, 211, "Manu_1502"},
};

// Pictures the sans letters are cut from, first drawn from first: the
// cards' and labels' own (each showing its record's text in a language),
// and the rank plates' (black letters on wood: small letters the cards
// lack).
enum class Language { kEnglish, kFrench, kItalian, kGerman, kSpanish };
struct SansSource {
    uint32_t layout, set, shape;
    const char* key;
    Language language;
    lettering::Ink ink = lettering::Ink::kBright;
    lettering::Rect inside{}; // where its letters are (a plate's edge left out); all of it if empty
};
// Inside a rank plate's wooden edge.
constexpr lettering::Rect kPlateInside{18, 20, 164, 56};
constexpr SansSource kCardSources[] = {
    {kFightLayout, kFightSet, 665, "common_715", Language::kEnglish},
    {kFightLayout, kFightSet, 667, "common_97", Language::kEnglish},
    {kFightLayout, kFightSet, 424, "common_694", Language::kEnglish},
    {kFightLayout, kFightSet, 642, "common_742", Language::kEnglish},
    {kFightLayout, kFightSet, 563, "common_761", Language::kEnglish, lettering::Ink::kDark, kPlateInside},
    {kFightLayout, kFightSet, 553, "common_756", Language::kEnglish, lettering::Ink::kDark, kPlateInside},
    {kSpanishFightLayout, kSpanishFightSet, 665, "common_715", Language::kSpanish},
    {kSpanishFightLayout, kSpanishFightSet, 667, "common_97", Language::kSpanish},
    {kSpanishFightLayout, kSpanishFightSet, 424, "common_694", Language::kSpanish},
    {kGermanFightLayout, kGermanFightSet, 665, "common_715", Language::kGerman},
    {kGermanFightLayout, kGermanFightSet, 667, "common_97", Language::kGerman},
    {kFrenchFightLayout, kFrenchFightSet, 424, "common_694", Language::kFrench},
    {kFrenchFightLayout, kFrenchFightSet, 642, "common_742", Language::kFrench},
};
constexpr SansSource kLabelSources[] = {
    {0, kHudSet, 239, "common_696", Language::kEnglish}, {0, kHudSet, 240, "common_697", Language::kEnglish},
    {0, kHudSet, 241, "common_696", Language::kFrench},  {0, kHudSet, 242, "common_697", Language::kFrench},
    {0, kHudSet, 243, "common_696", Language::kItalian}, {0, kHudSet, 244, "common_697", Language::kItalian},
    {0, kHudSet, 245, "common_696", Language::kGerman},  {0, kHudSet, 246, "common_697", Language::kGerman},
    {0, kHudSet, 247, "common_696", Language::kSpanish}, {0, kHudSet, 248, "common_697", Language::kSpanish},
};

const std::vector<uint8_t>* file(const Files& files, uint32_t hash) {
    const auto it = files.find(hash);
    return it == files.end() ? nullptr : &it->second;
}

std::optional<std::string> text(const Texts& texts, const char* key) {
    const auto it = texts.find(key);
    if (it == texts.end()) return std::nullopt;
    return it->second;
}

class Reader {
public:
    explicit Reader(const Files& files) : files_(files) {}

    // A shape's picture: where it is, and its pixels.
    struct Found {
        Target target;
        lettering::Rect rect;
    };
    std::optional<Found> find(uint32_t layout, uint32_t set, uint32_t shape) {
        if (layout == 0) { // a whole texture
            const ntp3::Texture* t = texture(set, shape);
            if (!t) return std::nullopt;
            return Found{{set, shape}, {0, 0, t->width, t->height}};
        }
        auto& shapes = layouts_[layout];
        if (!shapes) {
            const auto* f = file(files_, layout);
            shapes = f ? lettering::shape_pictures(*f) : std::nullopt;
            if (!shapes) shapes.emplace();
        }
        const auto it = shapes->find(shape);
        if (it == shapes->end()) return std::nullopt;
        const ntp3::Texture* t = texture(set, it->second.atlas);
        if (!t || t->width != it->second.atlas_width || t->height != it->second.atlas_height) return std::nullopt;
        return Found{{set, it->second.atlas}, it->second.rect};
    }

    const ntp3::Texture* texture(uint32_t set, uint32_t index) {
        auto& textures = sets_[set];
        if (!textures) {
            const auto* f = file(files_, set);
            textures = f ? ntp3::parse(*f) : std::nullopt;
            if (!textures) textures.emplace();
        }
        return index < textures->size() ? &(*textures)[index] : nullptr;
    }

    // Its pixels (decoded once).
    Rgba* pixels(const Target& t) {
        auto it = pixels_.find(t);
        if (it == pixels_.end()) {
            const ntp3::Texture* texture = this->texture(t.set, t.index);
            auto decoded = texture ? ntp3::decode(*texture) : std::nullopt;
            it = pixels_.emplace(t, decoded ? std::move(*decoded) : Rgba{}).first;
        }
        return it->second.width ? &it->second : nullptr;
    }

    std::optional<Rgba> picture(const Found& f) {
        const Rgba* all = pixels(f.target);
        if (!all) return std::nullopt;
        return crop(*all, f.rect.x, f.rect.y, f.rect.width, f.rect.height);
    }

private:
    const Files& files_;
    std::map<uint32_t, std::optional<std::map<uint32_t, lettering::ShapePicture>>> layouts_;
    std::map<uint32_t, std::optional<std::vector<ntp3::Texture>>> sets_;
    std::map<Target, Rgba> pixels_;
};

std::string utf8(std::u32string_view text) {
    std::string out;
    for (const char32_t c : text) {
        if (c < 0x80) {
            out += static_cast<char>(c);
        } else if (c < 0x800) {
            out += static_cast<char>(0xC0 | c >> 6);
            out += static_cast<char>(0x80 | (c & 0x3F));
        } else {
            out += static_cast<char>(0xE0 | c >> 12);
            out += static_cast<char>(0x80 | (c >> 6 & 0x3F));
            out += static_cast<char>(0x80 | (c & 0x3F));
        }
    }
    return out;
}

__attribute__((format(printf, 1, 2))) std::string format(const char* f, ...) {
    char line[256];
    va_list args;
    va_start(args, f);
    std::vsnprintf(line, sizeof line, f, args);
    va_end(args);
    return line;
}

// A word in fire is condensed as far as this, then made smaller; its letters
// this far apart (pixels, at the chrome letters' size: capitals 22 high).
constexpr double kFireCondense = 0.56, kFireGap = 1.5;

// The letters a picture shows of its record's text: its letters but the
// markup; an English card shows an all-capitals text with only its first
// letter a capital, the other languages' pictures theirs in capitals.
std::u32string shown_text(const std::string& text, bool english) {
    std::u32string out;
    bool small = false, parameter = false;
    for (const char32_t c : lettering::utf32(text)) {
        // markup; U+FFFA takes the code point after it as its parameter
        if (parameter) {
            parameter = false;
            continue;
        }
        parameter = c == 0xFFFA;
        if (c < 0x20 || (c >= 0xE000 && c <= 0xF8FF) || c >= 0xFFF0) continue;
        out += c;
        small = small || lettering::upper(std::u32string(1, c)) != std::u32string(1, c);
    }
    if (!english) return lettering::upper(out);
    return small ? out : lettering::capitalised(out);
}

} // namespace

std::span<const File> files() { return kFiles; }

std::span<const Replaced> replaced() { return kReplaced; }

Result draw(const Files& files, const Languages& texts, const Md5& md5) {
    Result result;
    result.pictures = std::size(kPictures);
    Reader reader(files);
    // the textures drawn on: those listed, as listed
    std::map<Target, bool> listed;
    const auto as_listed = [&](const Target& t) {
        const auto [it, fresh] = listed.try_emplace(t, false);
        if (!fresh) return it->second;
        const auto r = std::find_if(std::begin(kReplaced), std::end(kReplaced),
                                    [&](const Replaced& x) { return x.target == t; });
        const ntp3::Texture* x = reader.texture(t.set, t.index);
        it->second = r != std::end(kReplaced) && x && x->width == r->width && x->height == r->height &&
                     x->gx2_format() == r->format && x->level0_size() <= x->data.size() &&
                     (!md5 || md5(std::span(x->data.data(), x->level0_size())) == r->md5);
        return it->second;
    };
    const auto of_language = [&](Language l) -> const Texts& {
        switch (l) {
        case Language::kFrench: return texts.french;
        case Language::kItalian: return texts.italian;
        case Language::kGerman: return texts.german;
        case Language::kSpanish: return texts.spanish;
        case Language::kEnglish: break;
        }
        return texts.english;
    };
    // the chrome letters: of the English pictures (each shows its record's English text), then the German
    lettering::Letters letters;
    const auto learn = [&](uint32_t layout, uint32_t set, uint32_t shape, const Texts& from, const char* key,
                           int stage) {
        const auto found = reader.find(layout, set, shape);
        const auto picture = found ? reader.picture(*found) : std::nullopt;
        auto shown = text(from, key);
        if (!picture || !shown) return;
        std::u32string word = lettering::upper(lettering::utf32(*shown));
        if (stage) word += U" " + lettering::utf32(std::to_string(stage));
        if (!letters.add(*picture, word)) {
            result.notes.push_back(format("letters of picture %u (%s) not told apart", shape, key));
        }
    };
    for (const Picture& p : kPictures) {
        if (p.style == Style::kChrome && p.learnt) learn(p.layout, p.set, p.shape, texts.english, p.key, p.stage);
    }
    for (const Source& s : kGermanSources) learn(s.layout, s.set, s.shape, texts.german, s.key, 0);

    // the sans letters of the cards and of the labels
    const auto sans = [&](std::span<const SansSource> sources) {
        lettering::SansLetters out;
        for (const SansSource& s : sources) {
            const auto found = reader.find(s.layout, s.set, s.shape);
            auto picture = found ? reader.picture(*found) : std::nullopt;
            const auto shown = text(of_language(s.language), s.key);
            if (!picture || !shown) continue;
            if (s.inside.width) {
                for (uint32_t y = 0; y < picture->height; ++y) {
                    for (uint32_t x = 0; x < picture->width; ++x) {
                        if (x >= s.inside.x && x < s.inside.x + s.inside.width && y >= s.inside.y &&
                            y < s.inside.y + s.inside.height) {
                            continue;
                        }
                        const size_t at = (size_t{y} * picture->width + x) * 4;
                        std::fill_n(picture->pixels.begin() + static_cast<ptrdiff_t>(at), 4, uint8_t{0});
                    }
                }
            }
            if (!out.add(*picture, shown_text(*shown, s.language == Language::kEnglish), s.ink)) {
                result.notes.push_back(format("sans letters of picture %u (%s) not told apart", s.shape, s.key));
            }
        }
        return out;
    };
    const lettering::SansLetters card_letters = sans(kCardSources), label_letters = sans(kLabelSources);

    for (const Picture& p : kPictures) {
        const auto found = reader.find(p.layout, p.set, p.shape);
        const auto picture = found ? reader.picture(*found) : std::nullopt;
        if (!picture) {
            result.notes.push_back(format("picture %u: not where expected; stays English", p.shape));
            continue;
        }
        if (!as_listed(found->target)) {
            result.notes.push_back(format("picture %u: its texture is not the one listed; stays English", p.shape));
            continue;
        }
        const auto ours = text(texts.polish, p.key), theirs = text(texts.english, p.key);
        if (!ours || !theirs || *ours == *theirs) {
            result.notes.push_back(format("picture %u: %s has no Polish; stays English", p.shape, p.key));
            continue;
        }
        std::u32string word = lettering::utf32(*ours);
        if (p.stage) word += U" " + lettering::utf32(std::to_string(p.stage));
        lettering::Fit fit;
        std::optional<Rgba> drawn;
        switch (p.style) {
        case Style::kChrome: drawn = lettering::chrome_word(*picture, lettering::upper(word), letters, p.align, &fit); break;
        case Style::kFire:
            drawn = lettering::coloured_word(*picture, lettering::upper(word), letters, &fit, kFireCondense, kFireGap);
            break;
        case Style::kCard:
        case Style::kLabel: {
            const std::u32string line = lettering::capitalised(word);
            drawn = lettering::sans_lines(*picture, shown_text(*theirs, true),
                                          p.two_lines ? lettering::two_lines(line) : std::vector{line},
                                          p.style == Style::kCard ? card_letters : label_letters, p.align, &fit);
            break;
        }
        }
        if (!drawn) {
            result.notes.push_back(
                format("picture %u: \"%s\" could not be drawn (a letter missing?); stays English", p.shape, utf8(word).c_str()));
            continue;
        }
        auto texture = result.textures.find(found->target);
        if (texture == result.textures.end()) {
            texture = result.textures.emplace(found->target, *reader.pixels(found->target)).first;
        }
        put(texture->second, *drawn, found->rect.x, found->rect.y);
        ++result.drawn;
        result.notes.push_back(format("picture %u: \"%s\" drawn, %.2f high, %.2f wide", p.shape, utf8(word).c_str(),
                                      fit.scale, fit.condense));
    }
    return result;
}

} // namespace cafe::title::polish_pictures
