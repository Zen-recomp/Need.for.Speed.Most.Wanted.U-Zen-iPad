#pragma once

// The install's steps as the task screen lists them (no SDL): each of the builder's steps (check, extract,
// recompile, compile, link, copy, finish) with its own part done, from the task's log (the builder's @step and
// @progress lines, which the task runner keeps as they came).

#include "facts.h"

#include <string>
#include <vector>

namespace launcher::app {

struct StepLine {
    enum class State { kPending, kCurrent, kDone, kFailed };
    std::string id, name; // "compile", "Compiling" (one word, as the list shows it)
    std::string text;     // the builder's words for it ("Compiling the game's code"), else a longer name
    State state = State::kPending;
    double fraction = 0;  // of this step
    std::string count;    // "1,705 of 2,310", "" when none
    std::string slash;    // the same in a row's room: "1,705 / 2,310"
};

// `ended`: the task is over (`ok`: it succeeded: every step done; else the current one failed, or stopped).
std::vector<StepLine> build_steps(const std::vector<std::string>& log, bool ended, bool ok);
// The step the task is at (or stopped at), 1-based; 0 when none began.
int current_step(const std::vector<StepLine>& steps);

// Whether Home's task screen lists the builder's steps for a task: a Linux install or update (ttt2-build). The others
// show one row with the task's own bar: an add, a remove, and the Windows worker's tasks (Set Up Game, the game's
// Update, More's), whose steps are not the builder's.
bool lists_builder_steps(model::TaskKind kind, bool windows);
// The whole task's part done, one number wherever it is shown (Home's big number, the quit question, the task strip):
// the task's own bar (`fraction`, its steps weighted by how long each takes); all of it once it succeeded.
double home_fraction(bool running, bool ok, double fraction);

} // namespace launcher::app

namespace launcher::app {

// Windows' first start: how far "Start Golden Fist Launcher.cmd --check" is, from its log
// (local\windows-bootstrap.log: its "@step <id> <text>" lines since the last "@step check", curl's progress bar).
struct BootstrapProgress {
    std::string step;      // "check", "download", "verify", "unpack", "ready" ("" none yet)
    std::string text;      // its words ("Downloading Python for the launcher")
    double fraction = -1;  // the whole first start's part done, -1 when not known
    double download = -1;  // the download's own part (curl's last percentage), -1 when none
};
BootstrapProgress bootstrap_progress(const std::string& log);

} // namespace launcher::app
