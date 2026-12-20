#include "title/lettering.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <limits>
#include <numeric>

namespace cafe::title::lettering {

namespace {

// ------------------------------------------------------------------ planes

// One channel, or premultiplied RGBA (0 to 1), in rows.
struct Plane {
    uint32_t w = 0, h = 0, channels = 1;
    std::vector<float> v;
    Plane() = default;
    Plane(uint32_t width, uint32_t height, uint32_t n = 1)
        : w(width), h(height), channels(n), v(size_t{width} * height * n, 0.0f) {}
    float* at(uint32_t x, uint32_t y) { return &v[(size_t{y} * w + x) * channels]; }
    const float* at(uint32_t x, uint32_t y) const { return &v[(size_t{y} * w + x) * channels]; }
};

std::vector<uint8_t> as_mask(const Plane& p, float above) {
    std::vector<uint8_t> m(size_t{p.w} * p.h);
    for (size_t i = 0; i < m.size(); ++i) m[i] = p.v[i * p.channels] > above;
    return m;
}

Plane as_plane(const std::vector<uint8_t>& m, uint32_t w, uint32_t h) {
    Plane p(w, h);
    for (size_t i = 0; i < m.size(); ++i) p.v[i] = m[i] ? 1.0f : 0.0f;
    return p;
}

// How an axis is resampled: enlarged linearly or by Keys' cubic (a = -0.5),
// made smaller by the area each new pixel covers (kLinear) or by the cubic
// widened to the new pixel's size (kCubic).
enum class Filter { kLinear, kCubic, kArea };

struct Tap {
    uint32_t at;
    float weight;
};

double cubic(double x) {
    x = std::abs(x);
    constexpr double a = -0.5;
    if (x < 1) return ((a + 2) * x - (a + 3)) * x * x + 1;
    if (x < 2) return (((x - 5) * x + 8) * x - 4) * a;
    return 0;
}

std::vector<std::vector<Tap>> taps(uint32_t from, uint32_t to, Filter filter) {
    std::vector<std::vector<Tap>> out(to);
    const double scale = static_cast<double>(from) / to;
    for (uint32_t o = 0; o < to; ++o) {
        std::vector<Tap>& t = out[o];
        if (filter == Filter::kArea || (filter == Filter::kLinear && scale > 1)) {
            const double a = o * scale, b = (o + 1) * scale;
            for (auto i = static_cast<int64_t>(std::floor(a)); i < b && i < from; ++i) {
                const double w = std::min<double>(i + 1, b) - std::max<double>(i, a);
                if (w > 0) t.push_back({static_cast<uint32_t>(i), static_cast<float>(w)});
            }
        } else {
            const double centre = (o + 0.5) * scale, widen = std::max(1.0, scale);
            const double support = (filter == Filter::kCubic ? 2.0 : 1.0) * widen;
            for (auto i = static_cast<int64_t>(std::floor(centre - support)); i <= centre + support; ++i) {
                if (i < 0 || i >= from) continue;
                const double x = (i + 0.5 - centre) / widen;
                const double w = filter == Filter::kCubic ? cubic(x) : std::max(0.0, 1 - std::abs(x));
                if (w != 0) t.push_back({static_cast<uint32_t>(i), static_cast<float>(w)});
            }
        }
        double sum = 0;
        for (const Tap& tap : t) sum += tap.weight;
        if (sum != 0) {
            for (Tap& tap : t) tap.weight = static_cast<float>(tap.weight / sum);
        }
    }
    return out;
}

Plane resampled(const Plane& in, uint32_t w, uint32_t h, Filter filter) {
    const uint32_t n = in.channels;
    if (in.w == 0 || in.h == 0) return Plane(w, h, n);
    const auto across = taps(in.w, w, filter), down = taps(in.h, h, filter);
    Plane mid(w, in.h, n), out(w, h, n);
    for (uint32_t y = 0; y < in.h; ++y) {
        for (uint32_t x = 0; x < w; ++x) {
            float* o = mid.at(x, y);
            for (const Tap& t : across[x]) {
                const float* i = in.at(t.at, y);
                for (uint32_t c = 0; c < n; ++c) o[c] += t.weight * i[c];
            }
        }
    }
    for (uint32_t y = 0; y < h; ++y) {
        for (const Tap& t : down[y]) {
            for (uint32_t x = 0; x < w; ++x) {
                float* o = out.at(x, y);
                const float* i = mid.at(x, t.at);
                for (uint32_t c = 0; c < n; ++c) o[c] += t.weight * i[c];
            }
        }
    }
    return out;
}

// Gaussian blur (radius 4 sigma, edges mirrored).
Plane blurred(const Plane& in, double sigma) {
    const int r = static_cast<int>(4 * sigma + 0.5);
    std::vector<float> k(2 * r + 1);
    double sum = 0;
    for (int i = -r; i <= r; ++i) sum += k[i + r] = static_cast<float>(std::exp(-0.5 * i * i / (sigma * sigma)));
    for (float& v : k) v = static_cast<float>(v / sum);
    const auto mirror = [](int i, int n) {
        while (i < 0 || i >= n) i = i < 0 ? -i - 1 : 2 * n - i - 1;
        return i;
    };
    Plane mid(in.w, in.h), out(in.w, in.h);
    const int w = static_cast<int>(in.w), h = static_cast<int>(in.h);
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float s = 0;
            for (int i = -r; i <= r; ++i) s += k[i + r] * *in.at(mirror(x + i, w), y);
            *mid.at(x, y) = s;
        }
    }
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float s = 0;
            for (int i = -r; i <= r; ++i) s += k[i + r] * *mid.at(x, mirror(y + i, h));
            *out.at(x, y) = s;
        }
    }
    return out;
}

// ------------------------------------------------------------------ masks

// Eroded or dilated by the cross (a pixel and its four neighbours); outside
// the picture counts as unset.
std::vector<uint8_t> eroded(const std::vector<uint8_t>& m, uint32_t w, uint32_t h) {
    std::vector<uint8_t> out(m.size());
    for (uint32_t y = 1; y + 1 < h; ++y) {
        for (uint32_t x = 1; x + 1 < w; ++x) {
            const size_t i = size_t{y} * w + x;
            out[i] = m[i] && m[i - 1] && m[i + 1] && m[i - w] && m[i + w];
        }
    }
    return out;
}

std::vector<uint8_t> dilated(const std::vector<uint8_t>& m, uint32_t w, uint32_t h) {
    std::vector<uint8_t> out(m.size());
    for (uint32_t y = 0; y < h; ++y) {
        for (uint32_t x = 0; x < w; ++x) {
            const size_t i = size_t{y} * w + x;
            out[i] = m[i] || (x > 0 && m[i - 1]) || (x + 1 < w && m[i + 1]) || (y > 0 && m[i - w]) ||
                     (y + 1 < h && m[i + w]);
        }
    }
    return out;
}

struct Part {
    size_t size = 0;
    double sum_x = 0;
};

// Connected parts of the mask (eight neighbours, or four): each set
// pixel's part in `label`, from 1.
std::vector<Part> parts(const std::vector<uint8_t>& m, uint32_t w, uint32_t h, std::vector<uint32_t>& label,
                        bool diagonal) {
    label.assign(m.size(), 0);
    std::vector<Part> out;
    std::vector<size_t> stack;
    for (size_t start = 0; start < m.size(); ++start) {
        if (!m[start] || label[start]) continue;
        out.push_back({});
        const auto id = static_cast<uint32_t>(out.size());
        label[start] = id;
        stack.push_back(start);
        while (!stack.empty()) {
            const size_t i = stack.back();
            stack.pop_back();
            const auto x = static_cast<int64_t>(i % w), y = static_cast<int64_t>(i / w);
            ++out.back().size;
            out.back().sum_x += static_cast<double>(x);
            for (int dy = -1; dy <= 1; ++dy) {
                for (int dx = -1; dx <= 1; ++dx) {
                    if ((dx == 0 && dy == 0) || (!diagonal && dx != 0 && dy != 0)) continue;
                    const int64_t nx = x + dx, ny = y + dy;
                    if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
                    const size_t j = static_cast<size_t>(ny) * w + static_cast<size_t>(nx);
                    if (m[j] && !label[j]) {
                        label[j] = id;
                        stack.push_back(j);
                    }
                }
            }
        }
    }
    return out;
}

std::vector<uint8_t> inverted(const std::vector<uint8_t>& m) {
    std::vector<uint8_t> out(m.size());
    for (size_t i = 0; i < m.size(); ++i) out[i] = !m[i];
    return out;
}

// The middle of the values (of an even count, the lower whole number of the
// two middle ones' mean).
int median(std::vector<int> v) {
    std::sort(v.begin(), v.end());
    const size_t n = v.size();
    if (n == 0) return 0;
    return n % 2 ? v[n / 2] : static_cast<int>(std::floor((v[n / 2 - 1] + v[n / 2]) / 2.0));
}

float median(std::vector<float>& v) {
    const size_t n = v.size();
    std::nth_element(v.begin(), v.begin() + static_cast<ptrdiff_t>(n / 2), v.end());
    const float upper = v[n / 2];
    if (n % 2) return upper;
    return (upper + *std::max_element(v.begin(), v.begin() + static_cast<ptrdiff_t>(n / 2))) / 2;
}

// The value `p` percent along the sorted values, interpolated, whole.
int percentile(std::vector<int> v, double p) {
    std::sort(v.begin(), v.end());
    if (v.empty()) return 0;
    const double at = p / 100 * static_cast<double>(v.size() - 1);
    const auto lo = static_cast<size_t>(at);
    const double frac = at - static_cast<double>(lo);
    const double value = lo + 1 < v.size() ? v[lo] + frac * (v[lo + 1] - v[lo]) : v[lo];
    return static_cast<int>(value);
}

// ------------------------------------------------------------------ glyphs

Glyph blank_glyph(uint32_t w, uint32_t h) {
    Glyph g;
    g.width = w;
    g.height = h;
    g.rgba.assign(size_t{w} * h * 4, 0.0f);
    g.face.assign(size_t{w} * h, 0);
    return g;
}

Plane rgba_plane(const Glyph& g) {
    Plane p;
    p.w = g.width;
    p.h = g.height;
    p.channels = 4;
    p.v = g.rgba;
    return p;
}

Glyph scaled(const Glyph& g, double f) {
    const auto w = static_cast<uint32_t>(std::max<long>(1, std::lround(g.width * f)));
    const auto h = static_cast<uint32_t>(std::max<long>(1, std::lround(g.height * f)));
    Glyph out;
    out.width = w;
    out.height = h;
    out.rgba = resampled(rgba_plane(g), w, h, Filter::kLinear).v;
    out.face = as_mask(resampled(as_plane(g.face, g.width, g.height), w, h, Filter::kLinear), 0.5f);
    out.top = static_cast<int>(std::lround(g.top * f));
    out.bottom = static_cast<int>(std::lround(g.bottom * f));
    return out;
}

// The brightness of a premultiplied pixel's colour.
float brightness(const float* p) { return p[3] > 0 ? std::max({p[0], p[1], p[2]}) / p[3] : 0.0f; }

// `src` onto `dst` at (x, y): where it has something brighter than what is
// there, or where nothing is.
void paste(Glyph& dst, const Glyph& src, int x, int y) {
    for (uint32_t sy = 0; sy < src.height; ++sy) {
        const int64_t dy = y + static_cast<int64_t>(sy);
        if (dy < 0 || dy >= dst.height) continue;
        for (uint32_t sx = 0; sx < src.width; ++sx) {
            const int64_t dx = x + static_cast<int64_t>(sx);
            if (dx < 0 || dx >= dst.width) continue;
            const size_t si = size_t{sy} * src.width + sx, di = static_cast<size_t>(dy) * dst.width + dx;
            const float* s = &src.rgba[si * 4];
            float* d = &dst.rgba[di * 4];
            if (s[3] > 0 && (d[3] == 0 || brightness(s) >= brightness(d))) std::copy(s, s + 4, d);
            dst.face[di] |= src.face[si];
        }
    }
}

