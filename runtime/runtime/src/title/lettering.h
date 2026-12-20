#pragma once

// New words in the lettering of the title's pictures, made from its own
// pictures as the title runs: a word the title shows as a picture (a mode's
// banner, a plate) becomes other words that look drawn by the same hand.
//
// Chrome lettering (the select screen's mode banners, the special modes'
// plates: bright metal letters in a black edge and a soft shadow) is cut
// from the pictures themselves. A picture's letters are found by the word
// it shows (its letters' faces, eroded until they part into that many),
// the new word is set from them, and the black edge and shadow around it
// are drawn again as the original's are: alpha by distance from the faces,
// measured on the picture replaced. Letters no picture has are made from
// others: W from two V, Ż from Z and the dot of a Ü.
//
// Coloured lettering (a fire-coloured title) takes the replaced picture's
// colours by row and by depth inside a letter, and its glow by distance,
// over letter shapes from the chrome pictures.
//
// Upright sans lettering (the fight's cards and labels) is cut from the
// pictures in that lettering, in any language, and from the rank plates:
// each letter's face, set again in the size, weight and spacing of the
// picture replaced, its dark edge and glow drawn as that picture's.

#include "title/image.h"

#include <cstdint>
#include <map>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace cafe::title::lettering {

// ------------------------------------------------------------------ layouts

// A part of a texture.
struct Rect {
    uint32_t x = 0, y = 0, width = 0, height = 0;
};

// Where a shape of a 2D layout (a Lumen "LMB" file, big-endian: tags of
// {type, size in words, payload} from 0x40; F007 the atlases {id, name,
// width, height}; F022 a shape {id, 0, bounds, 0, graphics}, followed by
// its F024 graphics {atlas, fill, vertices, indices, then x y u v per
// vertex}) takes its picture from: its atlas (the number of the texture in
// the NTP3 file that goes with the layout) and the part of it its first
// graphic's texture coordinates span. By the shape's id; none if the file
// is not such a layout.
struct ShapePicture {
    uint32_t atlas = 0;
    uint32_t atlas_width = 0, atlas_height = 0;
    Rect rect;
};
std::optional<std::map<uint32_t, ShapePicture>> shape_pictures(const std::vector<uint8_t>& lmb);

// ------------------------------------------------------------------ letters

// A letter cut from a picture: its face and black edge (premultiplied
// RGBA, 0 to 1; nothing elsewhere), which of its pixels are its face, and
// the rows of the capitals' top and bottom of the picture it came from.
struct Glyph {
    uint32_t width = 0, height = 0;
    std::vector<float> rgba;
    std::vector<uint8_t> face;
    int top = 0, bottom = 0;
    int cap() const { return bottom - top; }
};

// The pixels of a chrome picture that are letters' faces: bright and opaque.
std::vector<uint8_t> chrome_faces(const Rgba& picture);

// The letters of a chrome picture showing `count` letters: each face
// pixel's letter, left to right from 1; 0 elsewhere. None when the faces do
// not part into that many.
std::optional<std::vector<uint16_t>> letters_of(const Rgba& picture, size_t count);

class Letters {
public:
    // Adds the letters of `picture`, which shows `text` (in capitals; its
    // spaces are not letters). False (nothing added) when they cannot be
    // told apart.
    bool add(const Rgba& picture, std::u32string_view text);
    // The letter as one whose capitals are `cap` pixels high has it (made
    // from the nearest in size); none if no picture has it. W and Ż are made
    // when no picture has them (Ż's dot `dot_stretch` times as wide).
    std::optional<Glyph> find(char32_t c, double cap, double dot_stretch = 1.0) const;
    bool has(char32_t c) const;
    size_t size() const { return glyphs_.size(); }

private:
    std::optional<Glyph> nearest(char32_t c, double cap) const;
    std::multimap<char32_t, Glyph> glyphs_;
};

// ------------------------------------------------------------------ words

enum class Align { kCentre, kLeft, kRight };

// How the new words were fitted: their letters' height and width, of the
// original's.
struct Fit {
    double scale = 1, condense = 1;
};

// `english` (a chrome picture) with `word` in its letters instead: as high
// as its capitals and on their baseline, condensed to fit (as far as
// `min_condense`, then smaller), aligned to where its letters were. None if
// a letter is missing or the picture has no letters.
std::optional<Rgba> chrome_word(const Rgba& english, std::u32string_view word, const Letters& letters, Align align,
                                Fit* fit = nullptr, double min_condense = 0.7);

// `english` (letters coloured by row, opaque, in a glow) with `word` in the
// shapes of the chrome letters, in its colours, `gap` apart (pixels of
// letters whose capitals are 22 high). None as chrome_word's.
std::optional<Rgba> coloured_word(const Rgba& english, std::u32string_view word, const Letters& letters,
                                  Fit* fit = nullptr, double min_condense = 0.64, double gap = 3.5);

