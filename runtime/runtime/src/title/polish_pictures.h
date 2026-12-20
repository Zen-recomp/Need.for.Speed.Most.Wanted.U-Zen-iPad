#pragma once

// Polish in the title's pictures of words. The title has some of its words
// as pictures in each language's lettering: the mode banners of the select
// screen and of the players' entry screen, the fight's cards (a prize, a
// rank won or lost) and its labels (a promotion's chance, a demotion's
// risk), the special modes' plates (Tekken Ball's courses, Mushroom Battle's
// stages). Polish runs the title in English, so these show the English
// pictures; they get our Polish (the texts of the records they show, as
// put_polish leaves the English banks) in the English pictures' own
// lettering, drawn as the title starts from its pictures in every language
// (lettering.h): nothing of the game's is kept here.

#include "title/image.h"

#include <array>
#include <cstdint>
#include <functional>
#include <map>
#include <span>
#include <string>
#include <vector>

namespace cafe::title::polish_pictures {

// The entries of the title's archives the pictures are drawn from.
struct File {
    const char* archive;
    uint32_t hash;
};
std::span<const File> files();

using Files = std::map<uint32_t, std::vector<uint8_t>>; // by hash
using Texts = std::map<std::string, std::string>;       // by key

// A texture of a set (an NTP3 entry) the pictures are on.
struct Target {
    uint32_t set = 0, index = 0;
    bool operator<(const Target& o) const { return set != o.set ? set < o.set : index < o.index; }
    bool operator==(const Target& o) const = default;
};

// The textures the pictures are on as the English title has them: their
// size, GX2 surface format and the MD5 of level 0 as stored, so that their
// replacements are registered before any file is read (the drawing then
// reads them on a thread of its own).
struct Replaced {
    Target target;
    uint32_t width = 0, height = 0, format = 0;
    std::array<uint8_t, 16> md5{};
};
std::span<const Replaced> replaced();

struct Result {
    std::map<Target, Rgba> textures; // the targets with Polish pictures on them
    size_t drawn = 0, pictures = 0;
    std::vector<std::string> notes; // per picture: how it was fitted, or why it stays English
};

// The banks' texts by key as the title has them, of English and of the
// languages whose pictures lend letters; `polish`: the English banks' with
// our Polish.
struct Languages {
    Texts english, french, italian, german, spanish, polish;
};

// Draws on the textures of replaced() only, each only when it is as listed
// there (`md5` of its level 0; unchecked when empty).
using Md5 = std::function<std::array<uint8_t, 16>(std::span<const uint8_t>)>;
Result draw(const Files& files, const Languages& texts, const Md5& md5);

} // namespace cafe::title::polish_pictures