// `b` after `a`, over `overlap` of its width (W from two V).
Glyph joined(const Glyph& a, const Glyph& b, double overlap) {
    const int dx = static_cast<int>(std::lround(a.width - overlap * b.width));
    Glyph g = blank_glyph(static_cast<uint32_t>(dx) + b.width, std::max(a.height, b.height));
    paste(g, a, 0, 0);
    paste(g, b, dx, 0);
    g.top = a.top;
    g.bottom = a.bottom;
    return g;
}

bool is_space(char32_t c) { return c == U' ' || c == U'\n' || c == U'\r' || c == U'\t' || c == 0x3000; }
bool is_markup(char32_t c) { return c < 0x20 || (c >= 0xE000 && c <= 0xF8FF) || c >= 0xFFF0; }

// ------------------------------------------------------------------ words

// `word` set from the letters (capitals `cap` high): letters `gap` apart
// where they come closest, words `space`; its capitals' top and bottom rows
// (the letters' most common height).
std::optional<Glyph> composed(const Letters& letters, std::u32string_view word, double cap, double gap, double space,
                              double dot_stretch) {
    struct Item {
        Glyph g;
        bool starts_word;
    };
    std::vector<Item> items;
    bool after_space = false;
    for (const char32_t c : word) {
        if (is_space(c)) {
            after_space = !items.empty();
            continue;
        }
        auto g = letters.find(c, cap, dot_stretch);
        if (!g) return std::nullopt;
        items.push_back({std::move(*g), after_space});
        after_space = false;
    }
    if (items.empty()) return std::nullopt;
    int above = 0, below = 0;
    double width = 20;
    std::vector<int> caps;
    for (const Item& it : items) {
        above = std::max(above, it.g.top);
        below = std::max(below, static_cast<int>(it.g.height) - it.g.top);
        width += it.g.width + std::ceil(gap) + 2 + (it.starts_word ? std::ceil(space) + 2 : 0);
        caps.push_back(it.g.cap());
    }
    Glyph out = blank_glyph(static_cast<uint32_t>(width), static_cast<uint32_t>(above + below));
    std::vector<int> right(out.height, -1); // per row: the rightmost face so far
    bool first = true;
    for (const Item& it : items) {
        const Glyph& g = it.g;
        const int oy = above - g.top;
        int x = 0;
        if (!first) {
            const double need = it.starts_word ? space : gap;
            for (uint32_t y = 0; y < g.height; ++y) {
                int left = -1;
                for (uint32_t c = 0; c < g.width && left < 0; ++c) {
                    if (g.face[size_t{y} * g.width + c]) left = static_cast<int>(c);
                }
                if (left >= 0 && right[oy + y] >= 0) {
                    x = std::max(x, static_cast<int>(std::ceil(right[oy + y] + 1 + need - left)));
                }
            }
        }
        first = false;
        paste(out, g, x, oy);
        for (uint32_t y = 0; y < g.height; ++y) {
            for (int c = static_cast<int>(g.width) - 1; c >= 0; --c) {
                if (g.face[size_t{y} * g.width + c]) {
                    right[oy + y] = std::max(right[oy + y], x + c);
                    break;
                }
            }
        }
    }
    const int last = *std::max_element(right.begin(), right.end());
    if (last < 0) return std::nullopt;
    Glyph cut = blank_glyph(static_cast<uint32_t>(last + 1), out.height);
    paste(cut, out, 0, 0);
    cut.top = above;
    cut.bottom = above + median(caps);
    return cut;
}

// Alpha and colour (not premultiplied) of the outside of the faces by
// distance from them, in half pixels.
struct Ring {
    float alpha = 0;
    std::array<float, 3> colour{};
};
constexpr int kRings = 40;

std::vector<Ring> rings(const Rgba& picture, const std::vector<uint8_t>& face) {
    const std::vector<float> d = distance(face, picture.width, picture.height);
    std::vector<double> alpha(kRings), weight(kRings), count(kRings);
    std::vector<std::array<double, 3>> colour(kRings);
    for (size_t i = 0; i < face.size(); ++i) {
        if (face[i]) continue;
        const long b = std::lround(d[i] * 2);
        if (b < 0 || b >= kRings) continue;
        const uint8_t* p = &picture.pixels[i * 4];
        const double a = p[3] / 255.0;
        alpha[b] += a;
        count[b] += 1;
        for (int c = 0; c < 3; ++c) colour[b][c] += a * p[c] / 255.0;
        weight[b] += a;
    }
    std::vector<Ring> out(kRings);
    for (int b = 0; b < kRings; ++b) {
        if (count[b] == 0) {
            if (b > 0) out[b] = out[b - 1];
            continue;
        }
        out[b].alpha = static_cast<float>(alpha[b] / count[b]);
        for (int c = 0; c < 3; ++c) out[b].colour[c] = static_cast<float>(colour[b][c] / std::max(weight[b], 1e-6));
    }
    return out;
}

// How far the glow reaches, whole pixels and one more.
int reach_of(const std::vector<Ring>& rings) {
    double reach = 4;
    for (int b = kRings - 1; b >= 0; --b) {
        if (rings[b].alpha > 0.03f) {
            reach = b * 0.5;
            break;
        }
    }
    return static_cast<int>(std::ceil(reach)) + 1;
}

Rgba to_rgba(const Plane& premultiplied) {
    Rgba out = blank(premultiplied.w, premultiplied.h);
    for (size_t i = 0; i < size_t{out.width} * out.height; ++i) {
        const float* p = &premultiplied.v[i * 4];
        uint8_t* o = &out.pixels[i * 4];
        const float a = std::clamp(p[3], 0.0f, 1.0f);
        o[3] = static_cast<uint8_t>(std::lround(a * 255));
        for (int c = 0; c < 3; ++c) {
            o[c] = a > 0 ? static_cast<uint8_t>(std::lround(std::clamp(p[c] / a, 0.0f, 1.0f) * 255)) : 0;
        }
    }
    return out;
}

// Where a new word of `width` pixels starts in a picture `picture_width`
// wide whose letters spanned `x0` to `x1`, `margin` from its edges.
int placed(Align align, double width, int x0, int x1, int picture_width, int margin, double centre_offset = 0) {
    long x = 0;
    switch (align) {
    case Align::kCentre: x = std::lround((x0 + x1) / 2.0 - width / 2 + centre_offset); break;
    case Align::kLeft: x = x0; break;
    case Align::kRight: x = std::lround(x1 + 1 - width); break;
    }
    const auto w = static_cast<long>(std::lround(width));
    if (w <= picture_width - 2 * margin)
        return static_cast<int>(std::max<long>(margin, std::min<long>(picture_width - margin - w, x)));
    return static_cast<int>(std::floor((picture_width - w) / 2.0));
}

// ------------------------------------------------------------------ colours

constexpr int kDepths = 8; // depths inside a letter, half pixels; the last: deeper

struct Colours {
    uint32_t height = 0;
    std::vector<std::array<float, 3>> inside; // by row, then depth
    std::vector<Ring> outside;
    int top = 0, bottom = 0; // the rows with faces
};

int depth_of(float inside_distance) {
    return std::clamp(static_cast<int>(inside_distance * 2) - 1, 0, kDepths - 1);
}

Colours colours_of(const Rgba& picture, const std::vector<uint8_t>& face) {
    const uint32_t w = picture.width, h = picture.height;
    const std::vector<float> din = distance(inverted(face), w, h);
    Colours out;
    out.height = h;
    out.inside.assign(size_t{h} * kDepths, {});
    std::vector<uint8_t> have(size_t{h} * kDepths);
    std::vector<std::array<std::vector<float>, 3>> samples(kDepths);
    for (uint32_t y = 0; y < h; ++y) {
        for (auto& s : samples) {
            for (auto& c : s) c.clear();
        }
        for (uint32_t x = 0; x < w; ++x) {
            const size_t i = size_t{y} * w + x;
            if (!face[i]) continue;
            const int b = depth_of(din[i]);
            for (int c = 0; c < 3; ++c) samples[b][c].push_back(picture.pixels[i * 4 + c] / 255.0f);
        }
        for (int b = 0; b < kDepths; ++b) {
            if (samples[b][0].empty()) continue;
            for (int c = 0; c < 3; ++c) out.inside[size_t{y} * kDepths + b][c] = median(samples[b][c]);
            have[size_t{y} * kDepths + b] = 1;
        }
    }
    // a depth a row lacks: the row's nearest; a row without faces: the nearest row's
    std::vector<int> rows;
    for (uint32_t y = 0; y < h; ++y) {
        std::vector<int> depths;
        for (int b = 0; b < kDepths; ++b) {
            if (have[size_t{y} * kDepths + b]) depths.push_back(b);
        }
        if (depths.empty()) continue;
        rows.push_back(static_cast<int>(y));
        for (int b = 0; b < kDepths; ++b) {
            if (have[size_t{y} * kDepths + b]) continue;
            // a row near that has it (an edge row has only shallow depths; ours may have deeper there)
            int near = -1;
            for (int dy = 1; dy <= 3 && near < 0; ++dy) {
                for (const int r : {static_cast<int>(y) - dy, static_cast<int>(y) + dy}) {
                    if (near < 0 && r >= 0 && r < static_cast<int>(h) && have[size_t(r) * kDepths + b]) near = r;
                }
            }
            if (near >= 0) {
                out.inside[size_t{y} * kDepths + b] = out.inside[size_t(near) * kDepths + b];
                continue;
            }
            int best = depths[0];
            for (const int d : depths) {
                if (std::abs(d - b) < std::abs(best - b)) best = d;
            }
            out.inside[size_t{y} * kDepths + b] = out.inside[size_t{y} * kDepths + best];
        }
    }
    if (!rows.empty()) {
        for (uint32_t y = 0; y < h; ++y) {
            if (std::binary_search(rows.begin(), rows.end(), static_cast<int>(y))) continue;
            int best = rows[0];
            for (const int r : rows) {
                if (std::abs(r - static_cast<int>(y)) < std::abs(best - static_cast<int>(y))) best = r;
            }
            std::copy_n(&out.inside[size_t(best) * kDepths], kDepths, &out.inside[size_t{y} * kDepths]);
        }
        out.top = rows.front();
        out.bottom = rows.back();
    }
    out.outside = rings(picture, face);
    return out;
}

// The picture of a coverage map (0 to 1) in the colours: each pixel the
// colours of row `row_of` at its depth.
Rgba painted(const Colours& colours, const Plane& coverage, const std::vector<int>& row_of) {
    const uint32_t w = coverage.w, h = coverage.h;
    const std::vector<uint8_t> face = as_mask(coverage, 0.5f);
    const std::vector<float> din = distance(inverted(face), w, h), dout = distance(face, w, h);
    Plane out(w, h, 4);
    for (size_t i = 0; i < face.size(); ++i) {
        const int row = std::clamp(row_of[i], 0, static_cast<int>(colours.height) - 1);
        const auto& fc = colours.inside[size_t(row) * kDepths + depth_of(din[i])];
        const long ob = std::clamp<long>(std::lround(dout[i] * 2), 0, kRings - 1);
        const Ring& ring = colours.outside[ob];
        const float fa = face[i] ? 1.0f : std::clamp(coverage.v[i], 0.0f, 1.0f);
        float* o = &out.v[i * 4];
        for (int c = 0; c < 3; ++c) o[c] = fc[c] * fa + ring.colour[c] * ring.alpha * (1 - fa);
        o[3] = fa + ring.alpha * (1 - fa);
    }
    return to_rgba(out);
}

std::vector<uint8_t> opaque(const Rgba& picture) {
    std::vector<uint8_t> m(size_t{picture.width} * picture.height);
    for (size_t i = 0; i < m.size(); ++i) m[i] = picture.pixels[i * 4 + 3] >= 250;
    return m;
}

