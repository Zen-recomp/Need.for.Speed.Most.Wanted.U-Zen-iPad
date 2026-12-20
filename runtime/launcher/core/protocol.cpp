// The progress lines and the bar made of them (see protocol.h).

#include "protocol.h"

#include "i18n.h"

#include <algorithm>
#include <array>
#include <charconv>
#include <cmath>
#include <cstdio>

namespace launcher {
namespace {

using Unit = Progress::Unit;

// The builder's steps in their order, with a share of the whole bar each
// (about the share of the time they take: compiling and copying the game's
// 16 GB are most of it), and what their @progress lines count.
struct BuildStep {
    const char* id;
    double weight;
    Unit unit = Unit::kCount;
    bool parts = false; // (said again for each of its parts: each one half of what is left of it)
};
constexpr std::array kBuildSteps = {
    BuildStep{"check", 1},           BuildStep{"extract", 2},
    BuildStep{"recompile", 4},       BuildStep{"compile", 55, Unit::kFiles},
    BuildStep{"link", 4},            BuildStep{"copy", 32, Unit::kGB},
    BuildStep{"finish", 2},
};

// The Windows worker's steps (launcher/windows/setup_game.py) in their order, with about their share of a first Set
// Up Game's time: the tools got (the compiler, Git, CMake, Ninja, numpy and Pillow downloaded and unpacked, one part
// after another: their bytes), the libraries the game is built with (Ninja's count), the game's preparation tools
// built, the player's own game checked, the game's code prepared from it, the game built (most of the time: Ninja's
// count) and installed. "tools" comes twice: got, then built. (The ids are none of the Linux builder's.)
constexpr std::array kWorkerSteps = {
    BuildStep{"tools", 6, Unit::kMB, true}, BuildStep{"dependencies", 12, Unit::kFiles},
    BuildStep{"tools", 8, Unit::kFiles},    BuildStep{"source", 2},
    BuildStep{"generate", 4},               BuildStep{"build", 56, Unit::kFiles},
    BuildStep{"install", 12, Unit::kGB},
};

// A Windows worker's step's words when it says none (its own are in the launcher's language already): by its place
// in kWorkerSteps.
std::string worker_step_text(size_t entry) {
    using i18n::tr;
    switch (entry) {
    case 0: return tr("setup.tools_ready", "Getting the missing Windows tools ready");
    case 1: return tr("setup.libraries", "Preparing graphics libraries");
    case 2: return tr("setup.building_tools", "Building game preparation tools");
    case 3: return tr("setup.checking_game", "Checking your own Wii U game");
    case 4: return tr("setup.generating", "Preparing game code from your own copy");
    case 5: return tr("setup.building_game", "Building the Windows game");
    default: return tr("setup.installing", "Installing the game");
    }
}

// A count of fewer files than this does not move the Windows worker's bar: a few relinked before the game's own build
// (its preparation tools, built again first) would fill the build's share at once.
constexpr uint64_t kFewFiles = 20;

// A build step's text in the launcher's language: the builder's own (English) only when the launcher's is English.
std::string build_step_text(std::string_view id, const std::string& said) {
    using i18n::tr;
    if (i18n::english() && !said.empty()) return said;
    if (id == "check") return tr("step.check", "Checking the game");
    if (id == "extract") return tr("step.extract", "Reading the game's code");
    if (id == "recompile") return tr("step.recompile", "Translating the game's code");
    if (id == "compile") return tr("step.compile", "Compiling the game program");
    if (id == "link") return tr("step.link", "Linking the game program");
    if (id == "copy") return tr("step.copy", "Copying the game");
    if (id == "finish") return tr("step.finish", "Finishing");
    return said.empty() ? std::string(id) : said;
}

// "{done} of {total}" with its unit, in the launcher's language.
std::string of_text(const std::string& done, const std::string& total) {
    return i18n::tr("progress.of", "{done} of {total}", {{"done", done}, {"total", total}});
}

// How far a count is, in its unit: "412 of 1,203", "412 of 1,203 files", "52.4 of 104.9 MB", "4.2 of 15.9 GB".
std::string amount(Unit unit, uint64_t done, uint64_t total) {
    const auto in = [](uint64_t n, double per) { return i18n::decimal(static_cast<double>(n) / per, 1); };
    switch (unit) {
    case Unit::kFiles:
        return i18n::trn("progress.files", static_cast<long long>(total), "{done} of {total} file",
                         "{done} of {total} files", {{"done", thousands(done)}, {"total", thousands(total)}});
    case Unit::kMB:
        return i18n::tr("progress.mb", "{done} of {total} MB", {{"done", in(done, 1e6)}, {"total", in(total, 1e6)}});
    case Unit::kGB:
        return i18n::tr("progress.gb", "{done} of {total} GB", {{"done", in(done, 1e9)}, {"total", in(total, 1e9)}});
    case Unit::kCount: break;
    }
    return of_text(thousands(done), thousands(total));
}

// What the fighters share, made again after them, takes about as long as this many fighters' packs (the pictures of
// 24 packs: ~35 s; one fighter's pack: ~50 s, Tekken 7's with outfits longer): n fighters take n / (n + this) of the
// bar, what they share the rest.
constexpr double kSharedAsFighters = 0.6;
// A remove's share of the bar for what the packs left share (made first: nearly all of its time); the packs go after.
constexpr double kRemoveShared = 0.95;
// An import's or remove's share of the bar for the steps its Windows worker says before the importer's own (the C
// compiler, numpy and Pillow got, once), when it says them; the importer's steps share the rest.
constexpr double kPreSteps = 0.1;

// A fighter's step's part as the importer names it ("@progress 412 1203 voice"), in the launcher's language; "" for
// one this launcher does not know.
std::string phase_text(std::string_view id) {
    using i18n::tr;
    if (id == "reading") return tr("phase.reading", "Reading the games");
    if (id == "model") return tr("phase.model", "Model");
    if (id == "pictures") return tr("phase.pictures", "Pictures");
    if (id == "voice") return tr("phase.voice", "Voice");
    if (id == "moves") return tr("phase.moves", "Moves");
    if (id == "outfits") return tr("phase.outfits", "Outfits");
    if (id == "writing") return tr("phase.writing", "Writing the pack");
    return {};
}

// The word at the start of `s`, and `s` after it and the spaces that follow.
std::string_view word(std::string_view& s) {
    const size_t space = std::min(s.find(' '), s.size());
    const std::string_view w = s.substr(0, space);
    s.remove_prefix(space);
    while (!s.empty() && s.front() == ' ') s.remove_prefix(1);
    return w;
}

bool number(std::string_view text, uint64_t& out) {
    const auto [end, ec] = std::from_chars(text.data(), text.data() + text.size(), out);
    return ec == std::errc() && end == text.data() + text.size();
}

// The game's reports every 10 s: frames per second, video memory, presentation, threads' CPU.
bool report(std::string_view line) {
    for (const std::string_view start : {"ttt2: present: ", "ttt2: gpu: video memory: ", "ttt2: cpu: ", "pacing: "}) {
        if (line.starts_with(start)) return true;
    }
    constexpr std::string_view gpu = "ttt2: gpu: "; // (its other lines are errors: "ttt2: gpu: cannot compile ...")
    return line.starts_with(gpu) && line.size() > gpu.size() && line[gpu.size()] >= '0' && line[gpu.size()] <= '9';
}

} // namespace

Line parse_line(std::string_view text) {
    while (!text.empty() && (text.back() == '\r' || text.back() == '\n')) text.remove_suffix(1);
    Line line;
    line.text = std::string(text);
    if (!text.starts_with('@')) return line;
    std::string_view rest = text.substr(1);
    const std::string_view w = word(rest);
    Line out;
    if (w == "step" && !rest.empty()) {
        out.kind = Line::Kind::kStep;
        out.word = std::string(word(rest));
        out.text = std::string(rest);
    } else if (w == "progress") {
        out.kind = Line::Kind::kProgress;
        if (!number(word(rest), out.done) || !number(word(rest), out.total)) return line;
        // (A fighter's step's part, and how far that part is: "voice", "outfits 3 8". An older launcher stops at the
        // numbers.)
        out.word = std::string(word(rest));
        out.text = std::string(rest);
    } else if (w == "folder" && !rest.empty()) {
        out.kind = Line::Kind::kFolder;
        out.text = std::string(rest);
    } else if (w == "error") {
        out.kind = Line::Kind::kError;
        out.text = std::string(rest);
    } else if (w == "done" && rest.empty()) {
        out.kind = Line::Kind::kDone;
    } else if (w == "ok" && rest.empty()) {
        out.kind = Line::Kind::kOk;
    } else if (w == "added" && !rest.empty()) {
        out.kind = Line::Kind::kAdded;
        out.word = std::string(word(rest));
    } else if (w == "removed" && !rest.empty()) {
        out.kind = Line::Kind::kRemoved;
        out.word = std::string(word(rest));
    } else if (w == "skipped" && !rest.empty()) {
        out.kind = Line::Kind::kSkipped;
        out.word = std::string(word(rest));
        out.text = std::string(rest);
    } else if (w == "stand-in" && !rest.empty()) {
        // (A Tekken 8 fighter added with a stand-in's moves, and why.)
        out.kind = Line::Kind::kStandIn;
        out.word = std::string(word(rest));
        out.text = std::string(rest);
    } else {
        return line;
    }
    return out;
}

int percent(double fraction) {
    return static_cast<int>(std::clamp(std::floor(fraction * 100 + 1e-6), 0.0, 100.0));
}

std::string thousands(uint64_t n) {
    // (The group separator as the launcher's language writes it: a comma in English, a space in the others, a
    // no-break one so that a number stays on one line.)
    const std::string separator = i18n::english() || i18n::language() == i18n::kPseudo ? "," : "\u00A0";
    std::string digits = std::to_string(n), out;
    for (size_t i = 0; i < digits.size(); ++i) {
        if (i > 0 && (digits.size() - i) % 3 == 0) out += separator;
        out += digits[i];
    }
    return out;
}

std::string gigabytes(uint64_t bytes) {
    return i18n::tr("units.gb", "{amount} GB", {{"amount", i18n::decimal(static_cast<double>(bytes) / 1e9, 1)}});
}

std::string Progress::name(const std::string& fighter) const {
    const auto it = names_.find(fighter);
    return it != names_.end() ? it->second : fighter;
}

bool Progress::feed(const Line& line) {
    switch (line.kind) {
    case Line::Kind::kStep:
        step_part_ = -1;
        phase_.clear();
        parts_ = false;
        if (kind_ == Kind::kBuild) build_step(line);
        else if (kind_ == Kind::kImport || kind_ == Kind::kRemove) import_step(line);
        else {
            step_ = line.word == "shaders" && (line.text.empty() || !i18n::english())
                        ? i18n::tr("model.preparing_shaders", "Preparing shaders")
                    : line.text.empty() ? line.word
                                        : line.text;
            detail_.clear();
            fraction_ = -1;
        }
        return true;
    case Line::Kind::kProgress: {
        if (line.total == 0) return false;
        const double part = static_cast<double>(std::min(line.done, line.total)) / static_cast<double>(line.total);
        const bool fighter = (kind_ == Kind::kImport || kind_ == Kind::kRemove) && step_id_ == "fighter";
        // (A fighter's own parts: within its step the bar never goes back.)
        step_part_ = fighter ? std::max(step_part_, part) : part;
        if (parts_) {
            // (The Windows worker's steps, an import's before the importer's own: through the step's part, never back.)
            count(line);
            detail_ = amount(unit_, line.done, line.total);
        } else if (fighter && step_weight_ > 0) {
            fraction_ = std::max(fraction_, step_start_ + step_weight_ * step_part_);
            // ("2 of 3 · Outfits · 3 of 8": whose turn, then the part and how far that is, not the part's numbers)
            phase_ = phase_text(line.word);
            std::string_view rest = line.text;
            uint64_t i = 0, n = 0;
            if (!phase_.empty() && number(word(rest), i) && number(word(rest), n) && n > 0 && i <= n)
                phase_ += " · " + of_text(thousands(i), thousands(n));
            detail_ = fighters_of_ + (fighters_of_.empty() || phase_.empty() ? "" : " · ") + phase_;
        } else if ((kind_ == Kind::kImport || kind_ == Kind::kRemove) && step_weight_ > 0) {
            // (within the step's share: what the packs share)
            fraction_ = step_start_ + step_weight_ * step_part_;
            detail_ = of_text(thousands(line.done), thousands(line.total));
        } else if (kind_ == Kind::kImport || kind_ == Kind::kRemove) {
            // (A step with no share of the bar: how far it is; the bar stays where it is.)
            detail_ = of_text(thousands(line.done), thousands(line.total));
        } else if (kind_ == Kind::kBuild) {
            if (step_weight_ > 0) fraction_ = step_start_ + step_weight_ * part;
            detail_ = amount(unit_, line.done, line.total);
        } else if (kind_ == Kind::kDownload) {
            fraction_ = part;
            detail_ = amount(Unit::kMB, line.done, line.total);
        } else {
            fraction_ = static_cast<double>(std::min(line.done, line.total)) / static_cast<double>(line.total);
            detail_ = of_text(thousands(line.done), thousands(line.total));
        }
        return true;
    }
    case Line::Kind::kAdded:
        if (kind_ == Kind::kImport && step_weight_ > 0 && step_id_ == "fighter") {
            fraction_ = step_start_ + step_weight_;
            return true;
        }
        return false;
    case Line::Kind::kRemoved: removed_ = true; return false;
    case Line::Kind::kDone:
        fraction_ = 1;
        detail_.clear();
        return true;
    default: return false;
    }
}

void Progress::build_step(const Line& line) {
    step_id_ = line.word;
    detail_.clear();
    unit_ = Unit::kCount;
    if (worker_step(line)) return;
    double start = 0, total = 0;
    for (const BuildStep& s : kBuildSteps) total += s.weight;
    for (const BuildStep& s : kBuildSteps) {
        if (line.word == s.id) {
            step_ = build_step_text(s.id, line.text);
            step_start_ = start / total;
            step_weight_ = s.weight / total;
            unit_ = s.unit;
            fraction_ = step_start_;
            return;
        }
        start += s.weight;
    }
    // A step this launcher does not know: the bar stays where it is.
    step_ = line.text.empty() ? line.word : line.text;
    step_weight_ = 0;
}

// A step of the Windows worker's (kWorkerSteps): its place in the order is the first with its id at or after the one
// it is at ("tools" after "dependencies": the second); its first step is the bar's 0 (More > Build says only
// "build"). Said again (the tools got one by one), or one before it said (never back), the step goes on: its next
// part. False for a step that is not the worker's.
bool Progress::worker_step(const Line& line) {
    const auto is = [&](const BuildStep& s) { return line.word == s.id; };
    const auto here = kWorkerSteps.begin() + std::max(entry_, 0);
    auto found = std::find_if(here, kWorkerSteps.end(), is);
    if (found == kWorkerSteps.end()) {
        if (std::find_if(kWorkerSteps.begin(), here, is) == here) return false;
        found = here;
    }
    const int entry = static_cast<int>(found - kWorkerSteps.begin());
    double start = 0, total = 0;
    for (const BuildStep& s : kWorkerSteps) total += s.weight;
    for (auto s = kWorkerSteps.begin(); s != found; ++s) start += s->weight;
    if (entry_ < 0) origin_ = start / total;
    step_start_ = (start / total - origin_) / (1 - origin_);
    step_weight_ = found->weight / total / (1 - origin_);
    step_ = line.text.empty() ? worker_step_text(static_cast<size_t>(entry)) : line.text;
    unit_ = found->unit;
    begin_part(step_start_, step_start_ + step_weight_, found->parts || entry == entry_);
    entry_ = entry;
    return true;
}

// The step's part of the bar: from `start` to `end`, or, `halves` (a step said for each of its parts), half of what is
// left of that from where the bar is. The bar never goes back.
void Progress::begin_part(double start, double end, bool halves) {
    parts_ = true;
    part_start_ = std::clamp(fraction_, start, end);
    part_end_ = halves ? part_start_ + (end - part_start_) / 2 : end;
    fraction_ = std::max(fraction_, part_start_);
    count_start_ = part_start_;
    count_done_ = count_total_ = 0;
}

// A count in a step that moves by parts: from where the bar was when the count began to the part's end; one that
// starts again (pip's next file, Ninja's next build) goes on from where the bar is.
void Progress::count(const Line& line) {
    if (line.total != count_total_ || line.done < count_done_) {
        count_start_ = std::clamp(fraction_, part_start_, part_end_);
        count_total_ = line.total;
    }
    count_done_ = line.done;
    if (unit_ == Unit::kFiles && line.total < kFewFiles) return;
    const double done = static_cast<double>(std::min(line.done, line.total)) / static_cast<double>(line.total);
    fraction_ = std::max(fraction_, count_start_ + (part_end_ - count_start_) * done);
}

void Progress::import_step(const Line& line) {
    step_id_ = line.word;
    detail_.clear();
    fighters_of_.clear();
    step_weight_ = 0;
    unit_ = Unit::kCount;
    if (line.word == "dump") {
        // Tekken 7 takes as long as it takes: no fraction (after the worker's own steps: where they left the bar).
        importer_ = true;
        step_ = line.text.empty() ? i18n::tr("step.dump", "Saving the characters' moves from Tekken 7") : line.text;
        fraction_ = pre_ > 0 ? std::max(fraction_, pre_) : -1;
    } else if (line.word == "fighter") {
        importer_ = true;
        fighters_ = true;
        std::string_view rest = line.text;
        const std::string fighter(word(rest));
        uint64_t i = 0, n = 0;
        // (One added already is updated: its pack made again.)
        step_ = std::find(updating_.begin(), updating_.end(), fighter) != updating_.end()
                    ? i18n::tr("model.updating", "Updating {what}", {{"what", name(fighter)}})
                    : i18n::tr("model.adding", "Adding {what}", {{"what", name(fighter)}});
        if (number(word(rest), i) && number(word(rest), n) && n > 0 && i >= 1 && i <= n) {
            fighters_share_ = static_cast<double>(n) / (static_cast<double>(n) + kSharedAsFighters);
            step_start_ = at(fighters_share_ * static_cast<double>(i - 1) / static_cast<double>(n));
            step_weight_ = (1 - pre_) * fighters_share_ / static_cast<double>(n);
            fraction_ = step_start_;
            if (n > 1) fighters_of_ = detail_ = of_text(std::to_string(i), std::to_string(n));
        }
    } else if (line.word == "shared") {
        importer_ = true;
        step_ = line.text.empty() ? i18n::tr("step.shared", "Updating what the added characters share") : line.text;
        if (kind_ == Kind::kRemove) {
            // Made first, without the ones going (the packs go after it); or, once they are gone and none is left,
            // deleted at once.
            step_start_ = removed_ ? std::max(fraction_, at(kRemoveShared)) : at(0);
            step_weight_ = removed_ ? 0 : (1 - pre_) * kRemoveShared;
        } else {
            // After the fighters (the rest of the bar); alone (import_character.py --only-shared), the whole bar.
            step_start_ = at(fighters_ ? fighters_share_ : 0);
            step_weight_ = 1 - step_start_;
        }
        fraction_ = step_start_;
    } else {
        step_ = line.text.empty() ? line.word : line.text;
        if (!importer_) {
            // Before the importer's own (the Windows worker gets the C compiler, numpy and Pillow first, said part by
            // part, in bytes): a small share at the start of the bar, each part half of what is left of it.
            pre_ = kPreSteps;
            unit_ = line.word == "tools" ? Unit::kMB : Unit::kCount;
            begin_part(0, pre_, true);
        }
    }
}

std::vector<std::string> last_words(std::string_view output, size_t count) {
    std::vector<std::string> lines;
    while (!output.empty() && lines.size() < count) {
        const size_t start = output.rfind('\n');
        std::string_view line = output.substr(start == std::string_view::npos ? 0 : start + 1);
        output.remove_suffix(line.size() + (start == std::string_view::npos ? 0 : 1));
        while (!line.empty() && (line.back() == '\r' || line.back() == ' ')) line.remove_suffix(1);
        if (line.empty() || line.front() == ' ' || line.front() == '\t' || line.starts_with("guest backtrace") ||
            report(line)) {
            continue;
        }
        lines.emplace(lines.begin(), line.substr(0, 300));
    }
    return lines;
}

} // namespace launcher
