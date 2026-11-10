"""Goal setup, the pure part (UC-17, AC-21): which question comes next, and what an answer means.

Written before the code. The contract for `app/coach/goals.py`:

    next_question(answers, known) -> {"id", "required", "prefill", ...} or None when done
        answers: {question id: value}; a skipped question is present with value None
        known:   {"goal": text or None, "runs_per_week", "gym_days_per_week", "has_runs": bool}
    parse_answer(question_id, form, units, today) -> value, or ValueError
    summary(answers) -> the goal in one line
    block(starts_on, ends_on, today) -> {"week", "weeks", "ended"} or None with no end date

Questions, in order: want · race_distance · race_date · strength_focus ·
focus_weeks · bigger · days · usual_run · experience · avoid.
No model is involved anywhere here: the questions are the app's own.
"""

from datetime import date

import pytest

TODAY = date(2026, 10, 21)
NEW_USER = {"goal": None, "runs_per_week": None, "gym_days_per_week": None, "has_runs": False}
WITH_DATA = {"goal": "Half marathon every month", "runs_per_week": 2, "gym_days_per_week": 4, "has_runs": True}


@pytest.fixture()
def goals():
    from app.coach import goals

    return goals


def _walk(goals, answers, known=NEW_USER, limit=20):
    """Skips every question from here on; returns the ids asked, in order."""
    answers, asked = dict(answers), []
    for _ in range(limit):
        question = goals.next_question(answers, known)
        if question is None:
            return asked
        asked.append(question["id"])
        answers[question["id"]] = None
    raise AssertionError(f"setup never ends: {asked}")


# --- the path ----------------------------------------------------------------------


def test_ac21_setup_starts_with_what_you_want_and_only_that_is_required(goals):
    first = goals.next_question({}, NEW_USER)

    assert (first["id"], first["required"]) == ("want", True)
    later = [goals.next_question({"want": "fit", **{q: None for q in asked}}, NEW_USER) for asked in ([], ["focus_weeks"])]
    assert all(q["required"] is False for q in later)


def test_ac21_someone_who_skips_everything_still_finishes(goals):
    assert _walk(goals, {"want": "fit"}) == ["focus_weeks", "bigger", "days", "usual_run", "experience", "avoid"]


def test_a_race_asks_its_distance_then_its_date(goals):
    assert goals.next_question({"want": "race"}, NEW_USER)["id"] == "race_distance"
    assert goals.next_question({"want": "race", "race_distance": "half"}, NEW_USER)["id"] == "race_date"


def test_a_race_with_a_date_is_not_asked_how_long_to_focus(goals):
    answers = {"want": "race", "race_distance": "half", "race_date": date(2027, 2, 2)}

    assert "focus_weeks" not in _walk(goals, answers)


def test_a_race_without_a_date_is_asked_how_long_to_focus(goals):
    answers = {"want": "race", "race_distance": "half", "race_date": None}

    assert goals.next_question(answers, NEW_USER)["id"] == "focus_weeks"


def test_strength_asks_what_matters_and_never_how_far_you_run(goals):
    assert goals.next_question({"want": "strength"}, NEW_USER)["id"] == "strength_focus"
    assert "usual_run" not in _walk(goals, {"want": "strength", "strength_focus": "muscle"})


@pytest.mark.parametrize("want", ["race", "strength", "fit"])
def test_questions_that_belong_to_another_goal_are_never_asked(goals, want):
    asked = _walk(goals, {"want": want})

    assert ("race_distance" in asked) == (want == "race")
    assert ("strength_focus" in asked) == (want == "strength")


def test_usual_distance_is_asked_only_when_no_runs_are_imported(goals):
    assert "usual_run" in _walk(goals, {"want": "run_more"}, NEW_USER)
    assert "usual_run" not in _walk(goals, {"want": "run_more"}, WITH_DATA)


def test_a_skipped_question_is_not_asked_again(goals):
    answers = {"want": "fit", "focus_weeks": None}

    assert goals.next_question(answers, NEW_USER)["id"] == "bigger"


def test_what_the_app_already_knows_is_offered_to_confirm(goals):
    want = goals.next_question({}, WITH_DATA)
    days = goals.next_question({"want": "fit", "focus_weeks": None, "bigger": None}, WITH_DATA)

    assert want["prefill"] == "Half marathon every month"
    assert days["prefill"] == {"runs": 2, "gym": 4}


def test_a_new_user_gets_no_prefilled_answers(goals):
    assert goals.next_question({}, NEW_USER)["prefill"] is None


def test_injuries_are_asked_once_and_equipment_never(goals):
    asked = _walk(goals, {"want": "both"})

    assert asked.count("avoid") == 1
    assert not any("equipment" in q or "travel" in q for q in asked)


