# Plan — Distrava

_Living document. Updated at the end of every piece of work. Last update: 2026-12-28._

**See it visually:** open `docs/roadmap.html` in a browser. It is generated from
this file (`python scripts/build_roadmap.py`), so the two never disagree.

How to read this file:
- **Status:** ✅ done · 🔨 in progress · ⏭ next · ⬜ not started · 🔬 needs research first
- **Source** (for every rule the app follows):
  **[R]** research — a rule id from `research/training-rules.md` ·
  **[Y]** your decision ·
  **[S]** written in the coach spec, no source given yet ·
  **[A]** an assumption made while building — must be confirmed or replaced

---

## 1. What we want to achieve

A private desktop app for a runner who also trains in the gym. Your data stays on
your machine: no accounts, no subscriptions, no cloud.

- **Specialist in running + gym**, plus the foundations under every sport:
  strength, stretching, mobility, meditation.
- **Not for beginners or the unmotivated.** The value is: knowing where to go
  next, answering exercise doubts, and insights about your running.
- **Built for you first, others later.** No onboarding or packaging work yet,
  but nothing personal is hard-coded, so it can be shared one day.
- **Training advice must be backed by research.** See §2 and §4.

## 2. Principles (apply to every feature)

| Rule | Source |
|---|---|
| Training advice needs a rule from the research file [R]; your own preferences are fine labelled [Y]; assumptions [A] never ship as advice | [Y] |
| Research rule parameters are config with ranges, not hard-coded constants | [R] research file, "How to read" |
| Data stays local; the only network call allowed is the AI provider you choose | [Y] |
| The AI never computes numbers — code calculates, the AI only explains | [Y] |
| You own the plan: nothing changes without your confirmation | [S] |
| No pressure: no streaks on coach screens, no red "missed" states | [S] |
| Numbers show at most 2 decimals, everywhere | [Y] |
| Every blocking action shows a loading state | [Y] |
| HR zones in five distinct colours | [Y] |
| Test first, then code (TDD) | [Y] |
| Build order: M1 → M2 → M3 up to #21, then the coach (M4) until it can plan a week with you (8a agent loop, then 8b season planning), then back to the rest of M3 (#22, #23, #11), which needs it to be tested | [Y] 2026-10-21 (was M1 → M2 → M3 → M4) |
| The API key lives only in the OS keychain (macOS through the built-in `security` tool; on the iPhone the iOS Keychain, this device only, not in backups — 2026-12-01; `keyring` for other systems when the app is shared). With no keychain the coach stays off — the key is never saved anywhere else | [Y] 2026-10-21 |
| Every AI call is recorded with its tokens and an estimated cost, and shown in Settings | [Y] 2026-10-21 |
| Personal facts (sex, birth year) are set only by you. Your training profile (runs per week, gym days, split, goal, experience) can be set by you or created and changed by the AI coach — with your confirmation | [Y] 2026-10-20 |
| Focus now: Distrava on your phone (M5) with what already works, iOS first; Android waits. The phone app runs the same Python code (Briefcase), no rewrite | [Y] 2026-12-01 |
| Phone and desktop layouts are kept separate: same routes, data and coach, but the phone gets its own templates and CSS with its own positions and UI; desktop pages are not squeezed to fit | [Y] 2026-12-01 |
| The phone is the home of your data; the Mac app becomes a development tool, with no two-way sync for now | [Y] 2026-12-01 |
| Builds reach your phone through TestFlight (Apple Developer Program); workouts arrive from Apple Health by themselves, in the background too, as part of the MVP | [Y] 2026-12-01 |
| Open source under the MIT licence | [Y] 2026-12-01 |

## 3. Roadmap

Milestones are the ones you set on GitHub on Oct 9. Rule ids (RULE-…) point to
`research/training-rules.md`. #N is the GitHub issue for that row
(Fernando12filho/distrava); every open row has one.

### M1 — Trust the data
_Your imports are complete and every date, time and distance is right._

