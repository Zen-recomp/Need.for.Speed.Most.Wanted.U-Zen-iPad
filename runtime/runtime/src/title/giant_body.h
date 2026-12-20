#pragma once

// A giant's or a small fighter's body in the fight (Tekken 8's Azazel, kept
// at his own size: his skeleton 1.8 times a man's; Tekken 3's Gon, about a
// metre tall): an added fighter whose character.ini says `body = S` is S
// times as big as a man to the fight's bodies too, as Mushroom Battle makes a
// grown or a shrunk fighter, his model left as it is; `body = S H` makes him
// H times as tall to attacks. Tekken 3's Gon, about a metre tall, takes
// Tekken 3's rules instead: configure_small and configure_hurt. See
// giant_body.cpp.

#include <cstdint>

namespace cafe::title::giant_body {

// The added fighter `slot` has a body `scale` times a man's (1: as TTT2
// sizes its own fighters), `height` times as tall (0: `scale`).
void configure(int slot, float scale, float height = 0);

// Tekken 3's small fighter (Gon; character.ini `small = 1`): a high passes
// over the added fighter `slot` while he is on his feet, as every Tekken 3
// high punch and standard throw passes over Gon's head. See giant_body.cpp.
void configure_small(int slot);

// The added fighter `slot`'s 14 hurt cylinders each scales[i] times as big
// as the title's (radius and half height; character.ini `hurt`, 14 numbers:
// Tekken 3's for Gon, read by the importer from the player's game).
void configure_hurt(int slot, const float (&scales)[14]);

// A fighter's body scale (1 for anybody without one).
float scale_of(uint32_t player);

// After the title sized a fighter's 14 hurt spheres (sub_03D6B9F4) or its 8
// push spheres (sub_03D6B544): a giant's grow with him, a small fighter's
// shrink with him.
void hurt_spheres_sized(uint8_t* base, uint32_t player);
void push_spheres_sized(uint8_t* base, uint32_t player);

} // namespace cafe::title::giant_body