// The bands of rows with faces.
std::vector<std::pair<int, int>> line_rows(const std::vector<uint8_t>& face, uint32_t w, uint32_t h) {
    std::vector<std::pair<int, int>> out;
    int start = -1;
    for (uint32_t y = 0; y <= h; ++y) {
        const bool any = y < h && std::any_of(face.begin() + static_cast<ptrdiff_t>(size_t{y} * w),
                                              face.begin() + static_cast<ptrdiff_t>(size_t{y + 1} * w),
                                              [](uint8_t v) { return v != 0; });
        if (any && start < 0) start = static_cast<int>(y);
        if (!any && start >= 0) {
            out.emplace_back(start, static_cast<int>(y) - 1);
            start = -1;
        }
    }
    return out;
}

} // namespace

// ------------------------------------------------------------------ layouts

std::optional<std::map<uint32_t, ShapePicture>> shape_pictures(const std::vector<uint8_t>& lmb) {
    if (lmb.size() < 0x48 || std::memcmp(lmb.data(), "LMB", 4) != 0) return std::nullopt;
    const auto be32 = [&](size_t at) {
        return uint32_t{lmb[at]} << 24 | uint32_t{lmb[at + 1]} << 16 | uint32_t{lmb[at + 2]} << 8 | lmb[at + 3];
    };
    const auto bef = [&](size_t at) {
        const uint32_t u = be32(at);
        float f;
        std::memcpy(&f, &u, 4);
        return f;
    };
    std::map<uint32_t, std::pair<float, float>> atlases;
    std::map<uint32_t, ShapePicture> out;
    std::optional<uint32_t> shape; // the shape whose first graphic comes next
    for (size_t at = 0x40; at + 8 <= lmb.size();) {
        const uint32_t type = be32(at), size = be32(at + 4) * 4;
        const size_t payload = at + 8;
        if (payload + size > lmb.size()) return std::nullopt;
        if (type == 0xFF00) return out;
        if (type == 0xF007 && size >= 4) {
            const uint32_t n = be32(payload);
            if (4 + size_t{n} * 16 > size) return std::nullopt;
            for (uint32_t i = 0; i < n; ++i) {
                const size_t r = payload + 4 + size_t{i} * 16;
                atlases[be32(r)] = {bef(r + 8), bef(r + 12)};
            }
        } else if (type == 0xF022 && size >= 20) {
            shape = be32(payload);
        } else if (type == 0xF024 && shape && size >= 12) {
            const uint32_t atlas = be32(payload), vertices = be32(payload + 4) & 0xFFFF;
            const auto found = atlases.find(atlas);
            if (found == atlases.end() || vertices == 0 || 12 + size_t{vertices} * 16 > size) return std::nullopt;
            float u0 = 1e9f, v0 = 1e9f, u1 = -1e9f, v1 = -1e9f;
            for (uint32_t i = 0; i < vertices; ++i) {
                const size_t v = payload + 12 + size_t{i} * 16;
                u0 = std::min(u0, bef(v + 8));
                u1 = std::max(u1, bef(v + 8));
                v0 = std::min(v0, bef(v + 12));
                v1 = std::max(v1, bef(v + 12));
            }
            const auto [aw, ah] = found->second;
            ShapePicture p;
            p.atlas = atlas;
            p.atlas_width = static_cast<uint32_t>(std::lround(aw));
            p.atlas_height = static_cast<uint32_t>(std::lround(ah));
            const long x0 = std::lround(u0 * aw), y0 = std::lround(v0 * ah), x1 = std::lround(u1 * aw),
                       y1 = std::lround(v1 * ah);
            if (x0 < 0 || y0 < 0 || x1 <= x0 || y1 <= y0 || x1 > aw + 0.5 || y1 > ah + 0.5) return std::nullopt;
            p.rect = {static_cast<uint32_t>(x0), static_cast<uint32_t>(y0), static_cast<uint32_t>(x1 - x0),
                      static_cast<uint32_t>(y1 - y0)};
            out[*shape] = p;
            shape.reset();
        }
        at = payload + size;
    }
    return std::nullopt;
}

// ------------------------------------------------------------------ letters

std::vector<uint8_t> chrome_faces(const Rgba& picture) {
    std::vector<uint8_t> m(size_t{picture.width} * picture.height);
    for (size_t i = 0; i < m.size(); ++i) {
        const uint8_t* p = &picture.pixels[i * 4];
        m[i] = std::max({p[0], p[1], p[2]}) > 24 && p[3] > 128;
    }
    return m;
}

std::optional<std::vector<uint16_t>> letters_of(const Rgba& picture, size_t count) {
    const uint32_t w = picture.width, h = picture.height;
    if (count == 0 || count > 0xFFFF) return std::nullopt;
    const std::vector<uint8_t> face = chrome_faces(picture);
    std::vector<uint8_t> core = face;
    // The faces touch, the cores (eroded deep enough) do not.
    for (int k = 1; k <= 3; ++k) {
        core = eroded(core, w, h);
        std::vector<uint32_t> label;
        const std::vector<Part> found = parts(core, w, h, label, true);
        std::vector<uint32_t> kept;
        for (uint32_t i = 0; i < found.size(); ++i) {
            if (found[i].size >= 20) kept.push_back(i);
        }
        if (kept.size() != count) continue;
        std::stable_sort(kept.begin(), kept.end(), [&](uint32_t a, uint32_t b) {
            return found[a].sum_x / found[a].size < found[b].sum_x / found[b].size;
        });
        // each face pixel: the letter of the nearest core
        std::vector<std::vector<float>> near;
        for (const uint32_t part : kept) {
            std::vector<uint8_t> set(label.size());
            for (size_t i = 0; i < label.size(); ++i) set[i] = label[i] == part + 1;
            near.push_back(distance(set, w, h));
        }
        std::vector<uint16_t> out(face.size());
        for (size_t i = 0; i < face.size(); ++i) {
            if (!face[i]) continue;
            size_t best = 0;
            for (size_t r = 1; r < near.size(); ++r) {
                if (near[r][i] < near[best][i]) best = r;
            }
            out[i] = static_cast<uint16_t>(best + 1);
        }
        return out;
    }
    return std::nullopt;
}

bool Letters::add(const Rgba& picture, std::u32string_view text) {
    std::u32string chars;
    for (const char32_t c : text) {
        if (is_markup(c)) return false;
        if (!is_space(c)) chars += c;
    }
    const auto label = letters_of(picture, chars.size());
    if (!label) return false;
    const uint32_t w = picture.width, h = picture.height;
    std::vector<int> tops, bottoms;
    for (size_t i = 0; i < chars.size(); ++i) {
        int top = -1, bottom = -1;
        for (uint32_t y = 0; y < h; ++y) {
            for (uint32_t x = 0; x < w; ++x) {
                if ((*label)[size_t{y} * w + x] != i + 1) continue;
                if (top < 0) top = static_cast<int>(y);
                bottom = static_cast<int>(y);
                break;
            }
        }
        tops.push_back(top);
        bottoms.push_back(bottom);
    }
    const int top = median(tops), bottom = median(bottoms);
    for (size_t i = 0; i < chars.size(); ++i) {
        std::vector<uint8_t> mine(label->size());
        for (size_t p = 0; p < mine.size(); ++p) mine[p] = (*label)[p] == i + 1;
        // its face and the edge pixel around it that is no other letter's
        std::vector<uint8_t> cut = dilated(mine, w, h);
        uint32_t x0 = w, y0 = h, x1 = 0, y1 = 0;
        for (size_t p = 0; p < cut.size(); ++p) {
            cut[p] = cut[p] && picture.pixels[p * 4 + 3] > 128 && ((*label)[p] == 0 || mine[p]);
            if (!cut[p]) continue;
            const auto x = static_cast<uint32_t>(p % w), y = static_cast<uint32_t>(p / w);
            x0 = std::min(x0, x);
            x1 = std::max(x1, x);
            y0 = std::min(y0, y);
            y1 = std::max(y1, y);
        }
        if (x0 > x1) return false;
        Glyph g = blank_glyph(x1 - x0 + 1, y1 - y0 + 1);
        for (uint32_t y = y0; y <= y1; ++y) {
            for (uint32_t x = x0; x <= x1; ++x) {
                const size_t p = size_t{y} * w + x, o = size_t{y - y0} * g.width + (x - x0);
                g.face[o] = mine[p];
                if (!cut[p]) continue;
                const uint8_t* s = &picture.pixels[p * 4];
                const float a = s[3] / 255.0f;
                for (int c = 0; c < 3; ++c) g.rgba[o * 4 + c] = s[c] / 255.0f * a;
                g.rgba[o * 4 + 3] = a;
            }
        }
        g.top = top - static_cast<int>(y0);
        g.bottom = bottom - static_cast<int>(y0);
        glyphs_.emplace(chars[i], std::move(g));
    }
    return true;
}

bool Letters::has(char32_t c) const { return glyphs_.count(c) != 0; }

std::optional<Glyph> Letters::nearest(char32_t c, double cap) const {
    const auto [begin, end] = glyphs_.equal_range(c);
    const Glyph* best = nullptr;
    for (auto it = begin; it != end; ++it) {
        if (!best || std::abs(it->second.cap() - cap) < std::abs(best->cap() - cap)) best = &it->second;
    }
    if (!best) return std::nullopt;
    const double f = cap / std::max(1, best->cap());
    return std::abs(f - 1) < 0.02 ? *best : scaled(*best, f);
}

std::optional<Glyph> Letters::find(char32_t c, double cap, double dot_stretch) const {
    if (has(c)) return nearest(c, cap);
    if (c == U'W') {
        const auto v = nearest(U'V', cap);
        if (!v) return std::nullopt;
        return joined(*v, *v, 0.55);
    }
    if (c != U'Ż') return std::nullopt;
    // Z with the left dot of a Ü over its top bar
    const auto z = nearest(U'Z', cap), u = nearest(U'Ü', cap);
    if (!z || !u || u->top < 2) return std::nullopt;
    std::vector<uint8_t> dots(u->face.size());
    for (size_t i = 0; i < size_t(u->top - 1) * u->width && i < dots.size(); ++i) dots[i] = u->face[i];
    std::vector<uint32_t> label;
    const std::vector<Part> found = parts(dots, u->width, u->height, label, false);
    if (found.empty()) return std::nullopt;
    uint32_t left = 0;
    for (uint32_t i = 1; i < found.size(); ++i) {
        if (found[i].sum_x / found[i].size < found[left].sum_x / found[left].size) left = i;
    }
    uint32_t x0 = u->width, y0 = u->height, x1 = 0, y1 = 0;
    for (size_t i = 0; i < label.size(); ++i) {
        if (label[i] != left + 1) continue;
        const auto x = static_cast<uint32_t>(i % u->width), y = static_cast<uint32_t>(i / u->width);
        x0 = std::min(x0, x);
        x1 = std::max(x1, x);
        y0 = std::min(y0, y);
        y1 = std::max(y1, y);
    }
    Glyph dot = blank_glyph(x1 - x0 + 1, y1 - y0 + 1);
    for (uint32_t y = 0; y < dot.height; ++y) {
        for (uint32_t x = 0; x < dot.width; ++x) {
            dot.face[size_t{y} * dot.width + x] = label[size_t{y + y0} * u->width + x + x0] == left + 1;
        }
    }
    const std::vector<uint8_t> around = dilated(dot.face, dot.width, dot.height);
    for (uint32_t y = 0; y < dot.height; ++y) {
        for (uint32_t x = 0; x < dot.width; ++x) {
            if (!around[size_t{y} * dot.width + x]) continue;
            std::copy_n(&u->rgba[(size_t{y + y0} * u->width + x + x0) * 4], 4, &dot.rgba[(size_t{y} * dot.width + x) * 4]);
        }
    }
    if (dot_stretch != 1.0) { // the dot keeps its width when the word is condensed
        const auto w = static_cast<uint32_t>(std::max<long>(1, std::lround(dot.width * dot_stretch)));
        Glyph wide;
        wide.width = w;
        wide.height = dot.height;
        wide.rgba = resampled(rgba_plane(dot), w, dot.height, Filter::kLinear).v;
        wide.face = as_mask(resampled(as_plane(dot.face, dot.width, dot.height), w, dot.height, Filter::kLinear), 0.5f);
        dot = std::move(wide);
    }
    const int gap = u->top - 1 - static_cast<int>(y1); // rows between the dot and the capitals' top
    const int oy = static_cast<int>(dot.height) + gap;
    Glyph g = blank_glyph(z->width, z->height + static_cast<uint32_t>(oy));
    paste(g, *z, 0, oy);
    int c0 = -1, c1 = -1;
    for (int y = z->top; y < z->top + 3 && y < static_cast<int>(z->height); ++y) {
        for (uint32_t x = 0; x < z->width; ++x) {
            if (y < 0 || !z->face[size_t(y) * z->width + x]) continue;
            if (c0 < 0 || static_cast<int>(x) < c0) c0 = static_cast<int>(x);
            c1 = std::max(c1, static_cast<int>(x));
        }
    }
    const double centre = c0 < 0 ? z->width / 2.0 : (c0 + c1) / 2.0;
    int x = static_cast<int>(std::lround(centre - dot.width / 2.0 + 2));
    x = std::max(0, std::min(static_cast<int>(g.width) - static_cast<int>(dot.width), x));
    for (uint32_t y = 0; y < dot.height; ++y) {
        for (uint32_t dx = 0; dx < dot.width; ++dx) {
            const size_t s = size_t{y} * dot.width + dx, d = size_t{y} * g.width + static_cast<uint32_t>(x) + dx;
            if (static_cast<uint32_t>(x) + dx >= g.width) continue;
            if (dot.face[s] || dot.rgba[s * 4 + 3] > 0) std::copy_n(&dot.rgba[s * 4], 4, &g.rgba[d * 4]);
            g.face[d] |= dot.face[s];
        }
    }
    g.top = z->top + oy;
    g.bottom = z->bottom + oy;
    return g;
}

