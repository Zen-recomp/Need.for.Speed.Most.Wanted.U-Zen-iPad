// The characters' card (launcher/app/characters.cpp's show_characters,
// outfits_line, game_section, dlc_section and fighter_row): Tekken 7,
// Tekken 8 and Steam as the importer finds them, what is missing to import,
// each game's characters and Tekken 7's DLC.

#include "builders.h"
#include "rules.h"

#include <algorithm>
#include <cstdio>

namespace launcher::model {

Line install_hint(const Distro& distro, const std::vector<Package>& packages, const std::string& what,
                  const std::string& fallback) {
    if (image_based(distro)) return text_line(image_based_hint(what), Tone::kDim, true);
    const std::string command = install_command(distro, packages);
    if (command.empty()) return text_line(fallback, Tone::kDim, true);
    Line l;
    l.kind = Line::Kind::kCommand;
    l.text = command;
    Action copy;
    copy.id = "copy:" + command;
    copy.icon = Icon::kCopy;
    copy.flat = true;
    copy.tooltip = tr("game.copy", "Copy");
    copy.describe.title = tr("game.copy_command", "Copy the command");
    copy.describe.more.push_back(command);
    l.actions.push_back(copy);
    return l;
}

namespace {

Action button(std::string id, std::string label, bool enabled, std::string why = {}, std::string tooltip = {}) {
    Action a;
    a.id = std::move(id);
    a.label = std::move(label);
    a.enabled = enabled;
    a.tooltip = std::move(tooltip);
    a.why = enabled ? std::string() : std::move(why);
    a.describe.title = a.label;
    a.describe.why = a.why;
    return a;
}

std::string task_why(const std::string& then) {
    return refusal_sentence(tr("common.task_running", "Another task is running"), then);
}
std::string wait_add() { return tr("chars.wait_add", "Wait for it to end, then add characters."); }
std::string wait_remove() { return tr("chars.wait_remove", "Wait for it to end, then remove characters."); }
std::string wait_update() { return tr("chars.wait_update", "Wait for it to end, then update characters."); }
std::string wait_outfits() { return tr("chars.wait_outfits", "Wait for it to end, then change outfits."); }

// Tekken 3's disc image chosen, or another (the in-app browser, then chosen_copy).
Action choose_tekken3(const Facts& facts) {
    const ChosenCopy& c = facts.status->tekken3;
    Action a = button("choose-tekken3", c.chosen() ? tr("chars.change_disc", "Change Disc Image…")
                                                   : tr("chars.choose_disc", "Choose Disc Image…"),
                      true);
    a.describe.title = tr("chars.tekken3_disc", "Tekken 3 disc image");
    a.describe.explain = tr("chars.tekken3_disc_explain",
                            "Your own Tekken 3 (Europe, SCES-01237) disc image: a .cue with its .bin, a .bin or an "
                            ".iso. Its characters' moves, model and voice are read from it when they are added.");
    a.describe.path = c.found ? c.path : std::string();
    return a;
}

// What a character added or updated only up to its last step shows: their pack is made, what all share is not yet.
std::string unshared_text() {
    return tr("chars.update_unshared", "Adding or updating them was stopped before the select screen was made again: "
                                       "Update finishes it.");
}

// Why a Tekken 3 fighter is to update for his look: his look switch set to the other one, the 3DS image chosen, or no
// longer.
std::string look_update_text(const Facts& facts, const Fighter& f) {
    if (f.look != kLook3ds)
        return tr("chars.update_look3ds", "Made with their Tekken 3 look: updating them gives them their look from the "
                                          "3DS game image chosen.");
    return !facts.look3ds_use && !facts.look3ds_copy.empty()
               ? tr("chars.update_look_switched", "Made with their look from the 3DS game, and their Tekken 3 look is "
                                                  "chosen: updating them gives it to them.")
               : tr("chars.update_look_tekken3", "Made with their look from the 3DS game, whose image is no longer "
                                                 "chosen: updating them gives them back their Tekken 3 look.");
}

// The 3DS game's image for a Tekken 3 character's other look: chosen, or another; Forget when one is chosen.
std::vector<Action> look3ds_actions(const Facts& facts) {
    const ChosenCopy& c = facts.status->look3ds;
    std::vector<Action> out;
    Action a = button("choose-3ds", c.chosen() ? tr("chars.change_3ds", "Change 3DS Image…")
                                               : tr("chars.choose_3ds", "Choose 3DS Image…"),
                      true);
    a.describe.title = tr("chars.look3ds", "3DS look");
    a.describe.explain = tr("chars.look3ds_explain",
                            "Optional: your own decrypted image of {game} (a .3ds, .cci or .cxi). Gon is then added "
                            "with his model, pictures and voice from it, keeping his Tekken 3 moves. Encrypted images "
                            "cannot be read: no keys are ever used.",
                            {{"game", c.title.empty() ? std::string("Gon: Baku Baku Baku Baku Adventure") : c.title}});
    a.describe.path = c.found ? c.path : std::string();
    out.push_back(a);
    if (c.chosen()) {
        // (Named in full: in Tekken 3's group header it stands beside the two Choose buttons.)
        Action forget = button("forget-3ds", tr("chars.forget_3ds", "Forget 3DS Image"), true);
        forget.flat = true;
        forget.describe.title = forget.label;
        forget.describe.explain = tr("chars.forget_3ds_explain", "Gon is made with his Tekken 3 look again the next "
                                                                 "time he is added or updated.");
        out.push_back(forget);
    }
    return out;
}

// A Tekken 3 character with another look, his disc image readable: his look switch (look:tekken3, look:3ds, the
// look an import gives him now checked) and the 3DS game's image that look is read from (its panel's copies of the
// TEKKEN 3 header's Choose / Change and Forget). Choosing a look keeps it (launcher.ini look3ds_use); added with the
// other look, they are updated to it at once (LauncherModel::chosen_look), so a look that cannot be had now - the
// 3DS one without a readable image, any while a task runs, the other one while their update cannot run - is disabled
// with why.
void look_switch(const Facts& facts, const Fighter& f, FighterRow& r) {
    const ImporterStatus& s = *facts.status;
    const std::string wanted = wanted_look(facts);
    for (const char* look : {kTekken3, kLook3ds}) {
        const bool other = std::string_view(look) == kLook3ds;
        std::string why;
        if (other && !s.look3ds.found)
            why = facts.look3ds_copy.empty() ? tr("chars.look3ds_first", "Choose your 3DS image first.")
                  : facts.status_loading     ? tr("chars.look3ds_checking", "Your 3DS image is being checked…")
                  : s.look3ds.error.empty()  ? tr("chars.look3ds_unreadable", "Your 3DS image cannot be read.")
                                             : s.look3ds.error;
        else if (facts.task)
            why = task_why(tr("chars.wait_look", "Wait for it to end, then change their look."));
        else if (f.added() && f.look != look) {
            // (pressing it updates them: as their Update would)
            if (f.newer)
                why = tr("chars.pill_newer_explain", "Made by a newer version of Golden Fist Launcher: the game leaves "
                                                     "them out until it is updated.");
            else
                game_usable(facts, f.game, &why);
        }
        Action a = button(std::string("look:") + look, other ? std::string("3DS") : std::string(game_name(kTekken3)),
                          why.empty(), why);
        a.kind = ActionKind::kSwitch;
        a.checked = wanted == look;
        a.describe.title = tr("chars.look_title", "{name}: look", {{"name", f.display}}); // (a refusal's title)
        r.looks.push_back(a);
    }
    r.look_copies = look3ds_actions(facts);
}

// Why an import button of a game is disabled, when nothing else says: the
// task, the game, what the button's own rule says.
std::string game_why(const Facts& facts, const std::string& game) {
    std::string why;
    if (facts.task) return task_why(wait_add());
    if (!game_usable(facts, game, &why)) return why;
    return {};
}

FighterRow fighter_row(const Facts& facts, const Fighter& f, bool usable) {
    FighterRow r;
    r.name = f.name;
    r.display = f.display;
    const bool task = facts.task.has_value();
    const std::optional<bool> owned = owns(facts, f);
    const bool choosable = outfits_choosable(f, owned);
    if (choosable || (f.outfits > 0 && f.added())) {
        Action o;
        o.id = "outfits:" + f.name;
        o.label = tr("chars.outfits", "Outfits");
        o.kind = ActionKind::kCheck;
        o.checked = choosable ? wants_outfits(facts, f) : f.outfits_added;
        o.enabled = choosable && !task;
        const long long count = f.outfits;
        o.tooltip = !f.added() || f.update
                        ? trn("chars.outfits_make", count,
                              "Also make their {n} outfit for the costume chooser: adding them takes much longer",
                              "Also make their {n} outfits for the costume chooser: adding them takes much longer")
                    : !choosable ? (f.outfits_added ? tr("chars.outfits_has", "Their pack has their outfits")
                                                    : tr("chars.outfits_none", "Their pack has no outfits"))
                    : f.outfits_added
                        ? tr("chars.outfits_untick", "Their pack has their outfits: untick, then Update, to remove them")
                        : trn("chars.outfits_tick", count, "Tick, then Update, to add their {n} outfit (it takes much longer)",
                              "Tick, then Update, to add their {n} outfits (it takes much longer)");
        o.why = o.enabled ? "" : task ? task_why(wait_outfits()) : o.tooltip;
        o.describe.title = tr("chars.outfits_title", "{name}: outfits", {{"name", f.display}});
        o.describe.state = o.checked ? tr("common.on", "On") : tr("common.off", "Off");
        o.describe.explain = o.tooltip;
        o.describe.why = o.why;
        r.outfits = o;
    }
    if (f.outdated) {
        r.pill = Pill{tr("chars.pill_older", "Older version"), PillKind::kWarn,
                      tr("chars.pill_older_explain",
                         "Made by an older version: the game leaves them out until they are added again.")};
    } else if (f.newer) {
        r.pill = Pill{tr("chars.pill_newer", "Newer version"), PillKind::kWarn,
                      tr("chars.pill_newer_explain", "Made by a newer version of Golden Fist Launcher: the game leaves "
                                                     "them out until it is updated.")};
    } else if (f.update && !(f.stand_in && !addable(facts, f) && !f.only_unshared())) {
        r.pill = Pill{tr("chars.pill_update", "Update ready"), PillKind::kWarn,
                      f.only_unshared() ? unshared_text()
                      : f.stand_in ? tr("chars.update_stand_in",
                                      "They fight with Heihachi's moves: updating them gives them their own.")
                      : f.look_update ? look_update_text(facts, f)
                      : f.without_subtitles
                          ? tr("chars.update_subtitles", "Their intro and win subtitles could not be saved from Tekken "
                                                         "7 when they were added (Steam was not running): updating "
                                                         "them adds them.")
                      : f.partial_subtitles
                          ? tr("chars.update_languages", "Their intro and win subtitles in the game's other languages "
                                                         "are saved from Tekken 7 by an update; Steam must be running.")
                          : tr("chars.update_older", "Made by an older version: they are in the game, and updating "
                                                     "them gives them what this version adds.")};
    } else if (outfits_changed(facts, f)) {
        r.pill = f.outfits_added ? Pill{tr("chars.pill_outfits_remove", "Outfits to remove"), PillKind::kWarn,
                                        tr("chars.outfits_remove_explain", "Update them to remove their outfits.")}
                                 : Pill{tr("chars.pill_outfits_add", "Outfits to add"), PillKind::kWarn,
                                        tr("chars.outfits_add_explain", "Update them to add their outfits.")};
    } else if (f.stand_in) {
        r.pill = Pill{tr("chars.pill_heihachi", "Heihachi's moves"), PillKind::kNeutral,
                      tr("chars.heihachi_explain",
                         "They fight with Heihachi's moves until their own can be saved (see above).")};
    } else if (f.added() && newer_on_main(facts, f.name)) {
        const std::string& branch = facts.caps.branch_updates ? facts.windows.branch : std::string();
        r.pill = branch.empty()
                     ? Pill{tr("chars.pill_newer_main", "Newer on main"), PillKind::kNeutral,
                            tr("chars.newer_main_explain", "Main has an update for them: it comes with the next release.")}
                     : Pill{tr("chars.pill_newer_on", "Newer on {branch}", {{"branch", branch}}), PillKind::kNeutral,
                            tr("chars.newer_on_explain", "{branch} has an update for them: Update the launcher, then them.",
                               {{"branch", branch}})};
    } else if (f.installed) {
        r.pill = Pill{tr("chars.pill_added", "Added"), PillKind::kOk, {}};
    } else if (f.dlc != 0 && owned) {
        r.state_text = *owned ? tr("chars.owned", "Owned") : tr("chars.not_owned", "Not owned");
    }

    const auto remove_button = [&](const std::string& id) {
        const std::string why = removable(facts, f);
        // (What refuses Update refuses Remove too: the importer, Python 3 or the installed game missing, or a game it
        // cannot read, from which what the others share is made again.)
        const std::string blocked = remove_blocked(facts);
        Action b = button(id, tr("chars.remove", "Remove"), !task && why.empty() && blocked.empty(),
                          !why.empty() ? why
                          : task       ? task_why(wait_remove())
                                       : blocked,
                          why);
        b.flat = true;
        b.describe.title = tr("chars.remove_title", "Remove {name}", {{"name", f.display}});
        r.buttons.push_back(b);
    };
    // (Only what all share to make again: their game is not read, so it need not be usable now.)
    const bool finishing = finishes_shared(facts, f);
    const auto add_button = [&](const std::string& text, const std::string& title) {
        const bool can = addable(facts, f);
        const bool ready = usable || finishing;
        const std::string tip = !ready || finishing ? ""
                                : !owned            ? unknown_owned_why(facts, f)
                                : can               ? ""
                                                    : not_addable_why(facts, f);
        std::string why = tip;
        if (why.empty() && !ready) why = game_why(facts, f.game);
        if (why.empty() && task) why = task_why(wait_add());
        if (why.empty() && finishing) can_import(facts, &why); // (why stays empty when it can run)
        Action b = button("fighter:" + f.name, text, ready && !task && can && why.empty(), why, tip);
        b.describe.title = title;
        r.buttons.push_back(b);
    };
    if (f.outdated || f.update || outfits_changed(facts, f)) {
        remove_button("remove:" + f.name);
        if (owned != false || finishing) {
            if (f.outdated)
                add_button(tr("chars.add_again", "Add Again"),
                           tr("chars.add_again_title", "Add Again {name}", {{"name", f.display}}));
            else
                add_button(tr("chars.update", "Update"), tr("chars.update_title", "Update {name}", {{"name", f.display}}));
        } else {
            r.button_note = tr("chars.not_owned", "Not owned");
        }
    } else if (f.installed) {
        remove_button("fighter:" + f.name);
    } else if (owned != false) {
        add_button(tr("chars.add", "Add"), tr("chars.add_title", "Add {name}", {{"name", f.display}}));
    }
    // (A Tekken 3 character: what to do when the disc image cannot be read, beside Add.)
    if (f.of(kTekken3) && facts.status && !facts.status->tekken3.found) r.buttons.push_back(choose_tekken3(facts));
    if (f.looks && facts.status && facts.status->tekken3.found) look_switch(facts, f, r);
    r.describe.title = f.display;
    r.describe.state = r.pill                  ? r.pill->text
                       : !r.state_text.empty() ? r.state_text
                                               : tr("chars.not_added", "Not added");
    r.describe.explain = r.pill ? r.pill->explain : "";
    if (owned == false) r.describe.more.push_back(tr("chars.dlc_not_owned", "Your Steam account does not own their DLC"));
    return r;
}

// A game's DLC characters (each game's: the old launcher had only Tekken 7's apart).
void dlc_block(const Facts& facts, GameGroup& g, bool usable) {
    const ImporterStatus& s = *facts.status;
    const bool tekken8 = g.game == kTekken8;
    const bool askable = tekken8 ? s.tekken8_usable() : s.tekken7_usable();
    int dlc_count = 0, owned_count = 0, known_count = 0, dlc_outdated = 0, dlc_update = 0;
    for (const Fighter& f : s.fighters) {
        if (!f.of(g.game) || f.dlc == 0) continue;
        ++dlc_count;
        owned_count += owns(facts, f) == true;
        known_count += owns(facts, f).has_value();
        dlc_outdated += f.outdated && owns(facts, f) != false;
        dlc_update += f.update && owns(facts, f) != false;
    }
    if (dlc_count == 0) return;
    const bool known = known_count > 0;
    DlcBlock d;
    d.expander.id = tekken8 ? "dlc:tekken8" : "dlc";
    d.expander.label = tr("chars.dlc", "DLC characters");
    d.expander.kind = ActionKind::kExpander;
    d.expander.checked = facts.dlc_expanded;
    d.expander.describe.title = tr("chars.dlc_title", "{game}'s DLC characters", {{"game", game_name(g.game)}});
    d.pills.push_back({known ? trn("chars.dlc_owned", dlc_count, "{owned} of {n} owned", "{owned} of {n} owned",
                                   {{"owned", owned_count}})
                             : std::to_string(dlc_count),
                       PillKind::kNeutral,
                       {}});
    if (dlc_outdated > 0)
        d.pills.push_back({trn("chars.to_add_again", dlc_outdated, "{n} to add again", "{n} to add again"),
                           PillKind::kWarn, {}});
    if (dlc_update > 0)
        d.pills.push_back({trn("chars.to_update", dlc_update, "{n} to update", "{n} to update"), PillKind::kWarn, {}});
    d.expander.describe.state = d.pills[0].text;

    const Owned& o = facts.owned;
    const std::string owns_text = trn("chars.of_them", owned_count, "{n} of them", "{n} of them");
    Line note;
    if (o.state == OwnedState::kChecking) {
        note.kind = Line::Kind::kSpinner;
        note.text = known ? tr("chars.asking_again", "Asking Steam again which DLC you own (last time: {owns})…",
                               {{"owns", owns_text}})
                          : tr("chars.asking", "Asking Steam which DLC you own…");
        note.tone = Tone::kDim;
        note.small = true;
    } else if ((o.state == OwnedState::kFailed || o.errors.count(g.game)) && askable) {
        const auto failed = o.errors.find(g.game);
        const std::string& why = failed != o.errors.end() ? failed->second : o.error;
        note = text_line(known ? tr("chars.ask_failed_known",
                                    "Steam could not be asked again ({why}). It said last time that your account owns "
                                    "{owns}.",
                                    {{"why", why}, {"owns", owns_text}})
                               : tr("chars.ask_failed", "Which DLC you own is not known: {why}", {{"why", why}}),
                         Tone::kError, true);
    } else if (o.state == OwnedState::kKnown && known) {
        note = text_line(tr("chars.owns", "Your Steam account owns {owns}: only those can be added.",
                            {{"owns", owns_text}}),
                         Tone::kDim, true);
    } else if (known) {
        // (a Tekken 8 one whose moves are saved is added without it)
        note = text_line(s.steam_running ? tr("chars.owned_last", "Your Steam account owned {owns} last time Steam "
                                                                  "was asked.",
                                              {{"owns", owns_text}})
                         : tekken8 ? tr("chars.owned_last_start8", "Your Steam account owned {owns} last time Steam "
                                                                   "was asked. Start Steam and it checks again.",
                                        {{"owns", owns_text}})
                                   : tr("chars.owned_last_start7", "Your Steam account owned {owns} last time Steam "
                                                                   "was asked. Start Steam to add them: it checks "
                                                                   "again.",
                                        {{"owns", owns_text}}),
                         Tone::kDim, true);
    } else if (!s.steam_installed) {
        note = text_line(tr("chars.no_steam", "Which DLC you own is not known: Steam, which tells it, is not "
                                              "installed."),
                         Tone::kDim, true);
    } else if (!askable) {
        note = text_line((tekken8 ? s.tekken8_found : s.tekken7_found)
                             ? tr("chars.asked_through_unusable", "Which DLC you own is not known: Steam is asked "
                                                                  "through {game}, which cannot be used (see above).",
                                  {{"game", game_name(g.game)}})
                             : tr("chars.asked_through_missing", "Which DLC you own is not known: Steam is asked "
                                                                 "through {game}, which is not installed.",
                                  {{"game", game_name(g.game)}}),
                         Tone::kDim, true);
    } else {
        note = text_line(s.steam_running ? tr("chars.owned_unknown", "Which DLC you own is not known yet.")
                                         : tr("chars.start_steam_owned", "Start Steam to see which DLC you own: only "
                                                                         "those can be added."),
                         Tone::kDim, true);
    }
    d.notes.push_back(note);
    d.expander.describe.explain = note.text;
    const auto owned = owned_to_add(facts, g.game);
    std::string why = facts.task ? task_why(wait_add()) : game_why(facts, g.game);
    // (None to add: the first one not added says why, when it is not that it is not owned, as a tile does:
    // "Start Steam: it tells which DLC you own".)
    if (why.empty() && owned.empty()) {
        for (const Fighter& f : s.fighters) {
            if (!why.empty() || !f.of(g.game) || f.dlc == 0 || f.added() || f.newer) continue;
            const std::optional<bool> o = owns(facts, f);
            if (!o) why = unknown_owned_why(facts, f);
            else if (*o) why = not_addable_why(facts, f);
        }
        if (why.empty()) why = tr("chars.no_owned_addable", "No owned DLC character can be added now.");
    }
    d.add_owned = button(tekken8 ? "add-all-owned:tekken8" : "add-all-owned", tr("chars.add_all_owned", "Add All Owned"),
                         usable && !facts.task && !owned.empty(), why);
    d.add_owned.describe.title = tr("chars.add_all_owned_title", "Add All Owned: {what}",
                                    {{"what", d.expander.describe.title}});
    for (const Fighter& f : s.fighters) {
        if (f.of(g.game) && f.dlc != 0) d.rows.push_back(fighter_row(facts, f, usable));
    }
    g.dlc = d;
}

GameGroup game_group(const Facts& facts, const std::string& game) {
    const ImporterStatus& s = *facts.status;
    const bool tekken8 = game == kTekken8;
    const bool usable = game_usable(facts, game);
    const bool task = facts.task.has_value();
    const bool installed_game = facts.install.state == InstallState::kInstalled;
    GameGroup g;
    g.game = game;
    g.heading = tr("chars.heading", "{game}'s characters", {{"game", game_name(game)}});
    g.about = game == kTekken3
                  ? tr("chars.about3", "They join the roster beside the game's own fighters, made from your own Tekken 3 "
                                       "disc image in a minute or two; nothing runs in the background.")
                  : tr("chars.about", "They join the roster beside the game's own fighters. Each takes a few minutes; "
                                      "the first time, {game} runs hidden in the background to save their moves.",
                       {{"game", game_name(game)}});
    int base_count = 0;
    for (const Fighter& f : s.fighters) base_count += f.of(game) && f.dlc == 0;
    if (game == kTekken7 || base_count > 1) {
        const auto base = base_to_add(facts, game);
        std::string why = task ? task_why(wait_add()) : game_why(facts, game);
        // (None to add now: while some are not added yet, the first one's reason, as their own Add says it: Start
        // Steam ...; else all are.)
        for (const Fighter& f : s.fighters)
            if (why.empty() && base.empty() && game != kTekken3 && f.of(game) && f.dlc == 0 && !f.added() && !f.newer)
                why = not_addable_why(facts, f);
        if (why.empty() && base.empty()) why = tr("chars.all_added", "Every character that can be added now is added.");
        Action add_all = button(game == kTekken7 ? std::string("add-all") : "add-all:" + game, tr("chars.add_all", "Add All"),
                                usable && !task && !base.empty(), why);
        add_all.describe.title = tr("chars.add_all_title", "Add All: {what}", {{"what", g.heading}});
        g.head.push_back(add_all);
    }
    if (const auto all = to_remove_all(facts, game); !all.empty()) {
        const std::string blocked = remove_blocked(facts);
        Action remove_all = button("remove-all:" + game, tr("dialog.remove_all", "Remove All"), !task && blocked.empty(),
                                   task ? task_why(wait_remove()) : blocked);
        remove_all.flat = true;
        remove_all.describe.title = tr("chars.remove_all_title", "Remove All: {what}", {{"what", g.heading}});
        remove_all.describe.explain =
            tr("dialog.remove_all_text", "{game} is not installed, so they cannot be added again until it is.",
               {{"game", game_name(game)}});
        g.head.push_back(remove_all);
    }
    if (const std::string other = shared_blocker(facts, game); !other.empty() && installed_game) {
        g.notes.push_back(note_line(Icon::kWarning, shared_needs(other), true));
    }

    std::vector<const Fighter*> outdated, newer;
    for (const Fighter& f : s.fighters) {
        if (!f.of(game)) continue;
        if (f.outdated && owns(facts, f) != false) outdated.push_back(&f);
        if (f.newer) newer.push_back(&f);
    }
    if (outdated.size() == 1)
        g.notes.push_back(note_line(Icon::kWarning,
                                    tr("chars.outdated_one", "{name} was made by an older version and is not in the "
                                                             "game: add them again.",
                                       {{"name", outdated[0]->display}}),
                                    true));
    else if (!outdated.empty())
        g.notes.push_back(note_line(Icon::kWarning,
                                    trn("chars.outdated", static_cast<long long>(outdated.size()),
                                        "{n} character was made by an older version and is not in the game: add them "
                                        "again.",
                                        "{n} characters were made by an older version and are not in the game: add "
                                        "them again."),
                                    true));
    if (newer.size() == 1)
        g.notes.push_back(note_line(Icon::kWarning,
                                    tr("chars.newer_one", "{name} was made by a newer version of Golden Fist Launcher "
                                                          "and is not in the game: update it, then the game, to play "
                                                          "them.",
                                       {{"name", newer[0]->display}}),
                                    true));
    else if (!newer.empty())
        g.notes.push_back(note_line(Icon::kWarning,
                                    trn("chars.newer", static_cast<long long>(newer.size()),
                                        "{n} character was made by a newer version of Golden Fist Launcher and is not "
                                        "in the game: update it, then the game, to play them.",
                                        "{n} characters were made by a newer version of Golden Fist Launcher and are "
                                        "not in the game: update it, then the game, to play them."),
                                    true));

    if (tekken8 && usable) {
        std::vector<const Fighter*> stand_ins, unsaved;
        for (const Fighter& f : s.fighters) {
            if (!f.of(game)) continue;
            if (f.stand_in)
                stand_ins.push_back(&f);
            else if (!f.installed && !f.moveset_saved && owns(facts, f) != false)
                unsaved.push_back(&f);
        }
        const MovesBlock block = moves_block(facts);
        if (!stand_ins.empty()) {
            const auto names = to_update(facts, game, true);
            bool known = true;
            for (const Fighter* f : stand_ins) known = known && f->update;
            const long long count = static_cast<long long>(stand_ins.size());
            const i18n::Args who = {{"name", stand_ins[0]->display}};
            std::string text;
            if (!known) {
                const i18n::Args args = {{"name", stand_ins[0]->display}, {"why", unknown_build()}};
                text = count == 1 ? tr("chars.stand_in_one_unknown",
                                       "{name} fights with Heihachi's moves for now: {why}. A later version of it can.",
                                       args)
                                  : trn("chars.stand_in_unknown", count,
                                        "{n} character fights with Heihachi's moves for now: {why}. A later version of "
                                        "it can.",
                                        "{n} characters fight with Heihachi's moves for now: {why}. A later version of "
                                        "it can.",
                                        args);
            } else {
                text = count == 1 ? tr("chars.stand_in_one", "{name} fights with Heihachi's moves for now: their own "
                                                             "could not be saved from Tekken 8 when they were added.",
                                       who)
                                  : trn("chars.stand_in", count,
                                        "{n} character fights with Heihachi's moves for now: theirs could not be saved "
                                        "from Tekken 8 when they were added.",
                                        "{n} characters fight with Heihachi's moves for now: theirs could not be saved "
                                        "from Tekken 8 when they were added.");
                const std::string then =
                    !names.empty()                ? tr("chars.stand_in_update", "Update to give them their own.")
                    : block == MovesBlock::kSteam ? tr("chars.stand_in_steam", "Start Steam to update.")
                    : block == MovesBlock::kTools ? tr("chars.stand_in_tools", "Install what is missing above to update.")
                    : block == MovesBlock::kRun   ? tr("chars.stand_in_run", "To update: {why}.",
                                                       {{"why", sentence(s.tekken8_run_error)}})
                                                  : "";
                if (!then.empty()) text = tr("common.two_sentences", "{first} {second}", {{"first", text}, {"second", then}});
            }
            Line line = note_line(Icon::kInfo, text, false);
            if (!names.empty()) {
                line.actions.push_back(button("update-stand-ins",
                                              names.size() == 1 ? tr("chars.update", "Update")
                                                                : tr("chars.update_all", "Update All"),
                                              !task, task_why(wait_update())));
            }
            g.notes.push_back(line);
        }
        if (!unsaved.empty() && block != MovesBlock::kNone && block != MovesBlock::kSteam) {
            const std::string fix = block == MovesBlock::kRun
                                        ? s.tekken8_run_error
                                        : tr("chars.fix_install_missing", "install what is missing above");
            const long long count = static_cast<long long>(unsaved.size());
            const i18n::Args args = {{"name", unsaved[0]->display}, {"why", unknown_build()}, {"fix", fix}};
            const std::string text =
                block == MovesBlock::kBuild
                    ? (count == 1 ? tr("chars.unsaved_one_unknown",
                                       "{why}: added now, {name} fights with Heihachi's moves until a later version of "
                                       "it can save their own.",
                                       args)
                                  : trn("chars.unsaved_unknown", count,
                                        "{why}: added now, {n} character fights with Heihachi's moves until a later "
                                        "version of it can save their own.",
                                        "{why}: added now, {n} characters fight with Heihachi's moves until a later "
                                        "version of it can save their own.",
                                        args))
                    : (count == 1 ? tr("chars.unsaved_one", "Their moves cannot be saved from Tekken 8 now: {fix}. "
                                                            "Added now, {name} fights with Heihachi's moves until "
                                                            "updated.",
                                       args)
                                  : trn("chars.unsaved", count,
                                        "Their moves cannot be saved from Tekken 8 now: {fix}. Added now, {n} "
                                        "character fights with Heihachi's moves until updated.",
                                        "Their moves cannot be saved from Tekken 8 now: {fix}. Added now, {n} "
                                        "characters fight with Heihachi's moves until updated.",
                                        args));
            g.notes.push_back(note_line(Icon::kInfo, text, false));
        }
    }

    std::vector<const Fighter*> updates;
    for (const Fighter& f : s.fighters) {
        if (f.of(game) && f.update && !f.stand_in && owns(facts, f) != false) updates.push_back(&f);
    }
    if (!updates.empty()) {
        // (All of them to finish only, their game not read: the button needs no usable game.)
        const bool finishing = std::all_of(updates.begin(), updates.end(),
                                           [&](const Fighter* f) { return finishes_shared(facts, *f); });
        // (One to update for his look alone: that, not a newer version.)
        Line line = note_line(Icon::kUpdate,
                              finishing && updates.size() == 1
                                  ? tr("chars.unshared_one", "Adding or updating {name} was stopped before the select "
                                                             "screen was made again: Update finishes it.",
                                       {{"name", updates[0]->display}})
                              : finishing
                                  ? trn("chars.unshared", static_cast<long long>(updates.size()),
                                        "Adding or updating {n} character was stopped before the select screen was "
                                        "made again: Update finishes it.",
                                        "Adding or updating {n} characters was stopped before the select screen was "
                                        "made again: Update All finishes it.")
                              : updates.size() == 1 && updates[0]->look_update ? look_update_text(facts, *updates[0])
                              : updates.size() == 1
                                  ? tr("chars.updates_one", "{name} was made by an older version: update them to get "
                                                            "what this one adds.",
                                       {{"name", updates[0]->display}})
                                  : trn("chars.updates", static_cast<long long>(updates.size()),
                                        "{n} character was made by an older version: update them all to get what this "
                                        "one adds.",
                                        "{n} characters were made by an older version: update them all to get what "
                                        "this one adds."),
                              true);
        const auto names = to_update(facts, game);
        std::string tip;
        if (usable && !finishing && names.empty() && game != kTekken3) {
            tip = !tekken8                                ? tr("chars.steam_tekken7", "Start Steam: Tekken 7 needs it")
                  : !owns(facts, *updates[0]).has_value() ? unknown_owned_why(facts, *updates[0])
                                                          : not_addable_why(facts, *updates[0]);
        }
        std::string why = !tip.empty() ? tip : task ? task_why(wait_update()) : finishing ? "" : game_why(facts, game);
        if (why.empty() && finishing) can_import(facts, &why); // (why stays empty when it can run)
        line.actions.push_back(button(game == kTekken7 ? std::string("update-all") : "update-all:" + game,
                                      updates.size() == 1 ? tr("chars.update", "Update")
                                                          : tr("chars.update_all", "Update All"),
                                      (usable || finishing) && !task && !names.empty() && why.empty(), why, tip));
        g.notes.push_back(line);
    }

    for (const Fighter& f : s.fighters) {
        if (f.of(game) && f.dlc == 0) g.rows.push_back(fighter_row(facts, f, usable));
    }
    dlc_block(facts, g, usable);
    return g;
}

void outfits_line(const Facts& facts, CharactersView& v) {
    const auto choices = outfit_choices(facts);
    if (choices.empty()) return;
    const bool task = facts.task.has_value();
    size_t wanted = 0, making = 0;
    std::vector<const Fighter*> changed;
    for (const Fighter* f : choices) {
        wanted += wants_outfits(facts, *f);
        making += wants_outfits(facts, *f) && (!f->added() || f->update || !f->outfits_added);
        if (outfits_changed(facts, *f)) changed.push_back(f);
    }
    Action every;
    every.id = "outfits-all";
    every.label = tr("chars.outfits_all", "Import outfits for every character");
    every.kind = ActionKind::kCheck;
    every.checked = wanted == choices.size();
    every.inconsistent = wanted > 0 && wanted < choices.size();
    every.enabled = !task;
    every.why = task ? task_why(wait_outfits()) : "";
    every.tooltip = tr("chars.outfits_all_explain", "Outfits are complete bodies for the in-game costume chooser. "
                                                    "Without them, a character has their default costume.");
    every.describe.title = every.label;
    every.describe.state = every.checked        ? tr("chars.outfits_state_all", "All")
                           : every.inconsistent ? tr("chars.outfits_state_some", "Some")
                                                : tr("chars.outfits_state_none", "None");
    every.describe.explain = every.tooltip;
    every.describe.why = every.why;
    v.outfits_all = every;
    if (making > 0) {
        v.outfits_notes.push_back(note_line(Icon::kWarning,
                                            tr("chars.outfits_warning",
                                               "Importing outfits can drastically prolong adding and updating "
                                               "characters: each outfit is a complete extra body made from your Tekken "
                                               "7's files."),
                                            true));
    }
    if (changed.empty()) return;
    const std::string text =
        changed.size() > 1 ? trn("chars.outfits_change", static_cast<long long>(changed.size()),
                                 "{n} character's outfits change when they are updated.",
                                 "{n} characters' outfits change when they are updated.")
        : changed[0]->outfits_added
            ? tr("chars.outfits_removed", "{name}'s outfits are removed when they are updated.",
                 {{"name", changed[0]->display}})
            : tr("chars.outfits_added", "{name}'s outfits are added when they are updated.",
                 {{"name", changed[0]->display}});
    Line line = note_line(Icon::kUpdate, text, true);
    const auto names = outfits_to_change(facts);
    std::string why_import;
    const bool importable = can_import(facts, &why_import);
    const std::string tip = importable && names.empty() ? not_addable_why(facts, *changed[0]) : "";
    const std::string why = !tip.empty() ? tip : task ? task_why(wait_update()) : why_import;
    line.actions.push_back(button("update-outfits",
                                  changed.size() == 1 ? tr("chars.update", "Update") : tr("chars.update_all", "Update All"),
                                  importable && !task && !names.empty(), why, tip));
    v.outfits_notes.push_back(line);
}

// One button for every game's characters: each game's own and the owned DLC ones, from the games that can be used.
void add_all_owned(const Facts& facts, CharactersView& v) {
    const auto names = all_owned_to_add(facts);
    std::string why;
    if (facts.task) {
        // (The task that runs by its name: often this button's own add, "Adding Gon: wait for it to end.")
        why = facts.task->title.empty() ? task_why(wait_add())
                                        : refusal_sentence(facts.task->title, tr("common.wait", "Wait for it to end."));
    } else if (!can_import(facts, &why)) {
    } else if (names.empty()) {
        why = game_usable(facts, kTekken7) || game_usable(facts, kTekken8) || game_usable(facts, kTekken3)
                  ? tr("chars.all_owned_added", "Every character you own that can be added now is added.")
                  : tr("chars.no_game_usable3", "Neither Tekken 7, Tekken 8 nor a Tekken 3 disc image can be used to "
                                                "add characters now.");
    }
    Action a = button("add-all-owned:all", tr("chars.add_all_owned", "Add All Owned"), why.empty(), why);
    a.describe.title = tr("chars.add_all_owned_every", "Add All Owned: every game's characters");
    a.describe.explain = tr("chars.add_all_owned_explain3",
                            "Adds every character that can be added now: Tekken 7's and Tekken 8's own, the DLC "
                            "characters your Steam account owns, and Tekken 3's once its disc image is chosen.");
    v.add_all_owned = a;
}

} // namespace

CharactersView characters_view(const Facts& facts) {
    CharactersView v;
    const Distro& distro = facts.distro;
    if (facts.importer.empty()) {
        v.early = true;
        v.lines.push_back(text_line(tr("chars.no_importer", "The character importer is missing from this launcher."),
                                    Tone::kError));
        return v;
    }
    if (facts.python.empty()) {
        v.early = true;
        v.lines.push_back(text_line(tr("chars.no_python", "Python 3 is needed to add characters."), Tone::kError));
        v.lines.push_back(install_hint(distro, {Package::kPython, Package::kNumpy, Package::kPillow},
                                       tr("chars.python_packages", "Python 3 with numpy and Pillow"),
                                       tr("chars.install_it", "Install it with your distribution's packages.")));
        return v;
    }
    if (!facts.status) {
        v.early = true;
        if (facts.status_loading) {
            Line l;
            l.kind = Line::Kind::kSpinner;
            l.text = tr("chars.looking3", "Looking for Tekken 7, Tekken 8 and your Tekken 3 disc image…");
            l.tone = Tone::kDim;
            v.lines.push_back(l);
        } else {
            v.lines.push_back(text_line(tr("rules.status_failed", "The importer cannot tell what this PC has: {error}",
                                           {{"error", facts.status_error}}),
                                        Tone::kError));
        }
        return v;
    }
    const ImporterStatus& s = *facts.status;
    if (facts.install.state != InstallState::kInstalled) {
        v.lines.push_back(note_line(Icon::kInfo, set_up_first(facts, true), false));
    }
    if (const std::string older = older_game(facts); !older.empty()) {
        v.lines.push_back(note_line(Icon::kWarning, older, true));
    }

    static constexpr const char* kTekken8Absent = "Tekken 8 is not installed in any Steam library";
    const auto game_fact = [&](const char* id, const char* name, bool usable, bool found, const std::string& path,
                               const std::string& error, const std::string& absent, bool other_usable) {
        Fact fact;
        fact.id = id;
        fact.name = name;
        fact.describe.title = name;
        if (usable) {
            fact.lines.push_back(text_line(path, Tone::kPath));
            fact.describe.path = path;
            fact.describe.state = tr("chars.found", "Found");
        } else if (!found && path.empty() && other_usable) {
            fact.lines.push_back(text_line(tr("chars.not_installed", "Not installed"), Tone::kDim));
            fact.describe.state = tr("chars.not_installed", "Not installed");
        } else {
            std::string text = found ? tr("chars.found_unusable", "Found, but it cannot be used")
                                     : tr("chars.not_installed", "Not installed");
            // (The worker's words in English too: one that found no catalog answers in English.)
            if (!error.empty() && error != absent && !(std::string_view(id) == kTekken8 && error == kTekken8Absent))
                text = tr("chars.fact_error", "{state}: {error}", {{"state", text}, {"error", error}});
            fact.lines.push_back(text_line(text, Tone::kError));
            fact.describe.state = text;
        }
        v.facts.push_back(fact);
    };
    game_fact(kTekken7, "Tekken 7", s.tekken7_usable(), s.tekken7_found, s.tekken7_path, s.tekken7_error, "", s.tekken8_usable());
    // (launcher.py's words for it, in the same language)
    game_fact(kTekken8, "Tekken 8", s.tekken8_usable(), s.tekken8_found, s.tekken8_path, s.tekken8_error,
              tr("worker.tekken8_absent", "Tekken 8 is not installed in any Steam library"), s.tekken7_usable());

    // Tekken 3's disc image and the 3DS game's image for a look, as chosen (nothing looks for them): only with a
    // character of Tekken 3 in the importer.
    const bool tekken3 = std::any_of(s.fighters.begin(), s.fighters.end(), [](const Fighter& f) { return f.of(kTekken3); });
    std::vector<std::string> looks;
    for (const Fighter& f : s.fighters)
        if (f.looks) looks.push_back(f.display);
    const auto copy_fact = [&](const char* id, std::string name, const ChosenCopy& c, std::string none, Tone none_tone,
                               std::vector<Action> actions) {
        Fact fact;
        fact.id = id;
        fact.name = name;
        fact.describe.title = name;
        if (c.found) {
            // (One line, as the games' facts: the path, wrapped where it is long.)
            fact.lines.push_back(text_line(c.path, Tone::kPath));
            fact.describe.path = c.path;
            fact.describe.state = tr("chars.found", "Found");
        } else if (!c.chosen()) {
            fact.lines.push_back(text_line(none, none_tone));
            fact.describe.state = none;
        } else {
            const std::string text = tr("chars.fact_error", "{state}: {error}",
                                        {{"state", tr("chars.cannot_use", "Cannot be used")}, {"error", c.error}});
            fact.lines.push_back(text_line(text, Tone::kError));
            fact.describe.state = text;
        }
        Line buttons;
        buttons.actions = std::move(actions);
        fact.lines.push_back(buttons);
        v.facts.push_back(fact);
    };
    if (tekken3) {
        copy_fact(kTekken3, "Tekken 3", s.tekken3, tr("chars.not_chosen", "Not chosen"), Tone::kWarning,
                  {choose_tekken3(facts)});
    }
    if (tekken3 && !looks.empty()) {
        copy_fact("look3ds", tr("chars.look3ds", "3DS look"), s.look3ds,
                  tr("chars.look3ds_none", "Not chosen (optional): {names} keeps the Tekken 3 look",
                     {{"names", joined(looks)}}),
                  Tone::kDim, look3ds_actions(facts));
    }

    bool unsaved8 = false;
    for (const Fighter& f : s.fighters) unsaved8 = unsaved8 || (f.of(kTekken8) && !f.moveset_saved);
    const bool for7 = s.tekken7_found || !s.tekken8_found;
    const bool for8 = s.tekken8_usable() && unsaved8 && s.tekken8_build_known == true && s.tekken8_run_error.empty();
    const std::string games = for7 && for8 ? tr("common.both_games", "Tekken 7 and Tekken 8")
                              : for8         ? "Tekken 8"
                                             : "Tekken 7";
    Fact steam;
    steam.id = "steam";
    steam.name = "Steam";
    steam.describe.title = "Steam";
    if (!s.steam_installed) {
        steam.lines.push_back(text_line(tr("chars.steam_missing", "Not installed: Tekken 7 and Tekken 8 for PC come "
                                                                  "from Steam"),
                                        Tone::kError));
    } else if (s.steam_running) {
        steam.lines.push_back(text_line(tr("chars.steam_running", "Running")));
    } else if (!for7 && !for8) {
        steam.lines.push_back(text_line(tr("chars.steam_not_running", "Not running"), Tone::kDim));
    } else {
        steam.lines.push_back(text_line(tr("chars.steam_not_running", "Not running"), Tone::kWarning));
        const std::string text =
            for7 && for8 ? tr("chars.start_steam_both", "Start Steam to add characters: Tekken 7 and Tekken 8 need it "
                                                        "the first time, and it tells which DLC you own.")
            : for8       ? tr("chars.start_steam8", "Start Steam to add characters: Tekken 8 needs it the first time, to "
                                                    "save their moves.")
                         : tr("chars.start_steam7", "Start Steam to add characters: Tekken 7 needs it the first time, and "
                                                    "it tells which DLC you own.");
        steam.lines.push_back(text_line(text, Tone::kDim, true));
    }
    steam.describe.state = steam.lines[0].text;
    v.facts.push_back(steam);

    if (!s.game_error.empty() && facts.install.state == InstallState::kInstalled) {
        Fact game;
        game.id = "game";
        game.name = tr("chars.game", "Game");
        game.describe.title = game.name;
        game.lines.push_back(text_line(tr("chars.game_unreadable", "The importer cannot read it: {error}",
                                          {{"error", s.game_error}}),
                                       Tone::kError));
        v.facts.push_back(game);
    }

    if (facts.caps.prerequisites_listed) {
        std::vector<std::string> missing, names;
        std::vector<Package> packages;
        const bool get_packages = (!s.numpy || !s.pillow) && s.packages_gettable && facts.caps.packages_download;
        if (!s.numpy || !s.pillow) {
            missing.push_back(!s.numpy && !s.pillow ? tr("chars.need_both", "numpy and Pillow for Python")
                              : !s.numpy            ? tr("chars.need_numpy", "numpy for Python")
                                                    : tr("chars.need_pillow", "Pillow for Python"));
            if (!get_packages) {
                names.push_back(missing.back());
                if (!s.numpy) packages.push_back(Package::kNumpy);
                if (!s.pillow) packages.push_back(Package::kPillow);
            }
        }
        if (s.gamescope.empty() && (for7 || for8)) {
            missing.push_back(tr("chars.need_gamescope", "gamescope (runs {games} hidden)", {{"games", games}}));
            names.emplace_back("gamescope");
            packages.push_back(Package::kGamescope);
        }
        if (s.pactl.empty() && (for7 || for8)) {
            missing.push_back(for7 && for8 ? tr("chars.need_pactl_both", "pactl (a silent sound output for them)")
                                           : tr("chars.need_pactl", "pactl (a silent sound output for it)"));
            names.emplace_back("pactl");
            packages.push_back(Package::kPactl);
        }
        const bool helper7 = for7 && s.helper.empty(), helper8 = for8 && s.tekken8_helper.empty();
        if (helper7 || helper8) {
            missing.push_back(helper7 && helper8 ? tr("chars.need_mingw_both", "MinGW (builds small helpers for Tekken "
                                                                               "7 and Tekken 8)")
                              : helper8 ? tr("chars.need_mingw8", "MinGW (builds a small helper for Tekken 8)")
                                        : tr("chars.need_mingw7", "MinGW (builds a small helper for Tekken 7)"));
            names.emplace_back("MinGW");
            packages.push_back(Package::kMingw);
        }
        if (s.tekken8_usable() && s.cc.empty()) {
            missing.push_back(tr("chars.need_cc", "a C compiler (builds two small parts of the importer for Tekken 8)"));
            names.push_back(tr("chars.cc", "a C compiler"));
            packages.push_back(Package::kCompiler);
        }
        if (!missing.empty()) {
            Fact needed;
            needed.id = "missing";
            needed.name = tr("chars.missing", "Missing");
            needed.describe.title = needed.name;
            std::string text;
            for (size_t i = 0; i < missing.size(); ++i) text += (i ? "\n" : "") + missing[i];
            needed.lines.push_back(text_line(text, Tone::kWarning));
            needed.describe.state = text;
            if (get_packages) {
                char size[32];
                std::snprintf(size, sizeof size, "%.0f MB", static_cast<double>(s.packages_size) / 1e6);
                Line line = text_line(tr("chars.can_download",
                                         "Golden Fist Launcher can download them for this Python ({size} from PyPI, "
                                         "Python's package index) into a folder of its own: nothing of the system "
                                         "changes.",
                                         {{"size", size}}),
                                      Tone::kDim, true);
                line.actions.push_back(button("get-packages", tr("chars.download", "Download"), !facts.task,
                                              task_why(tr("chars.wait_download", "Wait for it to end, then download "
                                                                                 "numpy and Pillow."))));
                needed.lines.push_back(line);
            } else if ((!s.numpy || !s.pillow) && !s.packages_error.empty()) {
                needed.lines.push_back(text_line(tr("chars.cannot_download", "Golden Fist Launcher cannot download them "
                                                                             "itself: {why}.",
                                                    {{"why", s.packages_error}}),
                                                 Tone::kDim, true));
            }
            if (!names.empty()) {
                needed.lines.push_back(
                    install_hint(distro, packages, joined(names),
                                 tr("chars.install_them", "Install them with your distribution's packages.")));
            }
            v.facts.push_back(needed);
        }
    }
    if (facts.main_news && !facts.main_news->fresh.empty()) {
        std::vector<std::string> names;
        for (const auto& [name, display] : facts.main_news->fresh) names.push_back(display);
        const std::string& branch = facts.caps.branch_updates ? facts.windows.branch : std::string();
        v.news.push_back(note_line(Icon::kInfo,
                                   branch.empty()
                                       ? tr("chars.main_adds", "Main adds {names}: they come with the next release.",
                                            {{"names", joined(names)}})
                                       : tr("chars.branch_adds", "{branch} adds {names}: Update the launcher to get them.",
                                            {{"branch", branch}, {"names", joined(names)}}),
                                   false));
    }

    add_all_owned(facts, v);
    outfits_line(facts, v);

    if (!s.tekken7_found && s.tekken8_found) {
        v.games.push_back(game_group(facts, kTekken8));
        v.games.push_back(game_group(facts, kTekken7));
    } else {
        v.games.push_back(game_group(facts, kTekken7));
        v.games.push_back(game_group(facts, kTekken8));
    }
    if (tekken3) v.games.push_back(game_group(facts, kTekken3));
    return v;
}

} // namespace launcher::model