| Status | Feature | Notes |
|---|---|---|
| ✅ | Apple Health, GPX and CSV import | Phase 1 |
| ✅ | Duplicate detection; a second watch doesn't double distance | Phase 1 |
| ✅ | Regression net: alarms if any existing number changes | 2026-10-18 |
| ✅ | Activities shown and counted in local time, not UTC | 2026-10-19 |
| ✅ | Activity list date filter in local time | 2026-10-20; end date now inclusive, bad dates give a clear error |
| ✅ | Re-import guide on the Import page | 2026-10-20; page no longer claims .fit support it doesn't have; time-zone wording corrected |
| ✅ | Find why ~half of runs have almost no heart-rate samples | 2026-10-20: Apple's export itself lacks per-second samples for those workouts; the importer was right |
| ✅ | Average/max HR from the watch's own workout summary; re-import corrects existing activities | 2026-10-20; on your data: 27 activities off by 10+ bpm |
| ✅ | Runs without per-second heart rate: zones, HR chart and split HR hidden, with a note; gaps and jumps noted | 2026-10-20; your runs: 66 hidden, 5 with a gaps note, 46 clean |
| ✅ | Spot-check against Apple Fitness for a few known runs | 2026-10-20: all match |
| ✅ | Winter-time and travel start times are right | 2026-12-28: an export writes every date in the offset of the day it was made, so workouts from the other season read an hour off. The importer now uses each workout's own `HKTimeZone`; importing an export again corrects workouts already there. Checked by importing a real export into a copy of the database: only the offsets changed. The iPhone's Apple Health sync already did this · #16 |
| ✅ | Research: get data from devices into Distrava without a manual export | Shortcuts, Health Auto Export, a small iOS companion; incremental vs full re-import; what leaves the device · decided: the iPhone app reads Apple Health itself (#53, #54) · #7 |

### M2 — Records & dashboard
_What Strava charges for, correct by the research and explained so you can trust it._

| Status | Feature | Notes |
|---|---|---|
| ✅ | Best efforts (400 m → marathon), splits, HR zones | Phase 1 |
| ✅ | Training load (TRIMP / CTL / ATL), race predictions, VO2max estimate | Phase 1 |
| ✅ | Check every metric against research | 2026-10-20 — findings below |
| ✅ | Sex in Settings, used for training load | 2026-10-20; the training profile moved to M4 (you or the coach set it) |
| ✅ | Max HR: Tanaka 208 − 0.7 × age, replaced by your observed max | 2026-10-20; yours: 194 → 190 (observed 178 is lower) |
| ✅ | Resting HR from Apple Health (7-day median) instead of the default 60 | 2026-10-20; yours: 54 after your next re-import |
| ✅ | Training load with sex-specific TRIMP constants, shown as a personal trend | 2026-10-20; RULE-METRIC-03 |
| ✅ | Race predictions: marathon flagged as likely too fast | 2026-10-20; RULE-METRIC-04 (no slower adjustment: the research gives no formula) |
| ✅ | "VO2max" relabelled as a race-equivalent score (VDOT); zones labelled as estimates | 2026-10-20; RULE-METRIC-05, METRIC-01 |
| ✅ | Grade-adjusted pace: removed (D6) — it used an unsupported 3.3 % per 1 % rule and was never shown | 2026-10-20; revisit with Minetti 2002 if wanted |
| ✅ | "What does this number mean?" for each metric, with its rule id | 2026-10-20: training load, race predictions, VDOT, HR zones; a test rejects any source not in the research file |
| ✅ | PR history: Records page with every improvement per distance | 2026-10-20; linked from Recent PRs · #8 |
| ✅ | Impossible best efforts removed (distance logged in chunks read as sprints) | 2026-10-20; e.g. 400 m 0:18 → 1:34, 1K 3:02 → 4:30; your PR table needs a one-time recompute · #6 |
| ⬜ | Dashboard: agree the 3–5 questions it answers at a glance, then redesign around them | e.g. load this week, recent PRs, run vs gym balance; follows the design handoff · #9 |

### M3 — Gym & foundations
_The gym side gets the same depth as running._

| Status | Feature | Notes |
|---|---|---|
| ✅ | Exercise catalog: 40 exercises, muscle groups, equipment | built for the coach |
| ✅ | Log a gym session: sets, reps, weight, reps in reserve | 2026-11-10 (your call): optional, folded on a finished session and created only when you start it (DS-11). 2026-10-20: a gym session on the board now matches the day's strength import; each exercise starts as its planned sets × reps and you change anything (reps, weight, reps in reserve, add/remove sets). "Hard set" only when you enter ≤ 3 in reserve (RULE-LOAD-03) · #18 |
| 🔨 | Session effort (sRPE) after every run and lift | Works; **UI to redo later, issue stays open** (2026-10-21). 2026-10-20: a 0–10 "How hard was the whole session?" on every activity page and on a matched coach session (same value); shows easy/moderate/hard and load = rating × minutes; kept on re-import. RULE-LOAD-01 · #19 |
| ✅ | Retire the catalog's easy/moderate/hard labels: effort comes from what you did | 2026-10-21: the 40 exercises no longer carry a fixed label; the board's "Load" bars are gone; your database drops the old column on next start (custom exercises kept). Hard = your session rating or reps in reserve. RULE-LOAD-04 · #20 |
| ✅ | Weekly hard sets per muscle group | 2026-10-21: Coach page, beside the week — hard sets per muscle group, in how many sessions, and "growth" (10+) or "maintenance" (3+) range; sets without reps in reserve are listed as not counted, never guessed. The 10 / 3 bands still need the ACSM 2026 check (#24). RULE-WEEK-02/03 · #21 |
| ✅ | Swap or add an exercise by hand | 2026-11-10: on a planned session, a list of catalog exercises of the same kind, grouped by muscle (DS-11). Reps stay as a suggestion to read; a swap keeps them, an added exercise starts with none. Not yet: creating your own exercise (spec D6) · #45 |
| ✅ | Gym page shows only what a session has, with a heart rate chart | 2026-12-28 (DS-27), phone and Mac: no empty distance, pace or elevation boxes; heart rate over the session's minutes when there are steady readings. Most older sessions have too few readings in Apple's export, so they show no chart. From the research in #10 · #79 |
| ⬜ | Session templates become starting points only — no default split | D3 decided: the coach proposes a 2nd heavy-leg day when your goal calls for it (RULE-WEEK-04), you approve · #22 |
| ⬜ | Strength progress: hard sets per muscle group over the weeks | merged into the weekly hard-sets row; logged weights are kept for later · #23 |
| ✅ | Library: exercises by muscle with how-to, drawings and swaps when a machine is taken, plus ten optional mobility exercises; opens from the menu and from an exercise in the Coach week, on desktop and phone (DS-32) | RULE-MOB-01, 04, 05, 06; `research/exercise-catalog.md` · #85, #11 |
| ⬜ | Mobility, stretching and meditation sessions, with honest claims only | RULE-MOB-01/02/03 · #11 |

### M4 — Coach & trainer
_Spec: `Distrava Coach — Use Cases, Decisions & Test Plan.md`. Resumed 2026-10-21
(paused after step 4 on 2026-10-20): the rest of M3 needs a coach that can plan._

| Status | Feature | Notes |
|---|---|---|
| ✅ | 1. Regression net | listed under M1 |
| ✅ | 2. Data model | weeks → sessions → exercises, check-ins, notes |
| ✅ | 3. Weekly board | Coach page: 7 day columns, add / move / remove sessions, Done / Partial / Skip, edit volumes |
| ✅ | 4. Auto check-in | imported runs/rides offered as "Import matches · Confirm" |
| ✅ | 5. Rebalancer | 2026-10-21: "Week check" on the Coach page — hard-run cap and spacing (RULE-REC-02), same-muscle spacing (REC-01), hard legs before a hard run (REC-04, D4); a run is hard on your rating or heart rate (LOAD-02, D1); each session can be planned easy/hard; a skipped session is dropped and can move only to a free later day that fits (PROG-01). Part 2: after 10+ days off it offers easing the rest of the week to 60–90 % of planned volume, your pick, with one-tap undo (PROG-04, D7); notes running distance 20 % / 30 % above your last 2 weeks (PROG-02); notes more hard runs than suggested (WEEK-01, by count) · #25 |
| 🔨 | Training profile: runs per week, gym days, split, goal, experience | 2026-10-21: editable in Settings ("Training profile" card); empty means not said yet, no default split. Coach-proposed changes come with step 7 previews (#28). Feeds RULE-WEEK-01/02, LOAD-03 · #26 |
| ✅ | 6. Connect an AI provider | 2026-10-21: Anthropic, your own API key in the macOS keychain (never SQLite, logs or the page — only "•••• last 4"); Settings card to save, test (loading state) and remove it; every call recorded with its model, tokens and an estimated cost, with this month / all-time totals. Model per task in config (Haiku 5.5 for the connection test, Opus 5.5 default, with Anthropic's refusal fallback). No new dependencies. Tests use a fake provider and can't reach the network or your keychain · #27 |
| ✅ | 7. Coach tools, preview, undo | 2026-10-21: ask the coach on the Coach page; it can move or remove a session, swap an exercise (same kind only), change a volume or plan easy/hard. Code checks every call (only planned sessions from today on with nothing logged, same limits as editing by hand, no new spacing clash) and sends rejected ones back once; otherwise it says it couldn't. The change shows faded on the board with its reason and the exact before → after lines; Accept or Discard, then Undo restores it exactly. If you edit the week first, accept is refused; once you use a changed session, undo is no longer offered. Any number in the coach's words that it wasn't given is sent back. 2026-10-27: remembers this week's conversation (last 10 turns). Not yet: changing a session's kind (run → ride), notes, profile proposals (#26) · #28 |
| ✅ | User path for goals and planning: a card above the board when no goal is set, then a short setup in the Coach panel (one required question — what you want from training — the rest skippable, each answer saved when given), a strip with the goal and "Week 1 of 12", "Plan this week", a neutral "what's next" when the block ends | Your calls 2026-11-10: goals live on the Coach page, not Settings; setup is the app's own questions, no AI and no key needed; the word "season" stays out of setup; one skippable "anything hurting or to avoid?" question (the coach avoids it, gives no injury advice); equipment stays something you tell the coach. Days, experience, usual distance and what to avoid are the same fields Settings shows. Mockup: `design_handoff_distrava/DISTRAVA Goal Path.mockup.html`. Built 2026-11-10, tests first (DS-13): answers save one at a time, so stopping anywhere keeps them; "Plan this week" sends the coach a fixed request and needs your key. Not yet: dated situation notes, usual distance editable in Settings · AC-21, AC-22 · #29, #42 |
| ⬜ | Phases and revision checks: the goal divided by months into phases (base, build, peak, recover); at the end of each phase code compares planned with done and the coach proposes maintain, adjust or re-plan; a log of what changed and why | From your diagram (2026-11-03). What goes in a phase and the revision thresholds are training advice, so they need research first; until then the strip counts weeks. Comes after 8b · #66 |
| ✅ | 8a. Agent loop: the coach reads what it needs, writes a plan you see live, asks you when something's missing, and checks its own draft before showing it | Like a coding agent, built for training: read tools (any week, history, goals, research rules, exercises by equipment), `check_plan` = the Week check on its draft, `update_plan` (the loading state), `ask_user` with option buttons. Writes still go to one preview you accept or undo. Step and cost caps per request. No web search: advice comes from the research file only. 2026-10-27, slice 1 of 5 done: the coach works in steps — changes build up in one draft, it can read any other week (`get_week`, read-only, never creates a week), and a request stops at 8 steps or $0.25, showing its draft only if it passes the Week check. Slice 4 partly done (#43): the coach's steps show live and stay folded under each answer; its own to-do list (`update_plan`) done 2026-11-03. Slice 2 done: `check_plan` runs the Week check on its own draft — spacing clashes (marked new or already there), hard runs (RULE-WEEK-01), running distance vs your last 2 weeks (RULE-PROG-02) — and the coach is told to fix new clashes before finishing. Your call: adding sessions and drafts over several weeks come next (moved up from 8b), then the rest of 8a. 2026-10-29, slice 3 started: `search_rules` done — the coach looks up rules in `research/training-rules.md` (up to 3, with parameters, sources and caveats, plus popular rules the research rejects); a topic the file doesn't cover answers "not covered"; a rule id the coach cites must be one it looked up. `search_exercises` done: catalog exercises by muscle group, equipment on hand (bodyweight always fits), category, or stand-ins for one exercise. `get_history` done: what you actually did between two dates (up to today, at most 12 weeks), week by week — runs, distance, time, other workouts, load from rated workouts, hard sets per muscle, coach sessions by status — and each workout. 2026-11-03: `update_plan` done — the coach's short to-do list (at most 6 items) shows live above its steps, finished items struck through (DS-09); it never touches the draft and passes the number check. 2026-11-10: `get_goals` done — your goal, where its block stands, your profile and what you haven't said yet; the goal, profile and what to avoid also go with every request (AC-22), history only through tools. `ask_user` done — the coach asks one question with 2 to 4 option buttons (or you type), the request pauses and your answer carries it on with the same draft and the same step and cost limits; an edit you make while it waits wins. 8a's tools are complete · AC-14..18, AC-22 · #42 |
| 🔨 | Coach fixes from your first phone test | 2026-12-29: answer buttons keep the chat at its newest message; planning shows its steps in Chat; the plan button goes once the coach's plan is on the week (DS-29); "See preview" opens it (DS-30); back returns to the page you came from (DS-31). Next: seen on your iPhone · #83 |
| ✅ | 8b. Plan toward your season goal: main + season goal, situation notes (travel, equipment, little time) with dates, add sessions, drafts over several weeks | 2026-10-27, moved up (your call): the coach can add sessions to this week (`add_session`, checked like a manual add; volumes only from your past weeks or your words, never chosen by the AI; new sessions count in the spacing check; accept creates them, undo removes them exactly). Drafts over several weeks done: one request plans this week and up to 4 ahead; each change names its week; the preview shows on every week it touches; accept writes all or none (an edit in any of its weeks blocks it) and undo restores them all, byte-for-byte (AC-20). 2026-11-10: goal with an end date done (see the user path row). Situation notes (#63), the Week check by running time (#64) and distances from your own runs (#65) done 2026-12-31. Situation is never a fixed setting: you say it or the coach asks. Volumes from your recent weeks replace the 8 km default. RULE-WEEK-01..04, PROG-02, PROG-04; D2 decided 2026-10-29: by time. Goals on the Coach page, not Settings (your call 2026-11-10, replaces 2026-10-29). AC-19, AC-20 · #29 |
| ✅ | 9. Import a trainer's PDF plan | 2026-12-31: attach a PDF in the coach's message box (DS-34). The app takes out the text (pypdf), the coach copies it into the week with the same checked tools, and you accept or undo it. Every number must be in the plan. Your trainer's days stand even where the Week check would object; it shows after you accept. Interval runs keep their structure in the name and no distance. Not yet: scans and photos (no text to read). Each import may cost up to US$ 0.50. AC-03 · #30 |
| ⬜ | 10. Post-workout check-in + trainer export | RULE-CHECK-01/02; decision D8 · #31 |
| ⬜ | 11. Exercise Q&A and fact check | answer + confidence + basis · #32 |
| ⬜ | 12. Connect your own AI agent (MCP) | #33 |

### M5 — On your phone
_Distrava runs on your iPhone from the same Python code, with phone-made screens. iOS first; Android once iOS works. MVP (2026-12-01): on your phone through TestFlight, your history on it, workouts from Apple Health arriving by themselves, your choice of AI._

| Status | Feature | Notes |
|---|---|---|
| ✅ | Spike: the app runs inside an iPhone app | 2026-12-01, iOS simulator (iPhone 17): Briefcase packages `app/` unchanged; a small shell (`mobile/distrava`) starts Flask on the phone's own 127.0.0.1 and shows it in a web view. On a copy of your data the dashboard is up 2.3 s after launch; both run charts draw; the coach streams sentence by sentence. App 100 MB (Python 50, libraries 19, system modules 28, Distrava 0.9). Spike-only: a fake coach, and a start-page/probe option for checking without tapping · #46 |
| ✅ | Phone layouts, separate from desktop | Own templates and CSS for the phone, chosen when the phone app asks; first dashboard, activity, Coach (board as a day list, chat full screen), from a design mock first. 2026-12-01: clickable mockup `design_handoff_distrava/DISTRAVA Phone.mockup.html`, all 11 proposals approved (DS-14 … DS-24). Built so far: the phone shell (bottom tabs, large titles, no native title bar), Today, More, Activities (chips, rows by week, older workouts loading as you scroll — 2026-12-03, #60) and a run (stats grid, one chart at a time, zones bar, splits, best efforts, effort); and Coach (Week / Chat switch, days as a list, a bottom sheet per session with status, move, easy/hard, exercises, effort and set logging, week check and hard sets in one line, full-screen chat with streaming, the Coach tab pulsing on every page while the coach works). Screens without a phone design (Import, Records, Settings) open inside the shell. Not on the phone yet: the run's route map; set logging works but has no phone design · #47 |
| ✅ | A run on the phone shows its route; late routes are picked up | 2026-12-28 (DS-28): the Mac's drawing, above the charts; a run without GPS says so. Each sync looks again for the route of runs, rides and walks from the last 7 days that have none, since the watch can save it after the workout. Working on your iPhone · #81 |
| ⬜ | Phone designs for Import, Records, Settings, set logging | They open inside the phone app but have no phone design yet · #74 |
| ✅ | Your API key on the phone | 2026-12-01: in the iOS Keychain (save, read back after a restart, remove — checked on the simulator), trusted certificates bundled for the coach's HTTPS call, the real coach instead of the spike's fake one · #49 |
| ✅ | MVP 1. On your iPhone through TestFlight, updates arrive by themselves | Your existing developer team and TestFlight record, a release script on the Mac: build number, archive, automatic signing with your Xcode login (an App Store Connect API key optional), upload; internal testing, no App Review. 2026-12-01: `scripts/release_ios.py` and `docs/ios-release.md` ready; the app builds for a real iPhone (unsigned check, 94 MB); ships as version 2.0 of your existing app `com.fernandomelo.distrava` (HealthKit already set up); MIT licence added. First build uploaded 2026-12-01 (`202612012003`) after two account fixes on your side (Xcode login renewed, App Store Connect record created); next: you in the internal testing group, Automatic Updates on · #51 |
| 🔨 | MVP 3a. Apple Health: new workouts on open and pull-to-refresh | 2026-12-03 built: connect once on Today, then syncs on opening and coming back to the app (at most every 5 min), on a pull at the top of Today or Activities, and from More → Sync now (DS-25). Read-only. Only what's new since the last sync is read (HealthKit anchor, kept in the database); a workout already there from an export, or logged by the phone and the watch at once, is skipped. A synced workout is built by the same code as an export import and checked equal to it. On the simulator: the real HealthKit answers and its permission sheet shows our text. 2026-12-04: first iPhone try said "couldn't sync"; the bridge's way of reading values was wrong on any device, now checked on the Mac against real HealthKit objects; a failed sync shows its full error on More with Copy details. Then the app closed by itself soon after opening, sooner on Activities: the first sync read years of workouts at once. Now 25 at a time, each batch kept; a sync the phone cut off isn't restarted by itself (More: Try again). Left: your iPhone with real workouts (TestFlight) · #53 (on hold 2026-12-28, your call: workouts arrive; the page can still say "syncing…" after a finished sync) · 2026-12-31: the page no longer stays on "syncing…": each question to Apple Health has its own reply, permission is remembered, and the page asks again after a lost answer. Waiting for your check on the iPhone |
| 🔨 | MVP 3b. Apple Health in the background: workouts arrive before you open the app | 2026-12-31 built: the watch saving a workout wakes the app, which reads it and tells iOS within 20 s. A locked phone can refuse to show Health data; then the workout comes at the next wake or when you open the app, with no error shown. Checked in the simulator as far as it goes; a real wake only happens on an iPhone, so it waits for your check · #54 |
| ⬜ | MVP 4. Choose your AI: Claude, GPT, an OpenAI-compatible endpoint or a local model | Key per provider in the keychain; research whether account sign-in is officially offered first; subscriptions the legitimate way through #33 (MCP) · #55 (sign-in answered 2026-12-28: not allowed for Claude, so your API key stays; offered by ChatGPT for open-source apps, for later #67; GPT #68, compatible or local #69) |
| 🔨 | Open source: MIT licence, README, no personal data in the repo | Licence done 2026-12-01 · #56 (README #70, personal figures #71) |
| ✅ | More says which version is on the phone | 2026-12-28: branch, commit, day and TestFlight build number at the end of More (DS-26), recorded by the release script · #75 |
| ⬜ | Android | Same code; needs Google's Android SDK licence accepted by you, then Health Connect for workouts · #72 |
| ⬜ | Release script reads the App Store Connect key settings from `.env` | An expired Xcode login stopped an upload on 2026-12-04 · #73 |

## 4. Rules the app uses today, and where they come from

| Rule | Used in | Source |
|---|---|---|
| HR zones as % of heart-rate reserve (Karvonen), labelled as estimates | zones, time in zone | [R] RULE-METRIC-01 |
| Max HR: your setting, else the higher of 208 − 0.7 × age and the highest HR held ≥ 5 s | settings, zones, load | [R] RULE-METRIC-02 (Tanaka 2001) |
| Training load = TRIMP with constants for your sex (male ones while not set) | dashboard | [R] RULE-METRIC-03 (constants are expert opinion) |
| Resting HR: your setting, else the median of Apple Health's last 7 daily readings, else 60 | zones, load | [R] RULE-METRIC-01 |
| Fitness / fatigue as 42 / 7-day averages | dashboard | [R] RULE-METRIC-03 — convention; fine as a personal trend |
| Race prediction: Riegel, exponent 1.06; marathon shown with a "likely too fast" caution | dashboard | [R] RULE-METRIC-04 |
| VDOT shown as a race-equivalent score, not VO2max | dashboard | [R] RULE-METRIC-05 |
| Heart-rate gaps over 30 s and jumps over 15 bpm/s are flagged | activity detail | [R] RULE-METRIC-07 (thresholds are expert opinion) |
| Under 50 % of a workout with heart rate: zones, HR chart and split HR hidden; under 90 %: a gaps note | activity detail | [Y] D10; thresholds from your data, which clusters above 90 % or below 50 % |
| Average / max HR come from the watch's own workout summary | everywhere | [Y] fix for Apple's sparse exports, 2026-10-20 |
| Best-effort distances mirror Strava | records | [Y] |
| A best effort can't include a gap over 15 s that covers more than 2× the run's typical speed | records, PRs | [A] from your data, pending your OK |
| Match an import to a session: same type, same day, ±25 % | coach | [Y] proposed by me, you approved |
| A workout one day off asks instead of matching, unless a session of that type was already ticked off on the workout's own day, or the workout fits its own day's session in another week | coach | [Y] proposed by me, you approved; refined 2026-11-10 |
| A session ticked off by hand can link to a matching workout from the same day, with one tap | coach | [Y] 2026-11-10 |
| Sets count toward the week only while their session stands as done or partial | coach, history | [Y] 2026-11-10 |
| No fixed easy / moderate / hard per exercise: "hard" comes only from your session rating or reps in reserve | catalog, coach | [R] RULE-LOAD-04 (retired 2026-10-21) |
| Session effort: your 0–10 rating; load = rating × minutes; ≤ 2 easy, 3–4 moderate, ≥ 5 hard (cut-offs are the scale's labels, a convention) | activity page, coach | [R] RULE-LOAD-01 |
| A logged set is "hard" only when you enter ≤ 3 reps in reserve; without an entry it is neither | gym log | [R] RULE-LOAD-03, RULE-LOAD-04 |
| A gym session matches a strength workout (traditional or functional) on the same day, whatever its length | coach | [Y] 2026-10-20: the plan, not the import, says what was done |
| Tracking sets is optional; when started it copies the plan, set by set; editing the plan later never changes it, and an exercise with logged sets can't be removed | gym log | [Y] 2026-11-10 (was automatic, 2026-10-20) |
| Hard sets per muscle per week: 10+ is the growth range, about 3 maintains | coach | [R] RULE-WEEK-02 (Schoenfeld 2017; pending the ACSM 2026 check, #24) |
| Any number of sessions per muscle is fine; only the weekly total is compared | coach | [R] RULE-WEEK-03 (Schoenfeld 2019) |
| Each exercise counts toward its one catalog muscle group (no partial credit for helper muscles) | coach | [A] simplest count; the research gives no rule for it |
| A run is hard on your rating ≥ 5 or 10+ min above 85 % of heart-rate reserve; nothing recorded → its planned easy/hard; neither → never clashes | coach week check | [R] RULE-LOAD-02, RULE-LOAD-04 + D1 (cut-off unvalidated, boundary an estimate) |
| At most 2 hard runs a week, 48 h apart | coach week check | [R] RULE-REC-02 (weak) |
| 48 h before a muscle group is trained hard again (full body overlaps every group) | coach week check | [R] RULE-REC-01 (expert opinion) |
| No hard legs (legs, glutes, full body) in the 24 h before a hard run | coach week check | [R] RULE-REC-04 + D4 (expert opinion, low confidence) |
| Sessions have a day but no time: the day before counts as within 24 h | coach week check | [A] needed to apply the hour rules to day-only sessions |
| A skipped session is dropped; it may move only to a free later day that breaks no spacing rule | coach week check | [R] RULE-PROG-01 — a design choice, no study (said on screen) |
| This week's running distance (imported so far + planned to come) vs the mean of the last 2 weeks: noted above +20 %; no 10 % cap. A planned run over 10 % longer than the longest of the last 30 days is noted too | coach week check | [R] RULE-PROG-02 (weak–moderate; Buist 2008 found the 10 % rule changed nothing) |
| After 10+ days without a workout, offer easing the rest of the week to 60 / 70 / 80 / 90 % of planned volume (run distance, ride time, gym sets; never reps); undo restores it | coach week check | [R] RULE-PROG-04 + D7 (you choose; thresholds are judgement calls) |
| The hard share of the week's running time is shown; a note when it's over 20 % and there is more than 1 hard run. A run counts whole, as hard or easy | coach week check, `check_plan` | [R] RULE-WEEK-01, by time (D2) |
| A new running day starts at your middle run of the last 4 weeks, to the nearest 0.5 km; with no recent runs the distance stays empty. Planned runs use that same middle pace for their minutes | adding a run, coach week check | [Y] our choice, not advice (#65) |
| The coach's training advice comes only from `search_rules` over the research file; it names the rule id, can't cite one it didn't look up, and says "not covered" when the file has nothing | coach agent | [R] the research file itself (AC-18) — no web search, no general knowledge |
| Session templates (one leg day in the gym split) | coach | [R] RULE-WEEK-04 — runners need 2 strength days with heavy legs — review (M3) |
| A coach change touches only planned sessions from today on with nothing logged; it may not add a spacing clash (clashes already there are left to the Week check) | coach proposals | [A] my design choice for "you own the plan" — confirm; the spacing check reuses RULE-REC-01/02/04 |
| Suggested reps per exercise come from the session templates (e.g. pull-up 4 × 5) | coach | [A] no source yet — topic H question 8 asks for rep ranges; until then the coach may only reuse them, never choose new ones |
| Default volumes (e.g. running day = 8 km) | coach | [A] no source — derive from your recent weeks (M4). On your data it makes this week's plan 65 % above your last 2 weeks |

## 5. Research

Received 2026-10-20: `research/training-rules.md` — 30 rules, from the prompt in
`research/PROMPT.md`. Your profile block was blank, so rules marked
"depends_on" wait for the profile (M2).

| Status | Topic | What it decides |
|---|---|---|
| ✅ | A. What makes a session "hard" — RULE-LOAD-01..04 | effort tracking (M3), rebalancer |
| ✅ | B. Recovery and spacing — RULE-REC-01..04 | rebalancer, planner |
| ✅ | C. A sensible week — RULE-WEEK-01..05 | planner, templates (M3) |
| ✅ | D. Skipped sessions and progression — RULE-PROG-01..04 | rebalancer, dashboard |
| ✅ | E. Metrics already shown — RULE-METRIC-01..07 | M2 fixes |
| ✅ | F. Mobility, stretching, meditation — RULE-MOB-01..03 | M3 |
| ✅ | G. Post-workout check-in — RULE-CHECK-01..02 | M4 step 10 |
| ⬜ | ACSM 2026 resistance-training update (replaces the 2009 stand) | check before the weekly hard-sets view · #24 |
| ✅ | Recovery alerts by effort, and how recovered you feel — RULE-REC-05, RULE-CHECK-03 (REC-01, 02 and 04 now cite measured recovery) | 2026-12-29; not built in the app yet · #86 |
| ✅ | Exercise catalog: each muscle, its main exercise, swaps, level and pictures — `research/exercise-catalog.md` | approved 2026-12-29; in the app as the Library · #85 |
| ✅ | Running and lifting together: benefits, costs, cautions, pairing and skipped sessions — `research/running-and-lifting.md` | rules approved 2026-12-29: RULE-REC-06, 07, WEEK-06, and PROG-01, 02 updated. The week check now notes a planned run over 10 % longer than your longest in 30 days |
| ✅ | Mobility and stretching: what helps, how much, a short library — `research/mobility.md` | rules approved 2026-12-29: RULE-MOB-04, 05, 06, and MOB-01 updated; the exercises are in the Library · #11 |
| ⏭ | H. Goals the research doesn't cover yet: monthly half marathons building to monthly marathons or 30 km, rep ranges per exercise, gaining weight (surplus, rate), running + muscle gain together, height/weight as inputs, weigh-in trends; also covers the ACSM 2026 check (#24) | prompt written 2026-10-20, rewritten around your goal 2026-11-10, waiting for you to run it; needed before the coach can plan your example goal (M4) |

## 6. Decisions needed

From the research file's open questions. Each is asked when its milestone starts.

| Status | Decision | Needed for |
|---|---|---|
| ✅ | D1. "Hard run" without a lab test (decided 2026-10-21: either — your rating ≥ 5, or 10+ min above the estimated threshold zone; RULE-LOAD-02) | M4 rebalancer |
| ✅ | D2. Show the 80/20 easy/hard split by time or by number of runs (decided 2026-10-29: by time — at 3 runs a week a count can't express 80/20; RULE-WEEK-01) | M4 planner |
| ✅ | D3. Leg days (decided: no default split — you or the coach manage it; the coach may propose a 2nd leg day, you approve) | M3 templates |
| ✅ | D4. Gap after hard legs before a hard run (decided 2026-10-21: 24 h, RULE-REC-04) | M4 rebalancer |
| ⬜ | D5. Training-load constants: keep 42/7 days, or fit your own later? | M2 · #17 |
| ✅ | D6. Grade-adjusted pace model (decided: remove it for now) | M2 |
| ✅ | D7. Coming back after a break (decided 2026-10-21: no fixed number — the coach shows you the research options, 60–90 % first week, and you choose each time; RULE-PROG-04) | M4 rebalancer |
| ⬜ | D8. When a check-in disagrees with the watch, does the check-in win? | M4 step 10 |
| ✅ | D9. Choose your sex in Settings (the rest of the profile is set by you or the coach later) | M2 training load |
| ✅ | D10. Runs without per-second heart rate: hide time-in-zones and HR chart (decided: hide) | M1 HR flags |

## 7. Log

| Date | What happened |
|---|---|
| 2026-09-07 | Phase 1 frozen; work moved to a native iOS app |
| 2026-10-09 | Freeze reversed: this Flask app is Distrava again; iOS is a separate project. Milestones M1–M4 set |
| 2026-10-18 | Coach spec written. CLAUDE.md rewritten. Regression net, data model |
| 2026-10-18 | Coach board built (sessions, not exercises, after your mockup feedback) |
| 2026-10-19 | Auto check-in; volume editing; local-time fix |
| 2026-10-20 | Coach paused. Decided: order M1 → M2 → M3 → M4, research-backed advice, built for you first. Research prompt written. This plan and the roadmap page created |
| 2026-10-20 | M1: activity list date filter uses local time; "to" date includes that day |
| 2026-10-20 | Research received. Five metrics on the dashboard conflict with it; fixes added to M2. Coach rules now have sources |
| 2026-10-20 | M1: re-import guide on the Import page; removed the false ".fit" claim |
| 2026-10-20 | M1: checking heart-rate gaps on real data found ~half of runs with almost no in-run samples. Cause unknown (export or importer); investigating |
| 2026-10-20 | M1: cause found in your export — Apple omits per-second samples for some workouts. Importer now uses the watch's own HR summary; re-import fixes existing data |
| 2026-10-20 | M1: runs without per-second heart rate hide their zones and HR chart (D10); gaps and jumps get a note. Rule parameters now live in `app/training_rules.py` |
| 2026-10-20 | You re-imported. Found that Apple's export writes every date in the export-time offset, so the claim "exact time zone from the watch" was wrong; winter/travel hour offset parked as low impact. Spot-check list sent |
| 2026-10-20 | Spot-check: all match — M1 done. M2 started: max HR now Tanaka + observed max (yours 194 → 190); 7-day load 22.51 → 24.01 |
| 2026-10-20 | Observed max repaired (127 → 178, backup kept). Resting HR now read from Apple Health (yours 54). Decided: the training profile is set by you or the coach |
| 2026-10-20 | You re-imported (resting HR 54) and set sex. M2: marathon prediction cautioned, VO2max relabelled VDOT, zones labelled as estimates |
| 2026-10-20 | M2: "What is this?" explanations with rule ids and sources on training load, predictions, VDOT and HR zones |
| 2026-10-20 | D6: unused grade-adjusted pace removed. PR history: Records page with progression chosen |
| 2026-10-20 | Records page built. Found impossible PRs (400 m in 18 s) from chunked distance in 2020–21 exports; a teleport rule removes them and keeps real pauses |
| 2026-10-20 | GitHub synced with this plan: 18 issues created (#16–#33) for every open row; #8, #12, #14 closed as done; #6 moved to M2 |
| 2026-10-20 | Added #7 (device sync research, M1) and #9 (dashboard questions, M2) to this plan |
| 2026-10-20 | M3 started. You set the coach's purpose: it keeps, adjusts or builds your week from your goal, profile and trainer's plan, always with your OK; no default split (D3). Gym log built (#18): sets come from the plan, you correct anything |
| 2026-10-20 | Topic H research prompt written (goals + ACSM 2026 check) |
| 2026-10-20 | Session effort (#19): rate any run or lift 0–10; load and easy/moderate/hard shown with their rule. D1 not needed yet — it only matters for the rebalancer |
| 2026-10-21 | #19 kept open: the effort rating works, but its UI will be redone later. #20 done: the catalog's fixed easy/moderate/hard labels and the board's "Load" bars removed (RULE-LOAD-04) |
| 2026-10-21 | #21 done: weekly hard sets per muscle group on the Coach page, with its rule and sources. Your data has no logged sets yet, so it shows empty until you log a gym session |
| 2026-10-21 | Build order changed (your decision): the coach comes next, since the rest of M3 needs it. Training profile (#26) in Settings; next is the rebalancer (#25), which needs D1, D4, D7 |
| 2026-10-21 | D1 (either signal), D4 (24 h) and D7 (coach offers options, you choose) decided |
| 2026-10-21 | AI provider connected (#27): Anthropic key in the macOS keychain, Settings card with test and spend totals; no API call made yet — waiting for your key |
| 2026-10-21 | Rebalancer done (#25): ease back in after a break (your pick, with undo), distance-jump and easy/hard notes. On your data: this week's plan is 21 km against a 12.72 km average (+65.11 %), mostly from the 8 km default per running day |
| 2026-10-22 | UI: the left bar can be hidden. Collapsed, it becomes a slim rail with the "DSV" mark (green S) and a button to bring it back; the choice is remembered |
| 2026-10-22 | Dev: `scripts/screenshots.py` screenshots every page on a throwaway database (Playwright, dev-only via `requirements-dev.txt`), so UI changes are checked by eye before review |
| 2026-10-22 | Your design calls: the collapsed rail shows page icons with tooltips (DS-02); screenshots use a read-only copy of your real database; design decisions live in the Design System file, section 05 (DS-01 DSV mark, DS-02 rail) |
| 2026-10-22 | Sidebar opens and closes smoothly: contents fade, the width glides, contents fade back in (~0.45 s). Instant if macOS "reduce motion" is on |
| 2026-10-22 | Dashboard opens with Today (DS-03): your coach week's sessions for the day, every exercise with sets × reps; a tile opens it on the Coach board. On your data: Thu shows Legs & Glutes (skipped) and Chest & Triceps (planned) |
| 2026-10-22 | Coach page (DS-04): asking the coach no longer reloads the page (your message shows at once, then the reply); the Coach panel closes to a rail like the left bar; day columns stop spilling (the week scrolls sideways below 100px a day); on a narrow window the panel opens over the board instead of below it |
| 2026-10-21 | Rebalancer, part 1 (#25): sessions can be planned easy/hard (your choice over guessing from the exercise); the Coach page checks the week's spacing and offers fitting days for a skipped session. On your data: no clashes; your skipped Thursday legs day has no free later day, so it is dropped |
| 2026-10-27 | Found why the coach never answered: all 6 requests on 10-22 were rejected by Anthropic (HTTP 400) and the reason was thrown away. Rejections now show Anthropic's reason. The reason: the easy/hard tool listed its choices in a form Anthropic's strict check refuses (an enum beside "string or null"); rewritten in the accepted form, with a test so it can't come back. Your call: no change of direction (local-first stays; online database, logins and iPhone are future talk); focus is finishing the MVP and polishing the UI. The coach plans toward a main + season goal; situation (travel, equipment, time, skipped days) comes from you or the coach asks |
| 2026-10-27 | First real coach conversation worked (3 calls, about $0.05). Found it forgot its own options: every message started a new conversation. Now the coach hears this week's last 10 turns (your request, its reply, and whether you accepted, discarded or undid a change); only the latest message carries the week, so it never reasons from an old board. Errors are left out |
| 2026-10-27 | Your call: the coach becomes an agent, like a coding agent but for training. Step 8 split: 8a agent loop (reads, plans live, asks you, checks its own draft; #42), then 8b planning toward your season goal with situation notes and multi-week drafts (#29). Spec updated: UC-16/17, AC-14..20, 4 new test files |
| 2026-10-27 | 8a slice 1: the coach works in steps instead of one shot. Changes collect in a draft across steps; it can read any other week; it finishes by replying without a tool. Limits per request: 8 steps or $0.25 (my default — yours to change); on a limit it shows its draft only if that draft passes the Week check. A simple change now takes 2 calls (the change, then the coach finishing) |
| 2026-10-27 | 8a slice 2: the coach checks its own draft (`check_plan`) with the same rules as the Week check. Your call: "prepare my next 2 weeks" should work soon, so adding sessions and multi-week drafts (8b) come next, before the rest of 8a |
| 2026-10-27 | The coach can add sessions: shown dashed as PROPOSED, created on accept, removed exactly on undo. Volumes must come from your past weeks or your request — when neither has a number, it asks instead of inventing one |
| 2026-10-27 | "Prepare my next 2 weeks" works: the coach drafts up to 4 weeks ahead in one request, you see it on each week's board and accept or undo it as one. Not checked yet: clashes across the Sunday → Monday boundary between two drafted weeks (each week is checked against the board's previous week) |
| 2026-10-27 | Your calls on the chat (#43): one conversation on every week's page plus "New chat"; Today / Hard sets / Week check move to a strip above the board, so the panel is only chat; panel styled after VS Code's chat; streaming sentence by sentence so the number check still runs before you see anything. Done first: the chat opens at the last message after a reload |
| 2026-10-27 | One coach chat across weeks (#43, DS-05): the same conversation on every week's page; a message asked from another week is labelled with its week, and the coach is told which week each turn came from. "+" in the panel header starts a new chat. Your earlier messages became one earlier conversation on first start |
| 2026-10-27 | Fixed from your test chat: you said "12 kilometers" and the coach gave up, because sessions store metres and 12000 wasn't in your words. Now the code converts numbers you give with a unit (km, k, miles, min, hours) to metres or seconds, so they count as yours; a bare "12" still doesn't become 12 km |
| 2026-10-27 | Option B (#43, DS-06): Today, Hard sets and Week check moved from the Coach panel to a strip above the week; the panel is only chat. On a narrow window the strip wraps to two rows and pushes the week down — a polish item for later |
| 2026-10-27 | Chat restyled after VS Code's chat (#43, DS-07): one message box with the send arrow inside, no resize handle, grows up to about 8 lines; Enter sends, Shift+Enter adds a line (was Cmd+Enter); the coach's replies use the panel's full width |
| 2026-10-27 | The coach's answer streams (#43, DS-08): sentence by sentence as it's written, each one shown only after the number check passes (an invented number never reaches the screen); its steps (week read, change made, check run) appear live as app-written lines and stay folded under the answer. Without streaming (no JavaScript), asking works as before |
| 2026-10-29 | Your calls: D2 is by time (80/20 as share of running time); season goals are edited in Settings and shown above the board; today's work stacks on PR #44 (branch `m4-read-tools-42`) |
| 2026-10-29 | 8a: the coach can look up the research (`search_rules`). It gets up to 3 matching rules with their parameters, sources and caveats, plus popular rules the research rejects ("never more than 10 %"). Rarer words weigh more, so "creatine for runners" answers "not covered" instead of every running rule. A rule id in its words must be one it looked up, or the answer goes back for correction, like the number check. Rules without a source say so ("none found"). One number in the file was rounded for the 2-decimal rule (RR 0.315 → 0.32). Its step reads "Looked up the research: RULE-REC-02, …" |
| 2026-10-29 | 8a: the coach can find exercises that fit (`search_exercises`): by muscle group, the equipment you have on hand (bodyweight always fits), category, or stand-ins for one exercise — e.g. legs with dumbbells only gives walking lunge and calf raise; stand-ins for bench press with dumbbells give dumbbell bench, incline dumbbell press and push-up. Nothing fitting says so, and the coach is told not to name exercises outside the catalog. Its step lists what it found |
| 2026-10-29 | 8a: the coach can read your history (`get_history`): between two dates, up to today and at most 12 weeks. Every week is listed, empty ones too, so a break shows. Each week: runs, running distance and time, other workouts, load (rating × minutes, RULE-LOAD-01 — rated workouts only, plus how many are unrated), hard sets per muscle, coach sessions by status; then each workout. All computed by existing code, at most 2 decimals. On a copy of your data: Oct 5 week 15.34 km over 3 runs, Oct 12 week 10.09 km over 2; most workouts have no effort rating, and logged gym sets have no reps-in-reserve, so they count as unrated. Its step reads "Read your history, Oct 05 – Oct 18" |
| 2026-11-03 | Release: `dev` fast-forwarded into `main` and pushed (1048 tests pass); #43 closed, PR #44 merged with it. Branches kept: `main` (prod), `dev`, and one working branch, `m4-agent-plan-42`; the five merged branches were deleted here and on GitHub |
| 2026-11-03 | 8a: the coach shows its own to-do list while it works (`update_plan`, DS-09): a short numbered list above its steps, finished items struck through. Its words are the coach's, so the number check applies; a bad list costs no retry. It disappears once the answer is saved — it is only the loading state |
| 2026-11-03 | Fixed the gap noted on 2026-10-27: when one request drafts two weeks in a row, the later week is checked against the earlier week's drafted Saturday and Sunday, e.g. hard legs on Sunday then a tempo on Monday is now caught (RULE-REC-04). What counts as a new clash is still judged against the board |
| 2026-11-10 | Bug pass (#45), after an import was offered to the wrong day: tests now replay real sequences, and a simulator builds watch exports and runs them through the real import. Eleven bugs fixed: imports offered to a neighbouring day (also across Sunday/Monday); sets of undone sessions still counting; removing an exercise deleting logged sets; Save rewriting a planned distance (8.25 → 8.2); undoing the easing erasing later edits; wipe linking sessions to the wrong workouts; a skipped session keeping its import; pounds drifting; three URLs crashing; chart data over 2 decimals |
| 2026-11-10 | Your calls: sets and weight are optional (DS-11); reps are a suggestion, you change the exercise, not the numbers (swap and add by hand); the coach's card shows only the decision and Undo moves to the chat (DS-10); workouts with no session show on their day, Newer/Older between activities (DS-12); a half-written chat message survives moving around. Topic H rewritten around your goal, with rep ranges added |
| 2026-11-10 | Goal path designed with a clickable mockup (new user and existing user). Your calls: only the first question is required; "season" is hidden in setup; months with phases once research supports it, weeks until then; the coach always gets a small block (goal, profile, this week) and fetches history with its tools; injuries are one skippable question. Your memory diagram compared with the app: phases, revision checks and a change log are not built and became their own row. Tests written before any code: goal setup, goal routes, goal context and `get_goals`, `ask_user` (AC-17, AC-21, AC-22) |
| 2026-11-10 | Built from those tests: goal setup on the Coach page (the app's questions, no AI), the goal strip with "Week 1 of 12", "Plan this week", `get_goals`, the goal sent with every request, and `ask_user` with option buttons. On a copy of your data: your Settings goal is offered to keep, your 2 runs and 4 gym days are prefilled, 12 weeks runs until Feb 01 |
| 2026-11-11 | You reported the coach stopping when you change page. Your data showed it never stopped: every request saved its answer. The page didn't know a request was still running, so coming back showed nothing and "Plan this week" was still there; on 2026-11-10 at 13:42 a second plan started 5 seconds after the first and replaced it. Now the server knows a request is running: coming back shows "Coach is working" with its steps and the answer appears without a reload; a second request is refused until the first is done |
| 2026-12-01 | Your calls: Distrava on your phone next, iOS first, by packaging the code we have (Briefcase), with phone layouts kept separate from desktop. Spike (#46) passed on the iOS simulator: the unchanged app runs inside an iPhone app, your data (a copy) opens in 2.3 s, charts draw and the coach streams. Found: building inside the iCloud-synced Desktop breaks Apple's code signing, so build output lives in `~/Developer/distrava-build` (the repo's `build` is a link to it). Android paused at Google's SDK licence, your call to accept later |
| 2026-12-01 | Phone mockup approved (P1–P11 → DS-14 … DS-24). First slice built: the phone app asks for the phone layout and gets its own templates (`templates/phone/`, `phone.css`) while desktop pages stay exactly as they were; bottom tabs, large titles with the native bar hidden, Today (today's session first, then your goal, week, calendar, volume, latest) and More. Settings, Import and Records open inside the phone shell until they get their own design. Checked on the iOS simulator with a copy of your data |
| 2026-12-01 | Phone layouts, rest of the approved mockup: Activities grouped by week (DS-17); a run with one chart at a time (DS-18); Coach with a Week / Chat switch, days as a list (DS-19), a bottom sheet for each session instead of drag and hover (DS-20), week check and hard sets folded into one line (DS-21), and a full-screen chat; while the coach works the Coach tab pulses on every page and the Week shows a banner (DS-22). The chat reuses the desktop's streaming code unchanged. All checked on the iOS simulator with a copy of your data |
| 2026-12-01 | PR #48 opened into `dev` (iPhone app + phone layouts). Then the keychain bridge (#49): on the iPhone your API key lives in the iOS Keychain, for this device only and never in backups, through the same save / remove in Settings; errors refuse rather than save it anywhere else. The phone app now uses the real coach; Python on iOS has no list of trusted certificates, so one ships with the app (113 loaded). Checked on the simulator with a made-up key: saved, still there after a restart, removed. "Test connection" was not pressed, so no call was made. Settings on the phone says "iOS Keychain" and "this phone" |
| 2026-12-01 | Your calls: the MVP is on your phone through TestFlight (Apple Developer Program), the phone is the home of your data, workouts arrive from Apple Health on their own, in the background too, and the code is MIT. Issues #51–#56. Step 1 ready on my side: a release script (tests, build, sign with an App Store Connect API key, upload; build number = UTC time) and the setup guide `docs/ios-release.md`; the app builds for a real iPhone; then, on your note that TestFlight already works for the native app: these builds go to that same record, `com.fernandomelo.distrava`, as version 2.0, signed with your Xcode login, so no new key or record is needed. Note: the repo is public, and this log holds some of your health figures (to clean up under #56) |
| 2026-12-01 | First Distrava 2.0 build uploaded to TestFlight (`202612012003`). On the way: Xcode's saved Apple login had expired (you renewed it), and App Store Connect had no record for `com.fernandomelo.distrava` because the native app was installed from Xcode (you created it). The release script now signs with your Xcode login (API key optional) and names both causes if they come back |
| 2026-12-03 | Your first TestFlight bugs, each now caught by a browser test at iPhone size (`tests/test_phone_browser.py`). (1) On the Coach page no tap worked — tabs, Send, session rows, week arrows — because the Week / Chat switch caught every tap: it looked for `data-pane`, and the page itself carries `data-pane` (#58). (2) Long pages stopped short, their last 30–80 px under the tab bar: the desktop stylesheet fixes the page's height, so the room left for the tab bar never added to the scroll; fixed on all 8 phone pages (#59). Your call: Activities on the phone loads older workouts as you scroll ("Loading…" while it comes), no more Newer / Older pages; a week split across two loads stays one group (#60). Checked in a headless browser, not yet on your iPhone |
| 2026-12-03 | Apple Health sync on the phone (#53). Same code as an export import builds each workout (stream, duplicate key, HR summary), so a synced run equals the same run imported from `export.zip` — checked with simulated workouts. Only new workouts are read (HealthKit's anchor, kept in the database, so bringing another database over starts afresh); a failed sync keeps its place and the next one finishes; resting HR stays current; nothing is read before you allow it. Your phone: Today asks once ("Connect Apple Health"), then syncs on opening and coming back (at most every 5 min), on a pull at the top of Today or Activities, and from More → Sync now (DS-25); new workouts appear on their own at the top of the page. iPhone side: a bridge to HealthKit (read-only: workouts, heart rate, distance, routes, resting HR, each workout's own time zone), the HealthKit entitlement with background delivery for #54, and the sentence iOS shows when asking; the release script now applies both. On the simulator the real HealthKit answered and showed its permission sheet with our sentence; it has no workouts, so the full path waits for your iPhone |
| 2026-12-04 | First Health build: archived fine, then App Store Connect refused the upload — any app with the HealthKit entitlement must carry the "update Health data" sentence too, even one that only reads. Added, saying Distrava never writes; iOS shows it only to apps that ask to write, so your permission sheet stays read-only. The release script now names this cause and the fix |
| 2026-12-04 | Your first sync on the iPhone said "couldn't sync". Found without the phone: the bridge to Apple Health is plain Python (rubicon), so I ran the same version on the Mac against real HealthKit and CoreLocation objects. Four reads were wrong on any device: the number of workouts in an answer and every date's time came back as functions, not values (so every sync stopped on its first answer), as did the phone's own time zone, and a route point's latitude and longitude have no names. All four fixed, with tests that run on real Apple objects on the Mac (`tests/test_ios_healthkit_objc.py`; rubicon added to the dev tools, Mac only). An error inside HealthKit's answer used to leave the sync waiting 2 minutes; it now fails at once with the real reason. And for next time: a failed sync keeps its full error (the traceback) — More shows "Last sync stopped: …" with Show details and Copy details (DS-25), and the same text goes to the phone's system log, readable in Console.app with the iPhone plugged in. Not yet checked: the queries on a real iPhone |
| 2026-12-04 | Build `202612041901` uploaded (an Xcode login lapse first stopped the upload; your call: an App Store Connect API key, settings in `.env`, to do). On the iPhone the app then closed by itself soon after opening — sooner if you went straight to Activities — and started over each time. Crash reports not read yet. Your call, without waiting for them: (1) the sync reads Apple Health 25 workouts at a time and keeps its place after each batch, so years of history no longer arrive at once and a sync cut off partway continues where it stopped; (2) no crash loop: a sync the phone cut off isn't started again by itself — Today says "last sync didn't finish", More offers Try again, a pull retries. Apple's upload warnings: build with Xcode 27 before April 2027; the missing debug symbols for Python's parts only make crash reports inside Python's own code less readable |
| 2026-12-27 | GitHub tidied so you can work one issue a day. Closed #7, #28, #42, #46 and #47 (built or decided). Split the big ones: #29 into #63–#65, #55 into #67–#69, #56 into #70–#71. New: goal phases #66, Android #72, release key #73, remaining phone designs #74. Still open on purpose: #10 (what Apple Health records for gym sessions) and #51 (do updates install by themselves?). Local `main` and `dev` caught up; five merged branches, three old worktrees and a duplicate stash removed; PR #48 closed, its work was already in `main` |
| 2026-12-28 | Your call: `dev` is the version on your phone, `main` the stable one, updated from `dev`. Apple Health (PR #62) merged into `dev`; the build on your phone until now came from that branch. More now says which branch, commit and build is running (#75, DS-26). You reported the sync sometimes showing "syncing…" forever: recreated in four tests, fixes still to be agreed (#53) |
| 2026-12-28 | Your calls: Apple Health on the phone (#53) on hold, since workouts arrive; bringing the Mac history over (#52) dropped. Start times fixed (#16). #10: what Apple Health records for gym sessions is written on the issue; what the gym page should show is yours to choose |
| 2026-12-28 | Gym page (#79): your picks were the empty boxes and the heart rate chart; showing the logged sets there was left out. You asked where a run's route comes from: the watch's GPS, through the export or the phone's Apple Health sync. The Mac draws it; the phone's run page has no map yet (#74) |
| 2026-12-28 | Your calls: merge #78 and #80, test on the phone, leave the Mac database alone for now (its start times stay as they are until an export is imported again). Route map and late routes built (#81) |
| 2026-12-28 | Released to your iPhone and working. Closed #10, #16, #51, #75, #79 and #81. Next, your call: how the coach connects to an AI (#55, #33) |
| 2026-12-28 | Your call (#67): Claude keeps using your own API key, since Anthropic doesn't allow plan sign-in in other apps; ChatGPT sign-in stays an option for #68. You are testing the coach yourself now |
| 2026-12-29 | Your first coach test on the phone: 11 findings. The four bugs and the preview link are fixed (#83). Still to do: reasons under each session, a history page for questions and cost, and research on sets and reps, muscle balance and exercise pictures |
| 2026-12-29 | You approved recovery alerts as rules once checked: citations confirmed, two more studies added, so "to failure" is 72 h with a range up to 96 h (#86). Your direction: the app tracks, organizes, gives ideas and insights, and alerts when a muscle may need recovery; a skipped session is normal |
| 2026-12-29 | Exercise research (#85): machines and free weights give similar results, so preference decides; squats leave out the hamstrings; levels are our judgement. Draft catalog written for your review. Your muscle map idea is saved for later (#88) |
| 2026-12-29 | You approved the exercise catalog. Your direction: mobility is a suggestion and a library, never mandatory, and the app should also teach. Drafted the research on running with lifting and on mobility; one study questions our weekly distance note (RULE-PROG-02) |
| 2026-12-29 | You approved the nine rules and asked to start building. Step 1: the rules are in the research file, a long single run is noted before you do it, and the weekly distance note no longer says "big jump". Step 2 is the exercise and mobility library |
| 2026-12-29 | Step 2: the Library is in the app, with 24 new strength exercises and 5 new mobility ones. The swap list on the Coach week starts with good swaps. The coach is told mobility is only planned when you ask |
| 2026-12-31 | Your call: #29, #30, #53 and #54 now. #53 fixed first, since background sync uses the same code |
| 2026-12-31 | #54 built: new workouts are read in the background, and coming back to the app shows how many arrived |
| 2026-12-31 | #64 and #65 built (part of #29): the easy/hard split is by running time, and new running days start from your own recent runs instead of 8 km |
| 2026-12-31 | #63 built, the last open part of #29: tell the coach about a trip, your equipment or little time, with dates. It is saved when you accept, shows on those weeks only, and you can remove it (DS-33) |
| 2026-12-31 | #30 built: import a trainer's PDF as a previewed week. New dependency pypdf (pure Python, so it also runs on the phone). Tested with made-up plans and the fake provider, not yet with a real plan or a real AI call |
| 2026-12-31 | iPhone icon and launch picture: your drawing (`mobile/icons/distrava.svg`), cropped to a square. A new icon or library needs one `briefcase update iOS -r --update-resources` before the release |
| 2026-12-31 | You saw only recent workouts on the phone. Likely cause: iOS 27 asks each app's owner to share the past 30 days or everything, and leaves the rest out without an error; an old sync position never brings it later. The app now notices the limit, says where to change it (DS-35), and reads from the start once you share more. The next sync after this update also reads everything once more. To check on your iPhone |
| 2026-12-31 | The Mac app shows your icon in the Dock too, while it runs (`mobile/icons/distrava-mac.png`: rounded, with the margin macOS icons have) |

## 8. Waiting on

| Status | Item | Who |
|---|---|---|
| ✅ | Run the research prompt, save `research/training-rules.md` | you |
| ✅ | Point me to your Apple Health `export.zip` (read-only check of one sparse run) | you |
| ✅ | Re-import `mydata/export 3.zip` on the Import page (about a minute) — fixes HR and times on all activities | you |
| ✅ | Compare the spot-check list with the Fitness app | you |
| ✅ | OK to repair your observed max HR in `data/fitness.db` (127 → 178, after a backup)? | you — done |
| ✅ | Re-import `mydata/export 3.zip` once more, to pick up your resting HR (54) | you |
| ⏭ | Decision D9: your profile, before M2 starts | you |
| ⏭ | OK the teleport rule, and a one-time recompute of your PR table (backup first)? | you |
| ✅ | Sync the GitHub issues with this plan | done 2026-10-20 |
| ✅ | OK to add topic H to `research/PROMPT.md` | you — added 2026-10-20 |
| ⏭ | Paste your Anthropic key in Settings → AI coach and press Test connection (costs well under $0.01). Then delete the key from `strava-copy/.env`; optionally create a fresh key and revoke the old one, since it sat in plain text since July | you |
| ⏭ | Test the coach with real requests and note any answer that feels wrong | you |
| ⏭ | Run the topic H follow-up prompt (end of `research/PROMPT.md`), save it as `research/training-rules-H.md` | you |
| ⏭ | Try Apple Health on your iPhone: after the next TestFlight build, Today → Connect Apple Health → Turn On All → Allow; your workouts since your last export should appear. Tell me what's missing or doubled | you |
| ✅ | Release `dev` to your iPhone and check the route and the gym page | you — done 2026-12-28 |
| ✅ | Board access for the GitHub token (`project` scope) | you — done 2026-12-27 |
| ✅ | Review the phone mockup (open `design_handoff_distrava/DISTRAVA Phone.mockup.html`): approve, change or drop P1–P11 | you — all approved 2026-12-01 |
| ⬜ | Android, when we get there: accept Google's Android SDK licence (Briefcase asks on `briefcase create android`) | you |
| ✅ | Before the app goes on your own iPhone: free Apple ID or the $99/year developer account? | you — developer account, 2026-12-01 |
| ✅ | First iPhone release: Team ID in `~/.zshrc`, Xcode signed in, App Store Connect record, `scripts/release_ios.py` outside ai-jail | you — uploaded 2026-12-01 |
| ⏭ | TestFlight: add yourself to an internal testing group, accept the invite, turn on Automatic Updates; then tell me how the first launch went | you |
| ✅ | Issues #7 and #9: add them to this plan | you — added to M1 and M2 |
| ✅ | Push branch `coach-board` — already merged into `main`, which is pushed | — |