// ------------------------------------------------------------------ words

std::optional<Rgba> chrome_word(const Rgba& english, std::u32string_view word, const Letters& letters, Align align,
                                Fit* fit, double min_condense) {
    const uint32_t W = english.width, H = english.height;
    const std::vector<uint8_t> face = chrome_faces(english);
    std::vector<int> ys;
    int tx0 = static_cast<int>(W), tx1 = -1;
    for (size_t i = 0; i < face.size(); ++i) {
        if (!face[i]) continue;
        ys.push_back(static_cast<int>(i / W));
        tx0 = std::min(tx0, static_cast<int>(i % W));
        tx1 = std::max(tx1, static_cast<int>(i % W));
    }
    if (ys.empty()) return std::nullopt;
    const int ttop = percentile(ys, 1), tbot = percentile(ys, 99);
    const double cap = tbot - ttop;
    if (cap < 4) return std::nullopt;
    const std::vector<Ring> outside = rings(english, face);
    // letters as far apart as the original's, words too; the edge and shadow reach 7 pixels
    const double gap = 2 * cap / 22, space = 18 * cap / 22;
    constexpr int kReach = 7;
    const double room = static_cast<double>(W) - 2 * kReach;
    double condense = 1, s = 1;
    std::optional<Glyph> set;
    for (int round = 0; round < 4; ++round) {
        set = composed(letters, word, cap, gap / condense, space, 1 / condense);
        if (!set) return std::nullopt;
        s = (tbot - ttop) / static_cast<double>(std::max(1, set->cap()));
        // a letter above the capitals (Ż's dot) that would not fit: all smaller
        if (set->top * s > ttop - 2) s = std::min(s, (tbot - 2) / static_cast<double>(std::max(1, set->bottom)));
        double c = std::min(1.0, room / (set->width * s));
        if (c < min_condense) {
            s *= c / min_condense;
            c = min_condense;
        }
        if (std::abs(c - condense) < 0.005) {
            condense = c;
            break;
        }
        condense = round == 3 ? std::min(condense, c) : c;
    }
    const auto w = static_cast<uint32_t>(std::max<long>(1, std::lround(set->width * s * condense)));
    const auto h = static_cast<uint32_t>(std::max<long>(1, std::lround(set->height * s)));
    const Plane pm = resampled(rgba_plane(*set), w, h, Filter::kLinear);
    const std::vector<uint8_t> m =
        as_mask(resampled(as_plane(set->face, set->width, set->height), w, h, Filter::kLinear), 0.5f);
    const int oy = static_cast<int>(std::lround(tbot - set->bottom * s));
    const int ox = placed(align, w, tx0, tx1, static_cast<int>(W), kReach);
    Plane faces(W, H, 4);
    std::vector<uint8_t> mask(size_t{W} * H);
    for (uint32_t y = 0; y < h; ++y) {
        const int64_t ty = oy + static_cast<int64_t>(y);
        if (ty < 0 || ty >= H) continue;
        for (uint32_t x = 0; x < w; ++x) {
            const int64_t tx = ox + static_cast<int64_t>(x);
            if (tx < 0 || tx >= W) continue;
            const size_t t = static_cast<size_t>(ty) * W + static_cast<size_t>(tx);
            mask[t] = m[size_t{y} * w + x];
            std::copy_n(pm.at(x, y), 4, &faces.v[t * 4]);
        }
    }
    // the edge and shadow: by distance from the faces, as the original's; the faces over them
    const std::vector<float> d = distance(mask, W, H);
    Plane out(W, H, 4);
    for (size_t i = 0; i < mask.size(); ++i) {
        const Ring& ring = outside[std::clamp<long>(std::lround(d[i] * 2), 0, kRings - 1)];
        const float a = mask[i] ? 1.0f : ring.alpha;
        const float* f = &faces.v[i * 4];
        float* o = &out.v[i * 4];
        const float under = 1 - std::clamp(f[3], 0.0f, 1.0f);
        for (int c = 0; c < 3; ++c) o[c] = f[c] + ring.colour[c] * a * under;
        o[3] = f[3] + a * under;
    }
    if (fit) *fit = {s, condense};
    return to_rgba(out);
}

std::optional<Rgba> coloured_word(const Rgba& english, std::u32string_view word, const Letters& letters, Fit* fit,
                                  double min_condense, double gap) {
    const uint32_t W = english.width, H = english.height;
    const std::vector<uint8_t> face = opaque(english);
    int tx0 = static_cast<int>(W), tx1 = -1;
    for (size_t i = 0; i < face.size(); ++i) {
        if (!face[i]) continue;
        tx0 = std::min(tx0, static_cast<int>(i % W));
        tx1 = std::max(tx1, static_cast<int>(i % W));
    }
    if (tx1 < 0) return std::nullopt;
    const Colours colours = colours_of(english, face);
    const int ttop = colours.top, tbot = colours.bottom, reach = reach_of(colours.outside);
    // the chrome letters' shapes at their own size (capitals 22 high), then enlarged
    constexpr double kCap = 22, kSpace = 18;
    const double room = static_cast<double>(W) - 2 * reach;
    double condense = 1, s = 1;
    std::optional<Glyph> set;
    for (int round = 0; round < 4; ++round) {
        set = composed(letters, word, kCap, gap / condense, kSpace, 1);
        if (!set) return std::nullopt;
        s = (tbot - ttop) / static_cast<double>(std::max(1, set->cap()));
        double c = std::min(1.0, room / (set->width * s));
        if (c < min_condense) {
            s *= c / min_condense;
            c = min_condense;
        }
        if (std::abs(c - condense) < 0.005) {
            condense = c;
            break;
        }
        condense = c;
    }
    const auto w = static_cast<uint32_t>(std::max<long>(1, std::lround(set->width * s * condense)));
    const auto h = static_cast<uint32_t>(std::max<long>(1, std::lround(set->height * s)));
    // smooth edges: the faces blurred, enlarged, made crisp again
    const Plane up = resampled(blurred(as_plane(set->face, set->width, set->height), 0.6), w, h, Filter::kCubic);
    const int oy = static_cast<int>(std::lround(tbot - set->bottom * s));
    const int ox = placed(Align::kCentre, w, tx0, tx1, static_cast<int>(W), reach);
    Plane coverage(W, H);
    for (uint32_t y = 0; y < h; ++y) {
        const int64_t ty = oy + static_cast<int64_t>(y);
        if (ty < 0 || ty >= H) continue;
        for (uint32_t x = 0; x < w; ++x) {
            const int64_t tx = ox + static_cast<int64_t>(x);
            if (tx < 0 || tx >= W) continue;
            *coverage.at(static_cast<uint32_t>(tx), static_cast<uint32_t>(ty)) =
                std::clamp((*up.at(x, y) - 0.5f) * 2.2f + 0.5f, 0.0f, 1.0f);
        }
    }
    // the original's rows of colour over ours: our capitals' top to bottom onto its
    const double our_top = oy + set->top * s, our_bottom = oy + set->bottom * s;
    std::vector<int> row_of(size_t{W} * H);
    for (uint32_t y = 0; y < H; ++y) {
        const auto row = static_cast<int>(
            std::lround(ttop + (y - our_top) * (tbot - ttop) / std::max(1e-6, our_bottom - our_top)));
        std::fill_n(row_of.begin() + static_cast<ptrdiff_t>(size_t{y} * W), W, row);
    }
    if (fit) *fit = {s * set->cap() / std::max(1, tbot - ttop), condense};
    return painted(colours, coverage, row_of);
}

std::vector<std::u32string> two_lines(std::u32string_view words) {
    std::vector<std::u32string> list;
    std::u32string word;
    for (const char32_t c : words) {
        if (is_space(c)) {
            if (!word.empty()) list.push_back(std::move(word));
            word.clear();
        } else {
            word += c;
        }
    }
    if (!word.empty()) list.push_back(std::move(word));
    if (list.size() < 2) return list;
    const auto join = [&](size_t from, size_t to) {
        std::u32string line;
        for (size_t i = from; i < to; ++i) line += (i > from ? U" " : U"") + list[i];
        return line;
    };
    size_t best = 0;
    size_t best_longest = 0;
    for (size_t split = 1; split < list.size(); ++split) {
        if (list[split - 1].size() == 1) continue; // a line does not end in a word of one letter
        const size_t longest = std::max(join(0, split).size(), join(split, list.size()).size());
        if (best == 0 || longest < best_longest) {
            best = split;
            best_longest = longest;
        }
    }
    if (best == 0) return {join(0, list.size())};
    return {join(0, best), join(best, list.size())};
}

// ------------------------------------------------------------------ texts

std::u32string utf32(std::string_view utf8) {
    std::u32string out;
    for (size_t i = 0; i < utf8.size();) {
        const auto b = static_cast<uint8_t>(utf8[i]);
        const int n = b < 0x80 ? 1 : b >= 0xF0 ? 4 : b >= 0xE0 ? 3 : b >= 0xC0 ? 2 : 1;
        char32_t c = n == 1 ? b : b & (0x3F >> (n - 1));
        for (int k = 1; k < n && i + k < utf8.size(); ++k) c = c << 6 | (static_cast<uint8_t>(utf8[i + k]) & 0x3F);
        out += c;
        i += n;
    }
    return out;
}

namespace {

// Latin-1 and Latin Extended-A small letters <-> capitals.
char32_t to_upper(char32_t c) {
    if ((c >= U'a' && c <= U'z') || (c >= 0xE0 && c <= 0xFE && c != 0xF7)) return c - 0x20;
    if ((c >= 0x100 && c <= 0x137) || (c >= 0x14A && c <= 0x177)) return c & ~char32_t{1};
    if ((c >= 0x139 && c <= 0x148) || (c >= 0x179 && c <= 0x17E)) return c % 2 == 0 ? c - 1 : c;
    return c;
}

char32_t to_lower(char32_t c) {
    if ((c >= U'A' && c <= U'Z') || (c >= 0xC0 && c <= 0xDE && c != 0xD7)) return c + 0x20;
    if ((c >= 0x100 && c <= 0x137) || (c >= 0x14A && c <= 0x177)) return c | 1;
    if ((c >= 0x139 && c <= 0x148) || (c >= 0x179 && c <= 0x17E)) return c % 2 == 1 ? c + 1 : c;
    return c;
}

} // namespace