# --- answers -----------------------------------------------------------------------


@pytest.mark.parametrize("value", ["race", "run_more", "strength", "both", "fit"])
def test_the_listed_goals_are_accepted(goals, value):
    assert goals.parse_answer("want", {"value": value}, "metric", TODAY) == value


def test_your_own_words_need_words(goals):
    assert goals.parse_answer("want", {"value": "own", "text": " Run across Iceland "}, "metric", TODAY) == "own"
    with pytest.raises(ValueError):
        goals.parse_answer("want", {"value": "own", "text": "  "}, "metric", TODAY)


@pytest.mark.parametrize(
    "question, form",
    [
        ("want", {"value": "win"}),
        ("race_distance", {"value": "ultra"}),
        ("strength_focus", {"value": "abs"}),
        ("focus_weeks", {"value": "13"}),
        ("race_date", {"value": "2026-10-20"}),
        ("race_date", {"value": "soon"}),
        ("days", {"runs": "15", "gym": "2"}),
        ("days", {"runs": "3", "gym": "8"}),
        ("days", {"runs": "two", "gym": "2"}),
        ("usual_run", {"value": "0"}),
        ("usual_run", {"value": "500"}),
        ("experience", {"years_running": "-1", "years_lifting": "2"}),
        ("bigger", {"value": "x" * 301}),
        ("avoid", {"value": "x" * 301}),
        ("not_a_question", {"value": "1"}),
    ],
)
def test_a_bad_answer_is_refused(goals, question, form):
    with pytest.raises(ValueError):
        goals.parse_answer(question, form, "metric", TODAY)


def test_a_race_date_may_be_today_or_later(goals):
    assert goals.parse_answer("race_date", {"value": "2027-02-02"}, "metric", TODAY) == date(2027, 2, 2)
    assert goals.parse_answer("race_date", {"value": TODAY.isoformat()}, "metric", TODAY) == TODAY


@pytest.mark.parametrize("value, expected", [("8", 8), ("12", 12), ("16", 16), ("none", None)])
def test_focus_is_one_of_the_offered_lengths_or_open_ended(goals, value, expected):
    assert goals.parse_answer("focus_weeks", {"value": value}, "metric", TODAY) == expected


@pytest.mark.parametrize("units, typed, meters", [("metric", "5", 5000.0), ("metric", "7,5", 7500.0), ("imperial", "3", 4828.03)])
def test_usual_distance_is_stored_in_metres_from_your_units(goals, units, typed, meters):
    assert goals.parse_answer("usual_run", {"value": typed}, units, TODAY) == meters


def test_days_and_experience_are_whole_numbers(goals):
    assert goals.parse_answer("days", {"runs": "3", "gym": "2"}, "metric", TODAY) == {"runs": 3, "gym": 2}
    assert goals.parse_answer("experience", {"years_running": "1", "years_lifting": "5"}, "metric", TODAY) == {
        "years_running": 1,
        "years_lifting": 5,
    }


# --- the goal in one line ------------------------------------------------------------


@pytest.mark.parametrize(
    "answers, line",
    [
        ({"want": "race", "race_distance": "half"}, "Run a half marathon"),
        ({"want": "race", "race_distance": "5k"}, "Run a 5K"),
        ({"want": "race", "race_distance": None}, "Run a race"),
        ({"want": "strength", "strength_focus": "muscle"}, "Build more muscle"),
        ({"want": "strength"}, "Get stronger"),
        ({"want": "run_more"}, "Run further or more often"),
        ({"want": "fit"}, "Stay fit"),
        ({"want": "own", "want_text": "Run across Iceland"}, "Run across Iceland"),
    ],
)
def test_the_goal_reads_as_one_plain_line(goals, answers, line):
    assert goals.summary(answers) == line


# --- how far along --------------------------------------------------------------------

START, END_12_WEEKS = date(2026, 10, 21), date(2027, 1, 12)


@pytest.mark.parametrize(
    "today, week",
    [(START, 1), (date(2026, 10, 27), 1), (date(2026, 10, 28), 2), (END_12_WEEKS, 12)],
)
def test_the_block_counts_weeks_from_the_day_it_started(goals, today, week):
    assert goals.block(START, END_12_WEEKS, today) == {"week": week, "weeks": 12, "ended": False}


def test_a_block_past_its_end_says_so_without_counting_on(goals):
    assert goals.block(START, END_12_WEEKS, date(2027, 1, 13)) == {"week": 12, "weeks": 12, "ended": True}


def test_a_race_date_makes_the_block_as_long_as_it_takes(goals):
    assert goals.block(START, date(2027, 2, 2), START)["weeks"] == 15


def test_no_end_date_means_no_countdown(goals):
    assert goals.block(START, None, date(2027, 6, 1)) is None
