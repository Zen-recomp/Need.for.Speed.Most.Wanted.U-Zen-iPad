// A giant's or a small fighter's body in the fight. TTT2 sizes the bodies
// of its fighters by their select ids, for a man's size (Kuma, Panda and
// Ogre a little more); an added fighter gets its donor's. Tekken 8's
// Azazel, kept at his own size, has a skeleton 1.8 times a man's: the title
// places his spheres on his bones, 1.8 times as far apart, and leaves them a
// man's size, so his body has gaps an attack passes through, and his
// opponent stands in his claws.
//
// The title has a giant of its own: Mushroom Battle grows a fighter by the
// float at player +1652 (1 otherwise; sub_02C38B1C eases it). It makes the
// fighter's 14 hurt spheres (sub_03D6B9F4: the radii from his select id's
// row, times the size) and his 8 push spheres (sub_03A40400 pushes two
// fighters apart where r_a s_a + r_b s_b passes the spheres' distance) as
// big, and counts him 600 (size - 1) mm bigger in the distance between
// bodies (sub_03AD994C: the fighters' distance on the floor less both
// bodies' sizes, at least 0, for each two of the four players at player
// +1456 + 4 the other's number) that throws (requirements 3..9: their
// reach at least that distance), moves' distance requirements and the
// computer player go by. The same size also grows his model, which a giant
// added fighter already has, so the size itself is never set for him.
//
// An added fighter with a body scale S (character.ini `body`; configure())
// gets the rest of it: his hurt and push spheres S times as big (after
// sub_03D6B9F4 and sub_03D6B544, which roster.cpp has run with his donor's
// select id), and, to every fighter of a man's size, a body 600 (S - 1) mm
// bigger in the distance between bodies. His own moves (Tekken 8's, made
// for his size: his throws reach 2.5 m where a man's reach 1.6) keep the
// distance as the title counts a man's; between two giants, too.
//
// A small fighter (S < 1, as Mushroom Battle's shrinking mushroom makes
// one) gets the same with S below 1: his spheres S times as big, and every
// other fighter's distance to him counts his body 600 (1 - S) mm smaller
// (the title's own rule for a shrunk fighter): a man's throws and close
// moves need to be that much nearer, and the computer player walks in that
// far. His own moves (made for his size) keep the distance as the title
// counts a man's, but see a giant's grown body as everybody does. A giant's
// own moves see him as the title counts a man.
//
// A body's height can differ from its size (character.ini `body = S H`;
// H = S when left out): the title's hurt spheres are upright cylinders
// (sub_039C006C clips an attack line to the sphere's +12 above and below its
// centre, then tests its distance across the floor against the radius whose
// square is +16), and H scales only the +12: H below 1 leaves room over a
// short fighter's head while his radii keep every attack's reach on him (a
// smaller S shortens all of them). The title lowers a high attack towards a
// shorter fighter's head, but only so far.
//
// Tekken 3's Gon follows Tekken 3's rules instead (character.ini `small = 1`
// and `hurt`, no `body`). Tekken 3 tests a hit as the title does (an attack
// line against 14 upright cylinders, then the attack's level against the
// victim's state: a high only hits a state that takes highs, so never a
// crouching fighter), and has no rule of its own for Gon: he is small by his
// body alone. His 14 cylinders are bigger than a man's (`hurt`: each this
// many times the title's, radius and half height, the importer reads them
// from the player's Tekken 3), and its attack lines are kept with each move,
// at a man's heights, so no high comes down to a short fighter: its high
// punches and its standard throws all fly over his head as he stands. The
// title lowers a high towards a short fighter's head, and its high kicks run
// from the knee up, so on its own it hits him with them. `small` passes every
// high over a standing small fighter, as Tekken 3 does with its high punches
// and throws (its own high kicks, rising from the knee, can still catch his
// head close in): sub_03ADBD10 (r3 the attacker,
// r4 the victim) hits only when the attacker's hit level (+448) and the
// victim's state (+304) share a bit of the low three (bit 1: a high's; the
// victim's +891 = 2 adds bit 0 to the level), before it tests the lines; for
// a small fighter on his feet (state bit 1, none of 0x4404: airborne, down)
// a level whose low bits are only a high's is passed in without them for the
// call, so it misses him as it misses a crouching fighter. A high throw is a
// high; mids, lows and whatever takes him in the air hit as the cylinders
// let them.
//
// TTT2_TRACE_BODY=1 logs the first sizes and gaps; 2 also logs a fighter's
// tallest hurt cylinder and his gaps about every second.