std::u32string upper(std::u32string_view text) {
    std::u32string out(text);
    for (char32_t& c : out) c = to_upper(c);
    return out;
}

std::u32string capitalised(std::u32string_view text) {
    std::u32string out(text);
    bool first = true;
    for (char32_t& c : out) {
        const char32_t up = to_upper(c), low = to_lower(c);
        const bool letter = up != low;
        c = first && letter ? up : low;
        if (letter) first = false;
    }
    return out;
}

size_t letter_count(std::u32string_view text) {
    return static_cast<size_t>(
        std::count_if(text.begin(), text.end(), [](char32_t c) { return !is_space(c) && !is_markup(c); }));
}

// ------------------------------------------------------------------ upright sans

namespace {

// Letters are cut, measured and made at four times their pictures' size.
constexpr int kFine = 4;

bool is_small(char32_t c) { return to_upper(c) != c; }
// Small letters no taller than an x, capitals with nothing over them.
bool is_x_high(char32_t c) { return std::u32string_view(U"acemnorsuvwxz").find(c) != std::u32string_view::npos; }
bool is_plain_capital(char32_t c) { return c >= U'A' && c <= U'Z'; }
bool descends(char32_t c) { return std::u32string_view(U"gjpqy,;").find(c) != std::u32string_view::npos; }

// How much of each pixel is a letter's face.
std::vector<float> face_cover(const Rgba& p, Ink ink) {
    std::vector<float> out(size_t{p.width} * p.height);
    for (size_t i = 0; i < out.size(); ++i) {
        const uint8_t* q = &p.pixels[i * 4];
        const float m = static_cast<float>(std::max({q[0], q[1], q[2]})) * (q[3] / 255.0f);
        out[i] = ink == Ink::kBright ? std::clamp((m - 150) / 80, 0.0f, 1.0f)
                                     : (q[3] > 200 ? std::clamp((90 - m) / 60, 0.0f, 1.0f) : 0.0f);
    }
    return out;
}

Inked blank_inked(uint32_t w, uint32_t h, int baseline) {
    Inked out;
    out.width = w;
    out.height = h;
    out.face.assign(size_t{w} * h, 0);
    out.baseline = baseline;
    return out;
}

// Its faces' columns (first, last) in rows [from, to); -1 when none.
std::pair<int, int> ink_columns(const Inked& g, int from = 0, int to = -1) {
    if (to < 0) to = static_cast<int>(g.height);
    int c0 = -1, c1 = -1;
    for (int y = std::max(0, from); y < std::min(to, static_cast<int>(g.height)); ++y) {
        for (uint32_t x = 0; x < g.width; ++x) {
            if (!g.face[size_t(y) * g.width + x]) continue;
            if (c0 < 0 || static_cast<int>(x) < c0) c0 = static_cast<int>(x);
            c1 = std::max(c1, static_cast<int>(x));
        }
    }
    return {c0, c1};
}

// Rows of faces: first and the one under the last; -1 when none.
std::pair<int, int> ink_rows(const Inked& g) {
    int r0 = -1, r1 = -1;
    for (uint32_t y = 0; y < g.height; ++y) {
        for (uint32_t x = 0; x < g.width; ++x) {
            if (!g.face[size_t{y} * g.width + x]) continue;
            if (r0 < 0) r0 = static_cast<int>(y);
            r1 = static_cast<int>(y) + 1;
            break;
        }
    }
    return {r0, r1};
}

// Cut to its faces' columns.
Inked trimmed(const Inked& g) {
    const auto [c0, c1] = ink_columns(g);
    if (c0 < 0) return g;
    Inked out = blank_inked(static_cast<uint32_t>(c1 - c0 + 1), g.height, g.baseline);
    for (uint32_t y = 0; y < g.height; ++y) {
        std::copy_n(&g.face[size_t{y} * g.width + static_cast<size_t>(c0)], out.width,
                    &out.face[size_t{y} * out.width]);
    }
    return out;
}

// Grown (positive) or thinned (negative) by `by` pixels all round, with
// room around it for growing.
Inked weighted(const Inked& g, double by) {
    const int pad = by > 0 ? static_cast<int>(std::ceil(by)) + 1 : 0;
    Inked out = blank_inked(g.width + 2 * pad, g.height + 2 * pad, g.baseline + pad);
    for (uint32_t y = 0; y < g.height; ++y) {
        std::copy_n(&g.face[size_t{y} * g.width], g.width, &out.face[(size_t{y} + pad) * out.width + pad]);
    }
    if (std::abs(by) < 0.25) return out;
    if (by > 0) {
        const std::vector<float> d = distance(out.face, out.width, out.height);
        for (size_t i = 0; i < d.size(); ++i) out.face[i] = d[i] <= by;
    } else {
        const std::vector<float> d = distance(inverted(out.face), out.width, out.height);
        for (size_t i = 0; i < d.size(); ++i) out.face[i] = out.face[i] && d[i] > -by;
    }
    return out;
}

// Resized to `w` x `h`; the baseline with it.
Inked resized(const Inked& g, uint32_t w, uint32_t h) {
    Inked out = blank_inked(std::max(1u, w), std::max(1u, h), 0);
    out.face = as_mask(resampled(as_plane(g.face, g.width, g.height), out.width, out.height, Filter::kLinear), 0.5f);
    out.baseline = static_cast<int>(std::lround(g.baseline * static_cast<double>(out.height) / g.height));
    return out;
}

// Turned round (upside down and back to front) within a band of `band` rows
// above its baseline: n into u, d into p.
Inked turned(const Inked& g, int band) {
    Inked out = blank_inked(g.width, g.height, static_cast<int>(g.height) - g.baseline + band);
    for (size_t i = 0; i < g.face.size(); ++i) out.face[g.face.size() - 1 - i] = g.face[i];
    return out;
}

// The stem of a letter with an ascender (h, k, b, d): its columns above the
// small letters' height.
std::optional<Inked> stem_of(const Inked& g, int small) {
    const int above = g.baseline - small - std::max(1, small / 6);
    const auto [c0, c1] = ink_columns(g, 0, above);
    if (c0 < 0) return std::nullopt;
    Inked out = blank_inked(static_cast<uint32_t>(c1 - c0 + 1), g.height, g.baseline);
    for (uint32_t y = 0; y < g.height; ++y) {
        std::copy_n(&g.face[size_t{y} * g.width + static_cast<size_t>(c0)], out.width,
                    &out.face[size_t{y} * out.width]);
    }
    return out;
}

// `b` over `a` (their baselines on one row), `b`'s first column at `a`'s
// column `dx`.
Inked overlaid(const Inked& a, const Inked& b, int dx) {
    const int above = std::max(a.baseline, b.baseline);
    const int below = std::max(static_cast<int>(a.height) - a.baseline, static_cast<int>(b.height) - b.baseline);
    const int left = std::min(0, dx);
    const int right = std::max(static_cast<int>(a.width), dx + static_cast<int>(b.width));
    Inked out = blank_inked(static_cast<uint32_t>(right - left), static_cast<uint32_t>(above + below), above);
    const auto put_in = [&](const Inked& g, int x0) {
        const int y0 = above - g.baseline;
        for (uint32_t y = 0; y < g.height; ++y) {
            for (uint32_t x = 0; x < g.width; ++x) {
                if (g.face[size_t{y} * g.width + x]) {
                    out.face[(size_t(y0) + y) * out.width + static_cast<size_t>(x0 - left) + x] = 1;
                }
            }
        }
    };
    put_in(a, 0);
    put_in(b, dx);
    return out;
}

// The runs of faces in a row: [first, last] each.
std::vector<std::pair<int, int>> runs(const Inked& g, int y) {
    std::vector<std::pair<int, int>> out;
    for (int x = 0; x < static_cast<int>(g.width); ++x) {
        if (!g.face[size_t(y) * g.width + x]) continue;
        if (!out.empty() && out.back().second == x - 1) {
            out.back().second = x;
        } else {
            out.emplace_back(x, x);
        }
    }
    return out;
}

// An A upside down without its bar: a V. The rows of one run between rows
// of two (the bar) take the legs drawn on from the rows next to them.
Inked unbarred(const Inked& g) {
    Inked out = g;
    const auto [r0, r1] = ink_rows(g);
    std::vector<std::vector<std::pair<int, int>>> row(g.height);
    for (int y = std::max(0, r0); y < r1; ++y) row[y] = runs(g, y);
    for (int y = std::max(0, r0); y < r1; ++y) {
        if (row[y].size() != 1) continue;
        int up = y - 1, down = y + 1;
        while (up >= r0 && row[up].size() == 1) --up;
        while (down < r1 && row[down].size() == 1) ++down;
        if (up < r0 || down >= r1 || row[up].size() != 2 || row[down].size() != 2) continue;
        const double t = static_cast<double>(y - up) / (down - up);
        std::fill_n(&out.face[size_t(y) * g.width], g.width, 0);
        for (int leg = 0; leg < 2; ++leg) {
            const auto lerp = [&](int a, int b) { return static_cast<int>(std::lround(a + t * (b - a))); };
            const int a = lerp(row[up][leg].first, row[down][leg].first);
            const int b = lerp(row[up][leg].second, row[down][leg].second);
            for (int x = std::max(0, a); x <= std::min(b, static_cast<int>(g.width) - 1); ++x) {
                out.face[size_t(y) * g.width + x] = 1;
            }
        }
    }
    return out;
}

// Two of a V side by side, as narrow as a W's halves: the second's left arm
// rising where the first's right arm does.
Inked doubled(const Inked& v, double stem) {
    constexpr double kHalf = 0.81; // a W's half of a V's width
    Inked half = trimmed(resized(v, static_cast<uint32_t>(std::lround(v.width * kHalf)), v.height));
    half = weighted(half, (1 - kHalf) * stem / 2);
    half.baseline = std::min(half.baseline, static_cast<int>(half.height));
    const auto [r0, r1] = ink_rows(half);
    if (r0 < 0) return half;
    // the right arm's top: its first row's last run
    int dx = static_cast<int>(half.width) / 2;
    for (int y = r0; y < std::min(r1, r0 + 3); ++y) {
        const auto r = runs(half, y);
        if (r.size() >= 2) {
            dx = r.back().first - r.front().first;
            break;
        }
    }
    return trimmed(overlaid(half, half, dx));
}

// A v with its right arm drawn on below the baseline to `depth`: a y.
Inked tailed(const Inked& v, int small, int depth) {
    // the right arm's edges, fitted on the rows where both arms are apart
    std::vector<double> ys, lefts, rights;
    for (int y = v.baseline - small * 3 / 4; y < v.baseline - small / 5; ++y) {
        if (y < 0) continue;
        const auto r = runs(v, y);
        if (r.size() < 2) continue;
        ys.push_back(y);
        lefts.push_back(r.back().first);
        rights.push_back(r.back().second);
    }
    Inked out = blank_inked(v.width, static_cast<uint32_t>(v.baseline + depth), v.baseline);
    for (uint32_t y = 0; y < std::min<uint32_t>(v.height, static_cast<uint32_t>(v.baseline)); ++y) {
        std::copy_n(&v.face[size_t{y} * v.width], v.width, &out.face[size_t{y} * out.width]);
    }
    if (ys.size() < 2) return out;
    const auto fit = [&](const std::vector<double>& x) {
        const double n = static_cast<double>(ys.size());
        const double my = std::accumulate(ys.begin(), ys.end(), 0.0) / n;
        const double mx = std::accumulate(x.begin(), x.end(), 0.0) / n;
        double sxy = 0, syy = 0;
        for (size_t i = 0; i < ys.size(); ++i) {
            sxy += (ys[i] - my) * (x[i] - mx);
            syy += (ys[i] - my) * (ys[i] - my);
        }
        const double slope = syy > 0 ? sxy / syy : 0;
        return std::pair{mx - slope * my, slope};
    };
    const auto [la, ls] = fit(lefts);
    const auto [ra, rs] = fit(rights);
    // drawn on, it may reach past the left edge: all moves right
    const double lowest = la + ls * (out.height - 1);
    const int shift = lowest < 0 ? static_cast<int>(std::ceil(-lowest)) : 0;
    Inked wide = blank_inked(out.width + static_cast<uint32_t>(shift), out.height, out.baseline);
    for (uint32_t y = 0; y < out.height; ++y) {
        std::copy_n(&out.face[size_t{y} * out.width], out.width, &wide.face[size_t{y} * wide.width + shift]);
    }
    for (int y = v.baseline - small / 4; y < static_cast<int>(wide.height); ++y) {
        if (y < 0) continue;
        const long a = std::lround(la + ls * y) + shift, b = std::lround(ra + rs * y) + shift;
        for (long x = std::max(0L, a); x <= std::min<long>(b, wide.width - 1); ++x) {
            wide.face[size_t(y) * wide.width + static_cast<size_t>(x)] = 1;
        }
    }
    return trimmed(wide);
}

// The letters of a picture told apart by the text it shows.
struct Cutting {
    std::u32string letters;          // the text's letters, in reading order
    std::vector<size_t> line;        // each letter's line
    std::vector<bool> word_start;    // each letter: the first of a word after another
    std::vector<Inked> face;         // each letter, kFine times the picture's size
    std::vector<int> x, y;           // each letter's face's place in the picture, kFine times its size
    SansSet set;
};

// The middle of values (none: 0).
double middle(std::vector<double> v) {
    if (v.empty()) return 0;
    std::sort(v.begin(), v.end());
    const size_t n = v.size();
    return n % 2 ? v[n / 2] : (v[n / 2 - 1] + v[n / 2]) / 2;
}

// The widths of a face's strokes: twice the distance to its outside along
// its ridges (where it is farthest across or down), pixels.
void stroke_widths(const Inked& g, std::vector<double>& out, double per) {
    const uint32_t w = g.width + 2, h = g.height + 2;
    std::vector<uint8_t> outside(size_t{w} * h, 1);
    for (uint32_t y = 0; y < g.height; ++y) {
        for (uint32_t x = 0; x < g.width; ++x) outside[(size_t{y} + 1) * w + x + 1] = !g.face[size_t{y} * g.width + x];
    }
    const std::vector<float> d = distance(outside, w, h);
    for (uint32_t y = 1; y + 1 < h; ++y) {
        for (uint32_t x = 1; x + 1 < w; ++x) {
            const size_t i = size_t{y} * w + x;
            if (outside[i]) continue;
            const bool across = d[i] >= d[i - 1] && d[i] >= d[i + 1];
            const bool down = d[i] >= d[i - w] && d[i] >= d[i + w];
            if (across || down) out.push_back((2.0 * d[i] - 1) * per);
        }
    }
}

// The cores of `count` letters whose faces cover a picture as `cover` does,
// each pixel's from 1 (0: none). The faces (as much face as some levels of
// cover) eroded until they part into that many big parts (a dot, a speck
// left out); failing that, letters that touch parted: the widest part for
// its height cut at its column thinnest between thicker ones.
std::optional<std::vector<uint32_t>> letter_cores(const std::vector<float>& cover, uint32_t w, uint32_t h,
                                                  size_t count) {
    const auto at_least = [&](float level) {
        std::vector<uint8_t> m(cover.size());
        for (size_t i = 0; i < m.size(); ++i) m[i] = cover[i] >= level;
        return m;
    };
    // the big parts of a mask, from 1; how many
    const auto big = [&](const std::vector<uint8_t>& m, std::vector<uint32_t>& out) {
        std::vector<uint32_t> label;
        const std::vector<Part> found = parts(m, w, h, label, true);
        std::vector<double> sizes;
        for (const Part& p : found) sizes.push_back(static_cast<double>(p.size));
        const double least = std::max(3.0, middle(sizes) / 4);
        std::vector<uint32_t> id(found.size() + 1, 0);
        uint32_t n = 0;
        for (size_t i = 0; i < found.size(); ++i) {
            if (static_cast<double>(found[i].size) >= least) id[i + 1] = ++n;
        }
        out.assign(m.size(), 0);
        for (size_t i = 0; i < m.size(); ++i) out[i] = id[label[i]];
        return size_t{n};
    };
    std::vector<uint32_t> cores;
    for (int depth = 0; depth <= 4; ++depth) {
        for (const float level : {0.5f, 0.75f, 0.9f}) {
            std::vector<uint8_t> m = at_least(level);
            for (int d = 0; d < depth; ++d) m = eroded(m, w, h);
            if (big(m, cores) == count) return cores;
        }
    }
    for (const float level : {0.9f, 0.75f, 0.5f}) {
        size_t n = big(at_least(level), cores);
        while (n > 0 && n < count) {
            std::vector<int> x0(n, static_cast<int>(w)), x1(n, -1), y0(n, static_cast<int>(h)), y1(n, -1);
            for (size_t i = 0; i < cores.size(); ++i) {
                if (!cores[i]) continue;
                const size_t k = cores[i] - 1;
                const auto x = static_cast<int>(i % w), y = static_cast<int>(i / w);
                x0[k] = std::min(x0[k], x);
                x1[k] = std::max(x1[k], x);
                y0[k] = std::min(y0[k], y);
                y1[k] = std::max(y1[k], y);
            }
            size_t widest = 0;
            double ratio = 0;
            std::vector<double> widths;
            for (size_t k = 0; k < n; ++k) {
                widths.push_back(x1[k] - x0[k] + 1);
                const double r = static_cast<double>(x1[k] - x0[k] + 1) / (y1[k] - y0[k] + 1);
                if (r > ratio) {
                    ratio = r;
                    widest = k;
                }
            }
            const int cw = x1[widest] - x0[widest] + 1;
            if (cw < 1.7 * middle(widths)) break; // as wide as one letter: not two that touch
            std::vector<int> column(static_cast<size_t>(cw));
            for (size_t i = 0; i < cores.size(); ++i) {
                if (cores[i] == widest + 1) ++column[static_cast<size_t>(static_cast<int>(i % w) - x0[widest])];
            }
            int cut = -1, best = 0;
            for (int x = std::max(2, cw / 5); x < std::min(cw - 2, cw - cw / 5); ++x) {
                const auto c = [&](int at) { return column[static_cast<size_t>(at)]; };
                const int contrast = std::min(std::max(c(x - 2), c(x - 1)), std::max(c(x + 1), c(x + 2))) - c(x);
                if (cut < 0 || contrast > best) {
                    cut = x;
                    best = contrast;
                }
            }
            if (cut < 0 || best <= 0) break;
            for (size_t i = 0; i < cores.size(); ++i) {
                if (cores[i] != widest + 1) continue;
                const int x = static_cast<int>(i % w) - x0[widest];
                if (x == cut) cores[i] = 0;
                if (x > cut) cores[i] = static_cast<uint32_t>(n + 1);
            }
            ++n;
        }
        if (n == count) return cores;
    }
    return std::nullopt;
}

// The colour of the dark edge round a picture's bright faces, by row: the
// middle of its opaque pixels with nothing of a face (a row without: the
// nearest row's). None if it has no edge.
std::vector<std::array<float, 3>> edge_colours(const Rgba& picture, const std::vector<uint8_t>& opaque_) {
    const uint32_t w = picture.width, h = picture.height;
    const std::vector<float> cover = face_cover(picture, Ink::kBright);
    std::vector<std::array<float, 3>> out(h);
    std::vector<int> rows;
    for (uint32_t y = 0; y < h; ++y) {
        std::array<std::vector<float>, 3> samples;
        for (uint32_t x = 0; x < w; ++x) {
            const size_t i = size_t{y} * w + x;
            if (cover[i] > 0 || !opaque_[i]) continue;
            for (int c = 0; c < 3; ++c) samples[c].push_back(picture.pixels[i * 4 + c] / 255.0f);
        }
        if (samples[0].empty()) continue;
        for (int c = 0; c < 3; ++c) out[y][c] = median(samples[c]);
        rows.push_back(static_cast<int>(y));
    }
    if (rows.empty()) return {};
    for (uint32_t y = 0; y < h; ++y) {
        int best = rows[0];
        for (const int r : rows) {
            if (std::abs(r - static_cast<int>(y)) < std::abs(best - static_cast<int>(y))) best = r;
        }
        out[y] = out[static_cast<size_t>(best)];
    }
    return out;
}

// The picture of faces and their dark edge (coverages, 0 to 1): the faces in
// the colours of row `row_of` at their depth, the edge in its row's colour
// (none: the faces' outermost), the glow round them by distance.
Rgba painted_with_edge(const Colours& faces, const std::vector<std::array<float, 3>>& edge,
                       const std::vector<Ring>& glow, const Plane& face, const Plane& opaque_,
                       const std::vector<int>& row_of) {
    const uint32_t w = face.w, h = face.h;
    const std::vector<uint8_t> inner = as_mask(face, 0.5f), outer = as_mask(opaque_, 0.5f);
    const std::vector<float> din = distance(inverted(inner), w, h), dout = distance(outer, w, h);
    Plane out(w, h, 4);
    for (size_t i = 0; i < inner.size(); ++i) {
        const int row = std::clamp(row_of[i], 0, static_cast<int>(faces.height) - 1);
        const auto& fc = faces.inside[size_t(row) * kDepths + depth_of(din[i])];
        const auto& ec = edge.empty() ? faces.inside[size_t(row) * kDepths] : edge[static_cast<size_t>(row)];
        const long b = std::lround(dout[i] * 2);
        const Ring ring = b < kRings ? glow[static_cast<size_t>(std::max(0L, b))] : Ring{}; // farther: none
        const float of = outer[i] ? 1.0f : std::clamp(opaque_.v[i], 0.0f, 1.0f);
        const float ff = std::min(of, inner[i] ? 1.0f : std::clamp(face.v[i], 0.0f, 1.0f));
        float* o = &out.v[i * 4];
        for (int c = 0; c < 3; ++c) o[c] = fc[c] * ff + ec[c] * (of - ff) + ring.colour[c] * ring.alpha * (1 - of);
        o[3] = of + ring.alpha * (1 - of);
    }
    return to_rgba(out);
}

std::optional<Cutting> cutting(const Rgba& picture, std::u32string_view text, Ink ink) {
    Cutting c;
    for (const char32_t ch : text) {
        if (is_markup(ch)) continue;
        if (!is_space(ch)) c.letters += ch;
    }
    {
        // which letters start a word after another
        bool after_space = false;
        for (const char32_t ch : text) {
            if (is_markup(ch)) continue;
            if (is_space(ch)) {
                after_space = !c.word_start.empty();
                continue;
            }
            c.word_start.push_back(after_space);
            after_space = false;
        }
    }
    const size_t count = c.letters.size();
    const uint32_t w = picture.width, h = picture.height;
    if (count == 0 || count > 0xFFFF || w < 3 || h < 3) return std::nullopt;
    const std::vector<float> cover = face_cover(picture, ink);
    std::vector<uint8_t> face(cover.size());
    for (size_t i = 0; i < face.size(); ++i) face[i] = cover[i] >= 0.5f;
    std::vector<uint32_t> face_part;
    const std::vector<Part> face_parts = parts(face, w, h, face_part, true);
    const auto found = letter_cores(cover, w, h, count);
    if (!found) return std::nullopt;
    const std::vector<uint32_t>& label = *found;
    {
        // lines: the bands of the cores' rows
        std::vector<uint8_t> any_core(label.size());
        std::vector<double> sum_x(count), sum_y(count), size(count), top(count, 1e9), bottom(count, -1);
        for (size_t i = 0; i < label.size(); ++i) {
            if (!label[i]) continue;
            any_core[i] = 1;
            const size_t k = label[i] - 1;
            const double x = static_cast<double>(i % w), y = static_cast<double>(i / w);
            sum_x[k] += x;
            sum_y[k] += y;
            size[k] += 1;
            top[k] = std::min(top[k], y);
            bottom[k] = std::max(bottom[k], y);
        }
        const auto bands = line_rows(any_core, w, h);
        std::vector<size_t> band_of(count);
        for (size_t k = 0; k < count; ++k) {
            const double cy = sum_y[k] / std::max(1.0, size[k]);
            size_t best = 0;
            double near = 1e9;
            for (size_t b = 0; b < bands.size(); ++b) {
                const double d = cy < bands[b].first    ? bands[b].first - cy
                                 : cy > bands[b].second ? cy - bands[b].second
                                                        : 0;
                if (d < near) {
                    near = d;
                    best = b;
                }
            }
            band_of[k] = best;
        }
        std::vector<size_t> order(count);
        std::iota(order.begin(), order.end(), 0);
        std::stable_sort(order.begin(), order.end(), [&](size_t a, size_t b) {
            if (band_of[a] != band_of[b]) return band_of[a] < band_of[b];
            return sum_x[a] / std::max(1.0, size[a]) < sum_x[b] / std::max(1.0, size[b]);
        });
        // each face pixel: the nearest core of its part of the face; a part without one (a dot, an accent) the
        // nearest core above or under it, if near; nothing else (a plate's edge)
        std::vector<double> heights;
        for (size_t k = 0; k < count; ++k) heights.push_back(bottom[k] - top[k] + 1);
        const double reach = std::max(2.0, middle(heights) / 2);
        std::vector<std::vector<float>> near(count);
        std::vector<int> x0(count, static_cast<int>(w)), x1(count, -1);
        for (size_t k = 0; k < count; ++k) {
            std::vector<uint8_t> set(label.size());
            for (size_t i = 0; i < label.size(); ++i) {
                set[i] = label[i] == k + 1;
                if (!set[i]) continue;
                x0[k] = std::min(x0[k], static_cast<int>(i % w));
                x1[k] = std::max(x1[k], static_cast<int>(i % w));
            }
            near[k] = distance(set, w, h);
        }
        std::vector<std::vector<size_t>> cores_in(face_parts.size() + 1);
        for (size_t i = 0; i < label.size(); ++i) {
            if (!label[i]) continue;
            auto& in = cores_in[face_part[i]];
            const auto k = size_t{label[i] - 1};
            if (std::find(in.begin(), in.end(), k) == in.end()) in.push_back(k);
        }
        std::vector<int> owner(face.size(), -1);
        for (size_t i = 0; i < face.size(); ++i) {
            if (!face[i]) continue;
            const auto& in = cores_in[face_part[i]];
            int best = -1;
            if (!in.empty()) {
                for (const size_t k : in) {
                    if (best < 0 || near[k][i] < near[static_cast<size_t>(best)][i]) best = static_cast<int>(k);
                }
            } else {
                const auto x = static_cast<int>(i % w);
                for (size_t k = 0; k < count; ++k) {
                    if (x < x0[k] - 1 || x > x1[k] + 1 || near[k][i] > reach) continue;
                    if (best < 0 || near[k][i] < near[static_cast<size_t>(best)][i]) best = static_cast<int>(k);
                }
            }
            owner[i] = best;
        }
        // each letter: its pixels and the pixels round them no other letter's, as much as they are face; kFine
        // times bigger
        c.face.assign(count, {});
        c.x.assign(count, 0);
        c.y.assign(count, 0);
        c.line.assign(count, 0);
        bool ok = true;
        for (size_t n = 0; n < count; ++n) {
            const size_t k = order[n];
            c.line[n] = band_of[k];
            std::vector<uint8_t> mine(face.size());
            for (size_t i = 0; i < face.size(); ++i) mine[i] = owner[i] == static_cast<int>(k);
            const std::vector<uint8_t> around = dilated(mine, w, h);
            uint32_t bx0 = w, by0 = h, bx1 = 0, by1 = 0;
            for (size_t i = 0; i < face.size(); ++i) {
                if (!mine[i]) continue;
                bx0 = std::min(bx0, static_cast<uint32_t>(i % w));
                bx1 = std::max(bx1, static_cast<uint32_t>(i % w));
                by0 = std::min(by0, static_cast<uint32_t>(i / w));
                by1 = std::max(by1, static_cast<uint32_t>(i / w));
            }
            if (bx0 > bx1) {
                ok = false;
                break;
            }
            bx0 = bx0 > 0 ? bx0 - 1 : 0;
            by0 = by0 > 0 ? by0 - 1 : 0;
            bx1 = std::min(w - 1, bx1 + 1);
            by1 = std::min(h - 1, by1 + 1);
            Plane p(bx1 - bx0 + 1, by1 - by0 + 1);
            for (uint32_t y = by0; y <= by1; ++y) {
                for (uint32_t x = bx0; x <= bx1; ++x) {
                    const size_t i = size_t{y} * w + x;
                    if (mine[i] || (around[i] && owner[i] < 0)) *p.at(x - bx0, y - by0) = cover[i];
                }
            }
            Inked g = blank_inked(p.w * kFine, p.h * kFine, 0);
            // dark ink on wood: its grain smoothed away
            if (ink == Ink::kDark) p = blurred(p, 0.6);
            g.face = as_mask(resampled(p, g.width, g.height, Filter::kCubic), 0.5f);
            c.face[n] = std::move(g);
            c.x[n] = static_cast<int>(bx0) * kFine;
            c.y[n] = static_cast<int>(by0) * kFine;
        }
        if (!ok) return std::nullopt;
        // the lines' baselines and tops (kFine), then in pixels
        const size_t lines = bands.size();
        std::vector<std::vector<double>> bases(lines), smalls(lines), caps(lines);
        std::vector<int> band_top(lines, 1 << 30), band_bottom(lines, -1);
        for (size_t n = 0; n < count; ++n) {
            const auto [r0, r1] = ink_rows(c.face[n]);
            if (r0 < 0) continue;
            const size_t l = c.line[n];
            const char32_t ch = c.letters[n];
            if (!descends(ch)) bases[l].push_back(c.y[n] + r1);
            if (is_x_high(ch)) smalls[l].push_back(c.y[n] + r0);
            if (is_plain_capital(ch)) caps[l].push_back(c.y[n] + r0);
            band_top[l] = std::min(band_top[l], (c.y[n] + r0) / kFine);
            band_bottom[l] = std::max(band_bottom[l], (c.y[n] + r1 - 1) / kFine);
        }
        // the share of the capitals' height small letters have, from lines with both (or as most sans have)
        std::vector<double> shares;
        for (size_t l = 0; l < lines; ++l) {
            if (bases[l].empty() || smalls[l].empty() || caps[l].empty()) continue;
            const double b = middle(bases[l]);
            shares.push_back((b - middle(smalls[l])) / std::max(1.0, b - middle(caps[l])));
        }
        const double share = shares.empty() ? 0.72 : middle(shares);
        c.set.lines.assign(lines, {});
        for (size_t l = 0; l < lines; ++l) {
            if (bases[l].empty() || (smalls[l].empty() && caps[l].empty())) return std::nullopt;
            SansLine& line = c.set.lines[l];
            const double b = middle(bases[l]);
            const double small = smalls[l].empty() ? (b - middle(caps[l])) * share : b - middle(smalls[l]);
            const double capital = caps[l].empty() ? small / share : b - middle(caps[l]);
            line.baseline = b / kFine;
            line.small_top = (b - small) / kFine;
            line.capital_top = (b - capital) / kFine;
            line.top = band_top[l];
            line.bottom = band_bottom[l];
        }
        // the stems' widths, as a part of the letters' heights
        std::vector<double> small_weights, capital_weights;
        for (size_t n = 0; n < count; ++n) {
            const SansLine& line = c.set.lines[c.line[n]];
            if (is_small(c.letters[n])) {
                stroke_widths(c.face[n], small_weights, 1.0 / (kFine * std::max(1.0, line.small())));
            } else if (is_plain_capital(c.letters[n])) {
                stroke_widths(c.face[n], capital_weights, 1.0 / (kFine * std::max(1.0, line.capital())));
            }
        }
        c.set.small_weight = middle(small_weights);
        c.set.capital_weight = middle(capital_weights);
        // the room between letters and between words: where their faces come closest
        std::vector<double> gaps, spaces;
        for (size_t n = 1; n < count; ++n) {
            if (c.line[n] != c.line[n - 1]) continue;
            const Inked &a = c.face[n - 1], &b = c.face[n];
            double least = 1e9;
            for (int y = std::max(c.y[n - 1], c.y[n]);
                 y < std::min(c.y[n - 1] + static_cast<int>(a.height), c.y[n] + static_cast<int>(b.height)); ++y) {
                int right = -1, left = -1;
                for (int x = static_cast<int>(a.width) - 1; x >= 0 && right < 0; --x) {
                    if (a.face[size_t(y - c.y[n - 1]) * a.width + x]) right = c.x[n - 1] + x;
                }
                for (int x = 0; x < static_cast<int>(b.width) && left < 0; ++x) {
                    if (b.face[size_t(y - c.y[n]) * b.width + x]) left = c.x[n] + x;
                }
                if (right >= 0 && left >= 0) least = std::min(least, static_cast<double>(left - right - 1));
            }
            if (least > 1e8) continue;
            (c.word_start[n] ? spaces : gaps).push_back(std::max(0.0, least) / kFine);
        }
        c.set.gap = middle(gaps);
        c.set.space = middle(spaces);
        // the dark edge round bright faces: how far the opaque reaches past them (from the faces to its last
        // pixels, the most common, to half a pixel)
        if (ink == Ink::kBright) {
            const std::vector<float> d = distance(face, w, h);
            const std::vector<uint8_t> solid = opaque(picture);
            std::vector<double> edge;
            for (uint32_t y = 1; y + 1 < h; ++y) {
                for (uint32_t x = 1; x + 1 < w; ++x) {
                    const size_t i = size_t{y} * w + x;
                    if (face[i] || !solid[i] || d[i] > 6) continue;
                    if (!solid[i - 1] || !solid[i + 1] || !solid[i - w] || !solid[i + w]) {
                        edge.push_back(std::round(d[i] * 2) / 2);
                    }
                }
            }
            std::map<double, size_t> seen;
            for (const double e : edge) ++seen[e];
            size_t most = 0;
            for (const auto& [e, n] : seen) {
                if (n > most) {
                    most = n;
                    c.set.edge = e;
                }
            }
        }
        return c;
    }
    return std::nullopt;
}

} // namespace