// The words in two lines, as even as can be, no line ending in a word of one
// letter (Polish puts those on the next line). One line for one word.
std::vector<std::u32string> two_lines(std::u32string_view words);

// ------------------------------------------------------------------ upright sans

// Pictures of words in an upright sans (the fight's cards and labels): each
// letter's face bright inside a dark edge (kBright), or black on a lighter
// plate (kDark).
enum class Ink { kBright, kDark };

// How a picture's letters are set. Per line (top to bottom): the row under
// its letters' baseline and the rows of the top of its small letters and
// of its capitals (medians, in pixels; a line without small letters or
// capitals has the other's top in proportion), and the rows its faces span.
// The stems' width as a part of the small letters' height and of the
// capitals' (0: none seen); the room between the faces of two letters and
// of two words (0: none seen); how far the dark edge reaches past the faces.
struct SansLine {
    double baseline = 0, small_top = 0, capital_top = 0;
    int top = 0, bottom = 0;
    double small() const { return baseline - small_top; }
    double capital() const { return baseline - capital_top; }
};
struct SansSet {
    std::vector<SansLine> lines;
    double small_weight = 0, capital_weight = 0;
    double gap = 0, space = 0, edge = 0;
};

// A letter's face at a size: set pixels `k` to a pixel of the picture it is
// drawn for, rows top first; `baseline` the row under its baseline.
struct Inked {
    uint32_t width = 0, height = 0;
    std::vector<uint8_t> face;
    int baseline = 0;
};

// The set of `picture`, which shows `text` (in the case it shows it; its
// spaces part words, its lines part where the picture's do). None when its
// letters cannot be told apart.
std::optional<SansSet> sans_set(const Rgba& picture, std::u32string_view text, Ink ink);

class SansLetters {
public:
    // Adds the letters of `picture` showing `text` (as sans_set). Pictures
    // added first are drawn from first. False (nothing added) when they
    // cannot be told apart.
    bool add(const Rgba& picture, std::u32string_view text, Ink ink);
    // The letter `c` for line `line` of a picture set as `set`, `k` times
    // its size: scaled to the line's small letters or capitals, its stems
    // made as wide as the set's. Letters no picture has are made from
    // others: u from n and p from d turned round, l from the stem of h, d
    // from o and that stem, v from V (or from y above its baseline, or A
    // upside down without its bar), w and W from two v and V, y from v and
    // its right arm drawn on, s and z from S and Z. Letters cut from dark
    // ink (a plate's, rougher) are drawn only when no bright picture has
    // the letter and it cannot be made as a smaller capital. None if it
    // cannot be made.
    std::optional<Inked> draw(char32_t c, const SansSet& set, size_t line, int k) const;
    bool has(char32_t c) const;
    size_t size() const { return cuts_.size(); }
    // The room between words as a part of the small letters' height, of the
    // pictures added (0: none seen).
    double space() const;

private:
    struct Cut {
        Inked face;         // 4 times the picture's size
        double size = 0;    // its small letters' height (a small letter) or its capitals' (others), 4 times
        double weight = 0;  // its stems over that height
        bool small = false; // a small letter
        bool dark = false;  // cut from dark ink
    };
    // Cut from a bright picture.
    bool bright(char32_t c) const;
    std::optional<Inked> cut(char32_t c, const SansSet& set, size_t line, int k, bool as_small) const;
    std::optional<Inked> made(char32_t c, const SansSet& set, size_t line, int k) const;
    std::multimap<char32_t, Cut> cuts_;
    std::vector<double> spaces_;
};

// `english` (an upright sans picture showing `english_text`, as sans_set)
// with `lines` instead, each on an original line's baseline in the size and
// weight of its letters, as far apart as they are, in its colours, dark
// edge and glow; aligned to where its letters were, condensed to fit (as far
// as `min_condense`, then smaller). None if a letter cannot be drawn, the
// picture cannot be read or has fewer lines.
std::optional<Rgba> sans_lines(const Rgba& english, std::u32string_view english_text,
                               const std::vector<std::u32string>& lines, const SansLetters& letters, Align align,
                               Fit* fit = nullptr, double min_condense = 0.8);

// ------------------------------------------------------------------ texts

std::u32string utf32(std::string_view utf8);
// Latin letters (with those of Western European languages and Polish) in
// capitals; with only the first a capital.
std::u32string upper(std::u32string_view text);
std::u32string capitalised(std::u32string_view text);
// The letters of a text: its code points but spaces, line breaks and
// markup.
size_t letter_count(std::u32string_view text);

} // namespace cafe::title::lettering