#include "title/giant_body.h"

#include "title/roster.h"

#include "cafe/ppc_ops.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <array>
#include <map>
#include <set>

namespace cafe::title::giant_body {
namespace {

constexpr uint32_t kPlayers = 0x1087FB60;                            // the four players (their structs)
constexpr uint32_t kHurtSpheres = 2168, kHurtSphereSize = 24, kHurtSphereCount = 14; // +12 half height, +16 radius^2, +20 radius
constexpr uint32_t kPushSpheres = 2504, kPushSphereSize = 16, kPushSphereCount = 8;  // +12 radius
constexpr uint32_t kGaps = 1456;                                     // + 4 the other player's number: distance between bodies
constexpr float kSizeGrowth = 600;                                   // mm of body a Mushroom Battle size step adds (0x101CE02C)
constexpr float kSmallest = 0.25f, kLargest = 4;                     // the body scales configure() takes
constexpr int kTraceEvery = 60;                                      // TTT2_TRACE_BODY=2: calls between a fighter's lines

std::map<int, float> g_scales;  // by slot: the body's size (spheres' radii, push spheres, distances), when not 1
std::map<int, float> g_heights; // by slot: the hurt cylinders' heights' scale, when not the size
std::map<int, std::array<float, kHurtSphereCount>> g_hurt; // by slot: each hurt cylinder's own scale (`hurt`)
std::set<int> g_small;          // slots of small fighters (`small`): highs pass over them on their feet

constexpr uint32_t kHitLevel = 448;   // the attacker's: its move's hit level (low 3 bits: 2 a high's, 7 a mid's or a low's)
constexpr uint32_t kState = 304;      // the victim's: its move's state (bit 1 takes highs; 0x4404 airborne, down)
constexpr uint32_t kHighBits = 2, kLevelBits = 7, kOffFeet = 0x4404;

int trace() {
    static const int level = [] {
        const char* v = std::getenv("TTT2_TRACE_BODY");
        return v ? std::max(1, std::atoi(v)) : 0;
    }();
    return level;
}

float ldf(uint8_t* base, uint32_t at) {
    const uint32_t bits = ppc::ld32(base, at);
    float v;
    std::memcpy(&v, &bits, 4);
    return v;
}
void stf(uint8_t* base, uint32_t at, float v) {
    uint32_t bits;
    std::memcpy(&bits, &v, 4);
    ppc::st32(base, at, bits);
}

int g_traced = 0; // lines logged (TTT2_TRACE_BODY)

const char* kind(float scale, float height) { return scale >= 1 && height >= 1 ? "giant" : "small"; }

const std::array<float, kHurtSphereCount>* hurt_of(uint32_t player) {
    if (!player || g_hurt.empty()) return nullptr;
    const auto it = g_hurt.find(added_slot(player));
    return it == g_hurt.end() ? nullptr : &it->second;
}

bool small(uint32_t player) { return player && !g_small.empty() && g_small.count(added_slot(player)); }

float height_of(uint32_t player) {
    if (player && !g_heights.empty()) {
        const auto it = g_heights.find(added_slot(player));
        if (it != g_heights.end()) return it->second;
    }
    return scale_of(player);
}

// TTT2_TRACE_BODY=2: a fighter's tallest hurt cylinder (its top over his feet, the top's centre and half height and
// radius) about every kTraceEvery calls.
void trace_cylinders(uint8_t* base, uint32_t player, float s, float h) {
    static std::map<uint32_t, int> calls; // by player
    if (trace() < 2 || calls[player]++ % kTraceEvery) return;
    constexpr uint32_t kFloor = 72; // player +72: the floor's height under him (fight_camera.cpp kPlayerFloor)
    const float floor = ldf(base, player + kFloor);
    uint32_t tallest = 0;
    float top = -INFINITY;
    for (uint32_t i = 0; i < kHurtSphereCount; ++i) {
        const uint32_t at = player + kHurtSpheres + kHurtSphereSize * i;
        const float t = ldf(base, at + 4) + ldf(base, at + 12);
        if (std::isfinite(t) && t > top) top = t, tallest = i;
    }
    const uint32_t at = player + kHurtSpheres + kHurtSphereSize * tallest, head = player + kHurtSpheres + kHurtSphereSize * 8;
    std::fprintf(stderr,
                 "ttt2: %s body: player %08x x%.2f, height x%.2f: tallest hurt cylinder %u top %.0f mm over his floor "
                 "(centre %.0f, half height %.0f, radius %.0f); head (8) centre %.0f half height %.0f radius %.0f\n",
                 hurt_of(player) || small(player) ? "small" : kind(s, h), player, s, h, tallest, top - floor,
                 ldf(base, at + 4) - floor, ldf(base, at + 12),
                 std::sqrt(std::max(ldf(base, at + 16), 0.0f)), ldf(base, head + 4) - floor, ldf(base, head + 12),
                 std::sqrt(std::max(ldf(base, head + 16), 0.0f)));
}

} // namespace

void configure(int slot, float scale, float height) {
    if (!(height > 0)) height = scale;
    const bool taken = scale >= kSmallest && scale <= kLargest && height >= kSmallest && height <= kLargest;
    if (taken && scale != 1) g_scales[slot] = scale;
    else g_scales.erase(slot);
    if (taken && height != scale) g_heights[slot] = height;
    else g_heights.erase(slot);
    if (!taken || (scale > 1 && height == scale))
        std::fprintf(stderr, "ttt2: giant body: the added fighter %d is %.2f times a man's size\n", slot, scale);
    else
        std::fprintf(stderr,
                     "ttt2: %s body: the added fighter %d is %.2f times a man's size, %.2f times his height (hurt "
                     "cylinders x%.2f across, x%.2f tall; push spheres x%.2f; %+.0f mm of body in the distance "
                     "between bodies)\n",
                     kind(scale, height), slot, scale, height, scale, height, scale, kSizeGrowth * (scale - 1));
}

void configure_small(int slot) {
    g_small.insert(slot);
    std::fprintf(stderr, "ttt2: small body: the added fighter %d is small (Tekken 3): highs pass over him on his feet\n",
                 slot);
}

void configure_hurt(int slot, const float (&scales)[kHurtSphereCount]) {
    std::array<float, kHurtSphereCount> k{};
    for (uint32_t i = 0; i < kHurtSphereCount; ++i) {
        if (!(scales[i] >= kSmallest && scales[i] <= kLargest)) {
            std::fprintf(stderr, "ttt2: warning: hurt: the added fighter %d's cylinder %u scale %g is not %g..%g: "
                         "his cylinders stay the title's\n", slot, i, scales[i], kSmallest, kLargest);
            return;
        }
        k[i] = scales[i];
    }
    g_hurt[slot] = k;
    std::fprintf(stderr, "ttt2: small body: the added fighter %d's 14 hurt cylinders are their own sizes (head x%.2f, "
                 "hips x%.2f)\n", slot, k[8], k[12]);
}

float scale_of(uint32_t player) {
    if (!player || g_scales.empty()) return 1;
    const auto it = g_scales.find(added_slot(player));
    return it == g_scales.end() ? 1 : it->second;
}

void hurt_spheres_sized(uint8_t* base, uint32_t player) {
    const float s = scale_of(player), h = height_of(player);
    const auto* own = hurt_of(player);
    if (s == 1 && h == 1 && !own) {
        if (small(player)) trace_cylinders(base, player, s, h);
        return;
    }
    for (uint32_t i = 0; i < kHurtSphereCount; ++i) {
        const uint32_t at = player + kHurtSpheres + kHurtSphereSize * i;
        if (own) { // (each cylinder as a whole: half height, radius^2 and the quick test's extent)
            const float k = (*own)[i], r = ldf(base, at + 12) * h * k, outer = ldf(base, at + 20) * s * k;
            stf(base, at + 12, r);
            stf(base, at + 16, ldf(base, at + 16) * (s * k) * (s * k));
            stf(base, at + 20, std::max(outer, r));
            continue;
        }
        const float r = ldf(base, at + 12) * h, outer = ldf(base, at + 20) * s;
        stf(base, at + 12, r);
        stf(base, at + 20, h == s ? outer : std::max(outer, r)); // (+20 bounds the quick test on every axis)
        stf(base, at + 16, outer * outer);
    }
    if (trace() && g_traced < 8) {
        ++g_traced;
        if (own)
            std::fprintf(stderr, "ttt2: small body: hurt cylinders their own sizes (head %.0f, hips %.0f mm high)\n",
                         ldf(base, player + kHurtSpheres + kHurtSphereSize * 8 + 12),
                         ldf(base, player + kHurtSpheres + kHurtSphereSize * 12 + 12));
        else if (h == s)
            std::fprintf(stderr, "ttt2: %s body: hurt spheres x%.2f (head %.0f, hips %.0f mm)\n", kind(s, h), s,
                         ldf(base, player + kHurtSpheres + kHurtSphereSize * 8 + 12),
                         ldf(base, player + kHurtSpheres + kHurtSphereSize * 12 + 12));
        else
            std::fprintf(stderr, "ttt2: %s body: hurt cylinders x%.2f across, x%.2f tall (head %.0f, hips %.0f mm "
                         "high)\n", kind(s, h), s, h, ldf(base, player + kHurtSpheres + kHurtSphereSize * 8 + 12),
                         ldf(base, player + kHurtSpheres + kHurtSphereSize * 12 + 12));
    }
    trace_cylinders(base, player, s, h);
}

void push_spheres_sized(uint8_t* base, uint32_t player) {
    const float s = scale_of(player);
    if (s == 1) return;
    for (uint32_t i = 0; i < kPushSphereCount; ++i) {
        const uint32_t at = player + kPushSpheres + kPushSphereSize * i + 12;
        stf(base, at, ldf(base, at) * s);
    }
}

} // namespace cafe::title::giant_body