std::optional<SansSet> sans_set(const Rgba& picture, std::u32string_view text, Ink ink) {
    auto c = cutting(picture, text, ink);
    if (!c) return std::nullopt;
    return std::move(c->set);
}

bool SansLetters::add(const Rgba& picture, std::u32string_view text, Ink ink) {
    auto c = cutting(picture, text, ink);
    if (!c) return false;
    for (size_t n = 0; n < c->letters.size(); ++n) {
        const SansLine& line = c->set.lines[c->line[n]];
        const bool small = is_small(c->letters[n]);
        Cut cut;
        cut.small = small;
        cut.dark = ink == Ink::kDark;
        cut.size = (small ? line.small() : line.capital()) * kFine;
        cut.weight = small ? c->set.small_weight : c->set.capital_weight;
        cut.face = std::move(c->face[n]);
        cut.face.baseline = static_cast<int>(std::lround(line.baseline * kFine)) - c->y[n];
        cuts_.emplace(c->letters[n], std::move(cut));
    }
    if (c->set.space > 0 && !c->set.lines.empty() && c->set.lines[0].small() > 0) {
        spaces_.push_back(c->set.space / c->set.lines[0].small());
    }
    return true;
}

bool SansLetters::has(char32_t c) const { return cuts_.count(c) != 0; }

