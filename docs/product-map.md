# Product map — what is written down, what is built, what is tested

_Taken from the repo on 2026-11-10. Use it to draw the diagram and to pick where tests go next._

Status words: **built** · **partly** · **not built**. "Tests" counts tests whose
name carries the acceptance id; a feature can have more tests under other names.

## 1. The eight documents, and where each one lives today

| Document | Exists? | Where | What's missing |
|---|---|---|---|
| Use cases | Yes, coach only | Spec, "Use cases": UC-01 … UC-17 | No use cases for import, activities, records, dashboard, settings, gym log |
| Acceptance criteria | Yes, coach only | Spec, "Desired results": AC-01 … AC-22 | Same gap. Five criteria have no test (section 4) |
| Functional requirements | Scattered | `plan.md` §3 feature rows and §4 rules table | Not numbered, not written as "the app must…", mixed with history |
| Feature specification | Partly | Spec sections for the agent loop and season planning; test-file docstrings for goal setup and ask_user | One page per feature doesn't exist. Behaviour is spread over plan rows, DS-NN notes and tests |
| User stories | No | — | Nothing in "as a runner, I want… so that…" form |
| User flows | One | `design_handoff_distrava/DISTRAVA Goal Path.mockup.html` (goal setup → plan this week) | No flow for import, check-in, asking the coach, accept/undo, gym logging |
| User journeys | No | Your Excalidraw has the long loop (goal → phases → weekly loop → revision) | Nothing written for first day, a normal week, a travel week, end of a block |
| Information architecture | Implicit | The left bar and the routes | No page listing each screen, what's on it and how you get there |

The main finding: **the spec covers the coach (M4) only.** Everything in M1–M3
is built and tested, but it has no use case or acceptance id, so a test there
can't be traced to a requirement.

## 2. Information architecture as built

| Screen | Path | What's on it | Actions |
|---|---|---|---|
| Dashboard | `/dashboard` (`/` redirects) | Today's sessions, training load, calendar, predictions, recent PRs | Open a session on the Coach board |
| Activities | `/activities` | List with type, date range, sort, pages | Open an activity |
| Activity | `/activities/<id>` | Summary, effort rating, route, charts, splits, zones, best efforts | Rate effort, Newer / Older |
| Records | `/records` | PR history per distance | — |
| Coach | `/coach/?week=…&session=…` | Goal strip, Today, Hard sets, Week check, week board, session detail, Coach panel (chat, goal setup, questions) | See section 3 |
| Import | `/import` | Upload, re-import guide | Upload .zip / .gpx / .csv |
| Settings | `/settings` | Profile, training profile, HR zones, AI coach key and spend, wipe | Save, test key, remove key, wipe |
| Routes, Strength, Insights | — | "Soon" in the left bar | — |

Coach page actions (each is a POST): add / move / remove a session, set status,
planned effort, reschedule a skipped one, confirm or link an import, edit
distance or time, swap / add / remove an exercise, start and edit set tracking,
ease the week and undo, answer a goal question, close setup, edit goal, next
goal, ask the coach, new chat, accept / discard / undo a proposal.

## 3. Use cases: built, flow drawn, tested

| Id | Use case | Built | Flow drawn | Criteria | Tests |
|---|---|---|---|---|---|
| UC-01 | Connect AI | built | no | AC-01 | 5 |
| UC-02 | Plan from scratch | partly: add sessions, multi-week, "Plan this week" | yes (goal mockup) | AC-02, 14, 16, 20 | AC-02: 0 · AC-14: 4 · AC-16: 1 · AC-20: 3 |
| UC-03 | Plan from past weeks | partly: the coach can read history | no | AC-02, 20 | none of its own |
| UC-04 | Import a trainer's PDF | not built | no | AC-03 | 0 |
| UC-05 | Edit the board by hand | built | no | AC-04 | 3 |
| UC-06 | Ask about an exercise | not built | no | — | 0 |
| UC-07 | Substitute, change, rest | built | no | AC-05, 14, 16 | AC-05: 19 |
| UC-08 | Did something else | partly: skipped sessions and spacing; no "replace the card" | no | AC-05 | shared with UC-07 |
| UC-09 | Auto check-in | built | no | AC-06 | 11, plus 17 import simulations |
| UC-10 | Manual check-in | built | no | AC-07 | 3 |
| UC-11 | Post-workout check-in | not built (effort rating exists) | no | AC-07 | 0 for the questions |
| UC-12 | Fact check | not built (rule search exists) | no | AC-08, 18 | AC-08: 0 · AC-18: 3 |
| UC-13 | Trainer notes export | not built | no | AC-09 | 0 |
| UC-14 | Undo a coach change | built | no | AC-10 | 2 |
| UC-15 | No AI | built | no | AC-11 | 5 |
| UC-16 | Plan around a situation | partly: the coach asks and plans; dated notes not built | no | AC-14, 16, 17, 18, 19 | AC-17: 5 · AC-19: 1 |
| UC-17 | Goal | built | yes (goal mockup) | AC-19, 21, 22 | AC-21: 6 · AC-22: 4, plus ~120 unnamed in the goal files |

Built features with **no use case at all**: import (Apple Health, GPX, CSV,
re-import), activity list and detail, effort rating, records, dashboard,
settings and heart-rate profile, gym set tracking, weekly hard sets, Week
check and easing, exercise swap/add by hand, activity Newer/Older.

## 4. Where tests are missing

**Criteria with no test**
- AC-02 a proposed week is complete and maps to the catalog (`test_plan_schema.py` planned, never written)
- AC-03 PDF import (feature not built)
- AC-08 fact-check shape (feature not built)
- AC-09 trainer export (feature not built)
- AC-12 every model call stays in its token budget (`test_token_budget.py` planned, never written)

**Criteria with thin cover**
- AC-13 "existing screens behave as before": covered by the regression net, but no test carries the id
- AC-16 a draft is checked before it is shown: 1 test
- AC-19 plans work toward the goal: 1 test, and it only checks the goal is sent, not that a plan follows it
- AC-07 neutral wording: 3 tests; the planned word check over all UI text (`test_copy_lint.py`) was never written

**Planned test files that don't exist:** `test_plan_schema.py`, `test_pdf_import.py`,
`test_fact_check_shape.py`, `test_token_budget.py`, `test_copy_lint.py`, `test_mcp_server.py`.

**Kinds of test that are missing**
- **Journeys.** Nothing runs a whole story across screens, e.g. import → set goal → plan the week → accept → train → import again → check-in. `test_coach_lifecycle.py` and `test_import_simulation.py` are the closest, and both stay inside the Coach page.
- **Clicks in a real browser.** 16 browser tests, all on the Coach panel. None for goal setup, option buttons, dragging a session, swap and add pickers, or activity arrows.
- **The real model.** By rule no test calls it. There is no written checklist for the manual run after a coach change, so "works with the stand-in" is all that's known.
- **Requirements without ids.** About 1,000 tests exist; most of the M1–M3 ones can't be traced to a requirement because none is written.

## 5. Boxes for the diagram

1. **Journeys** (to write): first day · a normal week · a week away · end of a block · no AI.
2. **Flows** per journey step: import · set goal · plan the week · ask and accept/undo · check-in · log a gym session · look at a run.
3. **Use cases** under each flow: UC-01 … UC-17, plus new ones for import, activities, records, dashboard, settings, gym log.
4. **Requirements and criteria** under each use case: AC ids, and the rules in `plan.md` §4.
5. **Tests** under each criterion, coloured by section 4: none · thin · covered.
6. **Screens** (section 2) on the side, linked to the flows that pass through them.