using namespace cafe;
using namespace cafe::title::giant_body;

// The distances between bodies (no arguments): every two of the four players.
PPC_FUNC(sub_03AD994C_orig);
PPC_FUNC(sub_03AD994C) {
    sub_03AD994C_orig(ctx, base);
    if (g_scales.empty()) return;
    uint32_t players[4];
    float scales[4];
    bool any = false;
    for (uint32_t i = 0; i < 4; ++i) {
        players[i] = ppc::ld32(base, kPlayers + 4 * i);
        scales[i] = scale_of(players[i]);
        any = any || scales[i] != 1;
    }
    if (!any) return;
    static int calls = 0; // (TTT2_TRACE_BODY=2)
    const bool every = trace() >= 2 && calls++ % kTraceEvery == 0;
    for (uint32_t i = 0; i < 4; ++i) {
        if (!players[i] || scales[i] > 1) continue; // (a giant's own moves count the distance as the title does)
        for (uint32_t j = 0; j < 4; ++j) {
            if (j == i || scales[j] == 1) continue; // (a small fighter's own moves too: only the other's body counts)
            const uint32_t at = players[i] + kGaps + 4 * j;
            const float gap = ldf(base, at), less = std::max(gap - kSizeGrowth * (scales[j] - 1), 0.0f);
            stf(base, at, less);
            if (trace() && ((g_traced < 16 && (++g_traced, true)) || every)) {
                if (scales[j] > 1)
                    std::fprintf(stderr, "ttt2: giant body: gap from player %u to the giant %u: %.0f -> %.0f\n", i, j, gap, less);
                else
                    std::fprintf(stderr, "ttt2: small body: gap from player %u to the small fighter %u: %.0f -> %.0f\n", i, j,
                                 gap, less);
            }
        }
    }
}