bool SansLetters::bright(char32_t c) const {
    const auto [from, to] = cuts_.equal_range(c);
    return std::any_of(from, to, [](const auto& cut) { return !cut.second.dark; });
}

double SansLetters::space() const { return middle(spaces_); }

std::optional<Inked> SansLetters::cut(char32_t c, const SansSet& set, size_t line, int k, bool as_small) const {
    // the first from a bright picture, or the first
    const auto [from, to] = cuts_.equal_range(c);
    if (from == to || set.lines.empty()) return std::nullopt;
    const auto it = std::find_if(from, to, [](const auto& cut) { return !cut.second.dark; });
    const Cut& cut = (it == to ? from : it)->second;
    const SansLine& l = set.lines[std::min(line, set.lines.size() - 1)];
    const double size = (as_small ? l.small() : l.capital()) * k;
    if (size <= 1 || cut.size <= 1) return std::nullopt;
    const double f = size / cut.size;
    Inked g = resized(cut.face, static_cast<uint32_t>(std::lround(cut.face.width * f)),
                      static_cast<uint32_t>(std::lround(cut.face.height * f)));
    g.baseline = static_cast<int>(std::lround(cut.face.baseline * f));
    // its stems as wide as the set's (of its kind: small letters or capitals)
    const double target = as_small ? set.small_weight : set.capital_weight;
    if (target > 0 && cut.weight > 0) g = weighted(g, (target - cut.weight) * size / 2);
    return g;
}

