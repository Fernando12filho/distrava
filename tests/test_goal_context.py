"""What the coach knows about your goal (AC-19, AC-22).

Written before the code. Two ways the goal reaches the model:

- A small block on every call (AC-22): goal, block, profile, what to avoid, this
  week. Never the history: the coach fetches that with get_history when it needs it.
- `get_goals` (step 8a): the same facts in full, plus what hasn't been said yet,
  so the coach asks instead of inventing.
"""

import json
import re
from datetime import datetime, timedelta

import pytest

from app.coach import agent, read_tools
from app.coach.tools import ToolError
from app.models import TrainingProfile

from tests.test_agent_loop import CAT, _run  # noqa: F401
from tests.test_coach_contract import TODAY, WEEK_START, _week
from tests.test_preview_undo import WEEK, _ask, _board_rows, client, fake, frozen_today, keystore  # noqa: F401

GOAL = {
    "summary": "Run a half marathon",
    "bigger": "A marathon every month",
    "starts_on": "2026-10-21",
    "ends_on": "2027-02-02",
    "block": {"week": 1, "weeks": 15, "ended": False},
}
PROFILE = {"runs_per_week": 3, "gym_days_per_week": 2, "years_running": 1, "usual_run_meters": 4828.03, "avoid": "left knee"}
ALWAYS_SENT = {"today", "week_start", "units", "profile", "goal", "notes", "week_check", "sessions"}


def _context(**extra):
    return {"week_start": WEEK_START, "today": TODAY, "units": "metric", "profile": PROFILE, "week_check": [], **extra}


def _goals(sources=None):
    return json.loads(read_tools.run({"name": "get_goals", "input": {}}, sources if sources is not None else {"goals": {"goal": GOAL, "profile": PROFILE}}))


# --- the block sent on every call (AC-22) ------------------------------------------------


def test_ac22_every_call_carries_the_goal_and_where_the_block_stands():
    sent = agent.payload(_week(), _context(goal=GOAL))

    assert sent["goal"] == GOAL
    assert sent["profile"]["avoid"] == "left knee"


def test_ac22_the_block_stays_small_nothing_but_these_keys():
    assert set(agent.payload(_week(), _context(goal=GOAL))) == ALWAYS_SENT


def test_ac22_no_goal_is_said_plainly_not_left_out():
    assert agent.payload(_week(), _context(goal=None))["goal"] is None


def test_the_payload_keeps_numbers_to_two_decimals():
    sent = json.dumps(agent.payload(_week(), _context(goal=GOAL)))

    assert "Run a half marathon" in sent
    assert not re.search(r"\d\.\d{3,}", sent)


def test_the_coach_is_told_to_respect_what_you_avoid_without_giving_injury_advice():
    prompt = json.dumps(agent.system_prompt(CAT)).lower()

    assert "avoid" in prompt
    assert "not covered" in prompt


# --- get_goals ---------------------------------------------------------------------------


def test_get_goals_returns_the_goal_the_block_and_the_profile():
    found = _goals()

    assert found["goal"]["summary"] == "Run a half marathon"
    assert found["goal"]["block"] == {"week": 1, "weeks": 15, "ended": False}
    assert found["profile"]["runs_per_week"] == 3


def test_get_goals_lists_what_has_not_been_said_so_the_coach_asks():
    found = _goals({"goals": {"goal": {**GOAL, "bigger": None, "ends_on": None, "block": None}, "profile": {"runs_per_week": 3}}})

    assert {"gym_days_per_week", "usual_run_meters", "years_running", "years_lifting"} <= set(found["not_set"])


def test_get_goals_with_no_goal_says_so():
    found = _goals({"goals": {"goal": None, "profile": {}}})

    assert found["goal"] is None
    assert "no goal" in found["note"].lower()


def test_get_goals_keeps_numbers_to_two_decimals():
    assert not re.search(r"\d\.\d{3,}", json.dumps(_goals()))


def test_get_goals_cannot_be_read_where_there_is_no_source():
    with pytest.raises(ToolError, match="can.t be read"):
        read_tools.run({"name": "get_goals", "input": {}}, {})


def test_get_goals_is_offered_as_a_strict_read_tool_with_no_arguments():
    tool = next(t for t in agent.tool_definitions() if t["name"] == "get_goals")

    assert tool["strict"] is True
    assert tool["input_schema"]["properties"] == {}
    assert tool["input_schema"]["additionalProperties"] is False
    assert "get_goals" in read_tools.NAMES


# --- through the real request -------------------------------------------------------------


def _set_goal(client, db_session):
    client.post("/coach/goal/answers", data={"question": "want", "value": "race"})
    client.post("/coach/goal/answers", data={"question": "race_distance", "value": "half"})
    client.post("/coach/goal/answers", data={"question": "race_date", "value": "2027-02-02"})
    db_session.add(TrainingProfile(runs_per_week=3, avoid="left knee: no deep lunges"))
    db_session.commit()


def _sent(fake, call=0):
    return json.dumps(fake.calls[call]["messages"], ensure_ascii=False)


def test_ac19_a_request_tells_the_coach_your_goal_and_what_to_avoid(client, db_session, fake):
    _set_goal(client, db_session)
    fake.replies.append({"text": "Noted."})

    _ask(client, "What should this week look like?")

    assert "Run a half marathon" in _sent(fake)
    assert "left knee: no deep lunges" in _sent(fake)


def test_ac22_past_workouts_are_not_sent_unless_the_coach_asks(client, db_session, fake, make_activity):
    _set_goal(client, db_session)
    start = datetime(2026, 9, 30, 7, 0)
    make_activity(start_time=start, end_time=start + timedelta(minutes=41), duration_seconds=2467, distance_meters=7777.0, dedup_key="old-run")
    fake.replies.append({"text": "Noted."})

    _ask(client, "What should this week look like?")

    assert "7777" not in _sent(fake) and "7.78" not in _sent(fake)


def test_ac15_get_goals_through_a_request_answers_and_writes_nothing(client, db_session, fake):
    _set_goal(client, db_session)
    # Asking creates the week's row, so the week has to exist before comparing.
    client.post("/coach/sessions", data={"template": "running_day", "day_index": "3", "week_start": WEEK})
    before = _board_rows(db_session)
    fake.replies += [{"tool_calls": [{"name": "get_goals", "input": {}}]}, {"text": "Your goal is a half marathon."}]

    _ask(client, "What am I training for?")

    assert "Run a half marathon" in _sent(fake, call=1)
    assert _board_rows(db_session) == before


def test_a_request_with_no_goal_still_works(client, db_session, fake):
    fake.replies += [{"tool_calls": [{"name": "get_goals", "input": {}}]}, {"text": "You haven't set a goal yet."}]

    assert _ask(client, "What am I training for?").status_code == 303
    assert "no goal" in _sent(fake, call=1).lower()