// One attacker's hit on one victim (r3 the attacker, r4 the victim): a high misses a small fighter on his feet (see
// the top of this file). The attacker's hit level goes in without its low bits for the call.
PPC_FUNC(sub_03ADBD10_orig);
PPC_FUNC(sub_03ADBD10) {
    const uint32_t attacker = ctx.r[3], victim = ctx.r[4];
    if (g_small.empty() || !attacker || !small(victim)) {
        sub_03ADBD10_orig(ctx, base);
        return;
    }
    const uint32_t level = ppc::ld32(base, attacker + kHitLevel), state = ppc::ld32(base, victim + kState);
    if ((level & kLevelBits) != kHighBits || !(state & kHighBits) || (state & kOffFeet)) {
        sub_03ADBD10_orig(ctx, base);
        return;
    }
    ppc::st32(base, attacker + kHitLevel, level & ~kLevelBits);
    sub_03ADBD10_orig(ctx, base);
    if (ppc::ld32(base, attacker + kHitLevel) == (level & ~kLevelBits)) ppc::st32(base, attacker + kHitLevel, level);
    static uint32_t last_level = 0, last_state = 0, lines = 0; // (TTT2_TRACE_BODY: each new level/state pair)
    if (trace() && lines < 200 && (level != last_level || state != last_state)) {
        ++lines, last_level = level, last_state = state;
        std::fprintf(stderr, "ttt2: small body: a high (level %08x) passes over the small fighter %08x on his feet "
                     "(state %08x, +891 %u)\n", level, victim, state, ppc::ld8(base, victim + 891));
    }
}