std::optional<Inked> SansLetters::draw(char32_t c, const SansSet& set, size_t line, int k) const {
    if (set.lines.empty()) return std::nullopt;
    if (bright(c)) return cut(c, set, line, k, is_small(c));
    // a smaller capital before a rougher cut
    if (std::u32string_view(U"svwz").find(c) != std::u32string_view::npos) {
        if (auto g = made(c, set, line, k)) return g;
    }
    if (has(c)) return cut(c, set, line, k, is_small(c));
    return made(c, set, line, k);
}

std::optional<Inked> SansLetters::made(char32_t c, const SansSet& set, size_t line, int k) const {
    const SansLine& l = set.lines[std::min(line, set.lines.size() - 1)];
    const int small = static_cast<int>(std::lround(l.small() * k));
    const double stem = (set.small_weight > 0 ? set.small_weight : 0.18) * l.small() * k;
    const auto make = [&](char32_t of, bool as_small) -> std::optional<Inked> {
        if (has(of)) return cut(of, set, line, k, as_small);
        if (of == U'V' && has(U'A')) {
            auto a = cut(U'A', set, line, k, as_small);
            if (!a) return std::nullopt;
            const int band = static_cast<int>(std::lround((as_small ? l.small() : l.capital()) * k));
            return trimmed(unbarred(turned(*a, band)));
        }
        return std::nullopt;
    };
    switch (c) {
    case U'u':
    case U'p': {
        auto g = c == U'u' ? draw(U'n', set, line, k) : draw(U'd', set, line, k);
        if (!g) return std::nullopt;
        return turned(*g, small);
    }
    case U'l':
        for (const char32_t of : {U'h', U'k', U'b'}) {
            if (auto g = make(of, true)) return stem_of(*g, small);
        }
        return std::nullopt;
    case U'd': {
        auto o = draw(U'o', set, line, k), stem = draw(U'l', set, line, k);
        if (!o || !stem) return std::nullopt;
        const auto [o0, o1] = ink_columns(*o);
        const auto [s0, s1] = ink_columns(*stem);
        if (o0 < 0 || s0 < 0) return std::nullopt;
        return trimmed(overlaid(*o, *stem, o1 - s1));
    }
    case U'V':
        return make(U'V', false);
    case U'v': {
        if (has(U'V')) return make(U'V', true);
        if (has(U'y')) {
            auto y = cut(U'y', set, line, k, true);
            if (!y) return std::nullopt;
            const int above = std::clamp(y->baseline, 1, static_cast<int>(y->height));
            Inked v = blank_inked(y->width, static_cast<uint32_t>(above), y->baseline);
            std::copy_n(y->face.begin(), v.face.size(), v.face.begin());
            return trimmed(v);
        }
        return make(U'V', true);
    }
    case U'w':
    case U'W': {
        auto v = c == U'w' ? draw(U'v', set, line, k) : make(U'V', false);
        if (!v) return std::nullopt;
        const double s = c == U'w' ? stem
                                   : (set.capital_weight > 0 ? set.capital_weight : 0.18) * l.capital() * k;
        return doubled(*v, s);
    }
    case U'y': {
        auto v = draw(U'v', set, line, k);
        if (!v) return std::nullopt;
        const int depth = static_cast<int>(std::lround((l.capital() - l.small()) * k));
        return tailed(*v, small, std::max(1, depth));
    }
    case U's':
        return make(U'S', true);
    case U'z':
        return make(U'Z', true);
    default:
        return std::nullopt;
    }
}

std::optional<Rgba> sans_lines(const Rgba& english, std::u32string_view english_text,
                               const std::vector<std::u32string>& lines, const SansLetters& letters, Align align,
                               Fit* fit, double min_condense) {
    const auto set = sans_set(english, english_text, Ink::kBright);
    if (!set || lines.empty() || lines.size() > set->lines.size()) return std::nullopt;
    const uint32_t W = english.width, H = english.height;
    const std::vector<uint8_t> opaque_face = opaque(english);
    std::vector<uint8_t> english_face(opaque_face.size());
    {
        const std::vector<float> cover = face_cover(english, Ink::kBright);
        for (size_t i = 0; i < cover.size(); ++i) english_face[i] = cover[i] >= 0.5f;
    }
    const Colours face_colours = colours_of(english, english_face);
    int left = static_cast<int>(W), right = -1;
    for (size_t i = 0; i < opaque_face.size(); ++i) {
        if (!opaque_face[i]) continue;
        left = std::min(left, static_cast<int>(i % W));
        right = std::max(right, static_cast<int>(i % W));
    }
    if (right < 0) return std::nullopt;
    const Colours colours = colours_of(english, opaque_face);
    const int reach = reach_of(colours.outside);
    constexpr int k = kFine;
    // each line set at the original's size, kFine times bigger
    std::vector<Inked> drawn;
    for (size_t li = 0; li < lines.size(); ++li) {
        const SansLine& l = set->lines[li];
        const double gap = (set->gap > 0 ? set->gap : 0.08 * l.small()) * k;
        const double space_share = set->space > 0 ? set->space / l.small() : letters.space();
        const double space = (space_share > 0 ? space_share : 0.3) * l.small() * k;
        std::vector<std::pair<Inked, bool>> items; // letter, starts a word
        bool after_space = false;
        for (const char32_t c : lines[li]) {
            if (is_space(c)) {
                after_space = !items.empty();
                continue;
            }
            if (is_markup(c)) continue;
            auto g = letters.draw(c, *set, li, k);
            if (!g) return std::nullopt;
            items.emplace_back(std::move(*g), after_space);
            after_space = false;
        }
        if (items.empty()) return std::nullopt;
        int above = 0, below = 0;
        double width = 0;
        for (const auto& [g, word] : items) {
            above = std::max(above, g.baseline);
            below = std::max(below, static_cast<int>(g.height) - g.baseline);
            width += g.width + (word ? space : gap) + 2;
        }
        Inked out =
            blank_inked(static_cast<uint32_t>(std::ceil(width)) + 4, static_cast<uint32_t>(above + below), above);
        std::vector<int> rightmost(out.height, -1);
        bool first = true;
        for (const auto& [g, word] : items) {
            const int oy = above - g.baseline;
            int x = 0;
            if (!first) {
                const double need = word ? space : gap;
                for (uint32_t y = 0; y < g.height; ++y) {
                    int lx = -1;
                    for (uint32_t c = 0; c < g.width && lx < 0; ++c) {
                        if (g.face[size_t{y} * g.width + c]) lx = static_cast<int>(c);
                    }
                    if (lx >= 0 && rightmost[oy + y] >= 0) {
                        x = std::max(x, static_cast<int>(std::ceil(rightmost[oy + y] + 1 + need - lx)));
                    }
                }
            }
            first = false;
            for (uint32_t y = 0; y < g.height; ++y) {
                for (uint32_t c = 0; c < g.width; ++c) {
                    if (!g.face[size_t{y} * g.width + c]) continue;
                    const size_t at = (size_t(oy) + y) * out.width + static_cast<size_t>(x) + c;
                    if (static_cast<size_t>(x) + c >= out.width) continue;
                    out.face[at] = 1;
                    rightmost[oy + y] = std::max(rightmost[oy + y], x + static_cast<int>(c));
                }
            }
        }
        drawn.push_back(trimmed(out));
    }
    // one width for all lines: the widest fits within the glow's reach of the edges
    double widest = 0;
    for (const Inked& d : drawn) widest = std::max(widest, d.width / static_cast<double>(k) + 2 * set->edge);
    const double room = static_cast<double>(W) - 2 * reach;
    double condense = std::min(1.0, room / widest), shrink = 1;
    if (condense < min_condense) {
        shrink = condense / min_condense;
        condense = min_condense;
    }
    // the faces on the picture, kFine times bigger, then their dark edge, then down to its pixels
    const uint32_t FW = W * k, FH = H * k;
    std::vector<uint8_t> fine(size_t{FW} * FH);
    std::vector<int> row_of(size_t{W} * H);
    for (size_t li = 0; li < drawn.size(); ++li) {
        const SansLine& l = set->lines[li];
        Inked g = drawn[li];
        if (condense != 1 || shrink != 1) {
            const int base = g.baseline;
            g = resized(g, static_cast<uint32_t>(std::lround(g.width * condense * shrink)),
                        static_cast<uint32_t>(std::lround(g.height * shrink)));
            g.baseline = static_cast<int>(std::lround(base * shrink));
        }
        const double ink = g.width / static_cast<double>(k); // pixels
        double ox = 0;
        switch (align) {
        case Align::kCentre: ox = (left + right + 1) / 2.0 - ink / 2; break;
        case Align::kLeft: ox = left + set->edge; break;
        case Align::kRight: ox = right + 1 - set->edge - ink; break;
        }
        ox = std::clamp(ox, reach + set->edge, std::max(reach + set->edge, W - reach - set->edge - ink));
        const long fx = std::lround(ox * k), fy = std::lround(l.baseline * k) - g.baseline;
        for (uint32_t y = 0; y < g.height; ++y) {
            const long ty = fy + static_cast<long>(y);
            if (ty < 0 || ty >= FH) continue;
            for (uint32_t x = 0; x < g.width; ++x) {
                const long tx = fx + static_cast<long>(x);
                if (tx < 0 || tx >= FW || !g.face[size_t{y} * g.width + x]) continue;
                fine[static_cast<size_t>(ty) * FW + static_cast<size_t>(tx)] = 1;
            }
        }
        // its colours: the original line's rows over ours, on the rows nearer it than another line
        const auto& lines_of = set->lines;
        const int lo = li == 0 ? 0 : static_cast<int>(std::ceil((lines_of[li - 1].bottom + l.top) / 2.0));
        const int hi = li + 1 == drawn.size() ? static_cast<int>(H)
                                               : static_cast<int>(std::ceil((l.bottom + lines_of[li + 1].top) / 2.0));
        const int top = static_cast<int>(std::floor(l.top - set->edge));
        const int bottom = static_cast<int>(std::ceil(l.bottom + set->edge));
        for (int y = std::max(0, lo); y < std::min(hi, static_cast<int>(H)); ++y) {
            const auto row = static_cast<int>(std::lround(l.baseline + (y + 0.5 - l.baseline) / shrink - 0.5));
            std::fill_n(row_of.begin() + static_cast<ptrdiff_t>(size_t(y) * W), W, std::clamp(row, top, bottom));
        }
    }
    std::vector<uint8_t> edged = fine;
    if (set->edge > 0) {
        const std::vector<float> d = distance(fine, FW, FH);
        for (size_t i = 0; i < fine.size(); ++i) edged[i] = d[i] <= set->edge * k;
    }
    const Plane face_coverage = resampled(as_plane(fine, FW, FH), W, H, Filter::kArea);
    const Plane coverage = resampled(as_plane(edged, FW, FH), W, H, Filter::kArea);
    if (fit) *fit = {shrink, condense};
    return painted_with_edge(face_colours, edge_colours(english, opaque_face), colours.outside,
                             face_coverage, coverage, row_of);
}

} // namespace cafe::title::lettering
