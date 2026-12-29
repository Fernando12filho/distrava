"""Goal setup on the Coach page (UC-17, AC-21): no goal yet → asked there, saved as you go.

Written before the code. The contract:

    GET  /coach/                  strip carries data-goal-state="none" | "set" | "ended";
                                  the open question carries data-setup-question="<id>"
    POST /coach/goal/answers      question=<id> plus its fields, or skip=1 → 303 to the board
    POST /coach/goal/setup/close  "Finish later": stops asking, keeps everything answered
    POST /coach/goal              edit: summary, bigger, ends_on

Each answer is stored when given, so stopping anywhere loses nothing. Days,
experience, usual distance and what to avoid live on the training profile:
the same fields Settings shows. Setup never calls a model.
"""

import re
from datetime import date

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import create_app
from app.coach import routes as coach_routes
from app.coach.keystore import MemoryKeystore
from app.coach.providers import FakeProvider
from app.models import CoachLlmCall, CoachProposal, CoachSession, TrainingProfile, UserSettings

WEEK = "2026-10-19"
PRESSURE = ("missed", "failed", "streak", "behind", "overdue")


class FrozenWednesday(coach_routes.date):
    @classmethod
    def today(cls):
        return cls(2026, 10, 21)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    monkeypatch.setattr(coach_routes, "date", FrozenWednesday)


@pytest.fixture()
def fake():
    return FakeProvider([])


@pytest.fixture()
def keyed(engine, fake):
    store = MemoryKeystore()
    store.set("sk-ant-api03-Abc_def-123456789")
    return create_app({"TESTING": True, "ENGINE": engine, "KEYSTORE": store, "PROVIDER_FACTORY": lambda key: fake}).test_client()


def _page(client, week=WEEK):
    return client.get(f"/coach/?week={week}").get_data(as_text=True)


def _state(html):
    return re.search(r'data-goal-state="(\w+)"', html).group(1)


def _question(html):
    found = re.search(r'data-setup-question="(\w+)"', html)
    return found.group(1) if found else None


def _strip(html):
    return re.search(r'<[^>]*data-goal-state=.*?</section>', html, re.S).group(0)


def _answer(client, question, **fields):
    return client.post("/coach/goal/answers", data={"question": question, **fields})


def _skip(client, question):
    return client.post("/coach/goal/answers", data={"question": question, "skip": "1"})


def _goal(db_session):
    from app.models import CoachGoal

    db_session.expire_all()
    return db_session.query(CoachGoal).order_by(CoachGoal.id.desc()).first()


def _profile(db_session):
    db_session.expire_all()
    return db_session.query(TrainingProfile).first()


def _finish_fit(client):
    """The shortest setup: one answer, everything else skipped."""
    _answer(client, "want", value="fit")
    for question in ("focus_weeks", "bigger", "days", "usual_run", "experience", "avoid"):
        _skip(client, question)


# --- before a goal -------------------------------------------------------------------


def test_ac21_with_no_goal_the_board_invites_you_to_set_one(client):
    html = _page(client)

    assert _state(html) == "none"
    assert "You haven't set a goal yet" in html
    assert 'action="/coach/goal/answers"' in html
    assert _question(html) == "want"


def test_ac11_the_board_works_before_any_goal_is_set(client, db_session):
    response = client.post("/coach/sessions", data={"template": "running_day", "day_index": "4", "week_start": WEEK})

    assert response.status_code == 303
    assert db_session.query(CoachSession).count() == 1


def test_a_new_user_is_offered_the_import_but_not_sent_to_settings(client):
    strip = _strip(_page(client))

    assert 'href="/import"' in strip
    assert "/settings" not in strip


def test_someone_with_workouts_is_not_told_to_import(client, make_activity):
    make_activity()

    assert 'href="/import"' not in _strip(_page(client))


# --- answering -----------------------------------------------------------------------


def test_ac21_the_first_answer_alone_saves_a_goal(client, db_session):
    response = _answer(client, "want", value="fit")

    assert response.status_code == 303
    assert _goal(db_session).summary == "Stay fit"
    assert _state(_page(client)) == "set"
    assert "Stay fit" in _strip(_page(client))


def test_ac21_the_one_required_question_cannot_be_skipped(client, db_session):
    assert _skip(client, "want").status_code == 400
    assert _goal(db_session) is None


def test_each_answer_brings_the_next_question(client):
    _answer(client, "want", value="race")
    assert _question(_page(client)) == "race_distance"

    _answer(client, "race_distance", value="half")
    assert _question(_page(client)) == "race_date"


def test_a_skipped_question_is_left_empty_and_not_asked_again(client, db_session):
    _answer(client, "want", value="fit")
    _skip(client, "focus_weeks")

    assert _question(_page(client)) == "bigger"
    assert _goal(db_session).ends_on is None


@pytest.mark.parametrize(
    "question, fields",
    [("days", {"runs": "3", "gym": "2"}), ("avoid", {"value": "left knee"}), ("nonsense", {"value": "1"})],
)
def test_only_the_question_being_asked_can_be_answered(client, db_session, question, fields):
    _answer(client, "want", value="fit")

    assert _answer(client, question, **fields).status_code == 400
    assert _profile(db_session) is None or _profile(db_session).runs_per_week is None


def test_a_bad_answer_saves_nothing_and_asks_again(client, db_session):
    _answer(client, "want", value="fit")

    assert _answer(client, "focus_weeks", value="13").status_code == 400
    assert _question(_page(client)) == "focus_weeks"


def test_a_race_goal_reads_as_one_line_with_its_date(client, db_session):
    _answer(client, "want", value="race")
    _answer(client, "race_distance", value="half")
    _answer(client, "race_date", value="2027-02-02")

    goal = _goal(db_session)
    assert (goal.summary, goal.ends_on) == ("Run a half marathon", date(2027, 2, 2))
    assert "Week 1 of 15" in _strip(_page(client))


def test_twelve_weeks_shows_as_week_one_of_twelve(client):
    _answer(client, "want", value="fit")
    _answer(client, "focus_weeks", value="12")

    assert "Week 1 of 12" in _strip(_page(client))


def test_no_end_date_shows_no_countdown(client):
    _answer(client, "want", value="fit")
    _answer(client, "focus_weeks", value="none")

    assert "Week 1" not in _strip(_page(client))


def test_something_bigger_shows_under_the_goal(client, db_session):
    _answer(client, "want", value="fit")
    _skip(client, "focus_weeks")
    _answer(client, "bigger", value="A marathon every month")

    assert _goal(db_session).bigger == "A marathon every month"
    assert "A marathon every month" in _strip(_page(client))


# --- one set of data, two ways in -----------------------------------------------------


def test_training_days_land_on_the_profile_settings_shows(client, db_session):
    _answer(client, "want", value="both")
    _skip(client, "focus_weeks")
    _skip(client, "bigger")
    _answer(client, "days", runs="3", gym="2")

    profile = _profile(db_session)
    assert (profile.runs_per_week, profile.gym_days_per_week) == (3, 2)
    settings = client.get("/settings").get_data(as_text=True)
    assert re.search(r'name="runs_per_week"[^>]*value="3"', settings)


def test_usual_distance_experience_and_what_to_avoid_are_kept(client, db_session):
    _answer(client, "want", value="both")
    for question in ("focus_weeks", "bigger", "days"):
        _skip(client, question)
    _answer(client, "usual_run", value="5")
    _answer(client, "experience", years_running="1", years_lifting="5")
    _answer(client, "avoid", value="left knee: no deep lunges")

    profile = _profile(db_session)
    assert profile.usual_run_meters == 5000.0
    assert (profile.years_running, profile.years_lifting) == (1, 5)
    assert profile.avoid == "left knee: no deep lunges"
    assert "left knee: no deep lunges" in client.get("/settings").get_data(as_text=True)


def test_usual_distance_is_read_in_your_units(client, db_session):
    db_session.add(UserSettings(units="imperial"))
    db_session.commit()
    _answer(client, "want", value="run_more")
    for question in ("focus_weeks", "bigger", "days"):
        _skip(client, question)
    _answer(client, "usual_run", value="3")

    assert _profile(db_session).usual_run_meters == 4828.03


def test_skipping_never_erases_what_settings_already_holds(client, db_session):
    client.post("/settings", data={"runs_per_week": "4", "gym_days_per_week": "3", "split": "", "goal": "", "years_running": "", "years_lifting": ""})
    _answer(client, "want", value="fit")
    for question in ("focus_weeks", "bigger", "days"):
        _skip(client, question)

    assert _profile(db_session).runs_per_week == 4


def test_a_goal_written_earlier_in_settings_is_offered_first(client, db_session):
    db_session.add(TrainingProfile(goal="Half marathon every month"))
    db_session.commit()

    html = _page(client)
    assert _state(html) == "none"
    assert "Half marathon every month" in html

    _answer(client, "want", value="own", text="Half marathon every month")
    assert _goal(db_session).summary == "Half marathon every month"


# --- stopping, finishing, changing ----------------------------------------------------


def test_finish_later_stops_asking_and_keeps_what_was_answered(client, db_session):
    _answer(client, "want", value="fit")

    assert client.post("/coach/goal/setup/close").status_code == 303

    html = _page(client)
    assert _question(html) is None
    assert _state(html) == "set" and _goal(db_session).summary == "Stay fit"


def test_what_was_skipped_can_be_added_from_settings(client):
    _finish_fit(client)

    strip = _strip(_page(client))

    assert _question(_page(client)) is None
    assert 'href="/settings' in strip


def test_the_end_of_setup_says_what_the_coach_will_work_from(client):
    _answer(client, "want", value="fit")
    _answer(client, "focus_weeks", value="12")
    for question in ("bigger", "days", "usual_run", "experience"):
        _skip(client, question)
    _answer(client, "avoid", value="left knee")

    html = _page(client)

    assert "Stay fit" in html and "12 weeks" in html and "left knee" in html
    assert "accept or discard" in html


def test_the_goal_can_be_edited_from_the_strip(client, db_session):
    _finish_fit(client)

    response = client.post("/coach/goal", data={"summary": "Run a 10K", "bigger": "", "ends_on": "2026-12-20"})

    assert response.status_code == 303
    goal = _goal(db_session)
    assert (goal.summary, goal.ends_on) == ("Run a 10K", date(2026, 12, 20))
    assert "Run a 10K" in _strip(_page(client))


@pytest.mark.parametrize("data", [{"summary": "", "ends_on": ""}, {"summary": "Run", "ends_on": "2020-01-01"}, {"summary": "x" * 301, "ends_on": ""}])
def test_a_bad_edit_changes_nothing(client, db_session, data):
    _finish_fit(client)

    assert client.post("/coach/goal", data={"bigger": "", **data}).status_code == 400
    assert _goal(db_session).summary == "Stay fit"


def test_when_the_block_ends_the_strip_asks_what_is_next_without_pressure(client, db_session):
    _answer(client, "want", value="fit")
    _answer(client, "focus_weeks", value="8")
    goal = _goal(db_session)
    goal.starts_on, goal.ends_on = date(2026, 8, 1), date(2026, 9, 25)
    db_session.commit()

    html = _page(client)
    strip = _strip(html).lower()

    assert _state(html) == "ended"
    assert "what's next" in strip
    assert not any(word in strip for word in PRESSURE)


def test_ac07_setup_uses_no_pressure_words(client):
    seen = _page(client).lower()
    _answer(client, "want", value="race")
    seen += _page(client).lower()

    panel = seen[seen.index("coach-panel") :]
    assert "data-setup-question" in panel
    assert not any(word in panel for word in PRESSURE)


# --- never a model ---------------------------------------------------------------------


def test_ac21_setup_makes_no_model_call_even_with_a_key(keyed, fake, db_session):
    _finish_fit(keyed)
    _page(keyed)

    assert _goal(db_session).summary == "Stay fit"
    assert fake.calls == []
    assert db_session.query(CoachLlmCall).count() == 0


def test_ac11_setup_works_with_no_key_at_all(client, db_session):
    _finish_fit(client)

    assert _goal(db_session).summary == "Stay fit"
    assert "Coach not connected" in _page(client)


# --- plan this week --------------------------------------------------------------------


def _plan_area(html):
    found = re.search(r"<[^>]*data-plan-week.*?</(?:form|a)>", html, re.S)
    return found.group(0) if found else None


def test_plan_this_week_is_offered_once_a_goal_is_set(keyed):
    assert _plan_area(_page(keyed)) is None

    _finish_fit(keyed)
    area = _plan_area(_page(keyed))

    assert f'action="/coach/weeks/{WEEK}/ask"' in area
    assert 'name="message"' in area


def test_without_a_key_plan_this_week_points_to_settings(client):
    _finish_fit(client)

    area = _plan_area(_page(client))

    assert 'href="/settings' in area and "/ask" not in area


def test_plan_this_week_is_not_offered_for_a_week_already_over(keyed):
    _finish_fit(keyed)

    assert _plan_area(_page(keyed)) is not None
    assert _plan_area(_page(keyed, "2026-10-05")) is None


def test_plan_this_week_is_not_offered_while_a_preview_waits(keyed, fake, db_session):
    _finish_fit(keyed)
    keyed.post("/coach/sessions", data={"template": "running_day", "day_index": "3", "week_start": WEEK})
    run = db_session.query(CoachSession).one()
    assert _plan_area(_page(keyed)) is not None
    fake.replies += [
        {"tool_calls": [{"name": "move_session", "input": {"session_id": run.id, "day": 5, "reason": "Saturday is free."}}]},
        {},
    ]
    keyed.post(f"/coach/weeks/{WEEK}/ask", data={"message": "Move my run to Saturday"})

    assert _plan_area(_page(keyed)) is None


# --- existing databases ------------------------------------------------------------------


def test_an_existing_profile_gains_the_new_fields_and_keeps_its_row():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE coach_profile (id INTEGER PRIMARY KEY, runs_per_week INTEGER, gym_days_per_week INTEGER, "
            "split VARCHAR, goal TEXT, years_running INTEGER, years_lifting INTEGER)"
        ))
        conn.execute(text("INSERT INTO coach_profile (runs_per_week, goal) VALUES (2, 'Half marathon every month')"))

    create_app({"TESTING": True, "ENGINE": engine})

    columns = {c["name"] for c in inspect(engine).get_columns("coach_profile")}
    assert {"avoid", "usual_run_meters"} <= columns
    profile = sessionmaker(bind=engine)().query(TrainingProfile).one()
    assert (profile.runs_per_week, profile.goal, profile.avoid) == (2, "Half marathon every month", None)


# --- the button goes once the coach's plan is on the board (#83, DS-29) -------------------


def _planned_by_coach(keyed, fake, db_session, week=WEEK):
    """The coach adds a run to the week and you accept it."""
    call = {"week_start": week, "day": 4, "kind": "run", "focus": "Easy run", "planned_effort": "easy", "reason": "Friday is free."}
    item = {"exercise": "easy_run", "sets": None, "reps": None, "duration_seconds": None, "distance_meters": 5000}
    fake.replies += [{"tool_calls": [{"name": "add_session", "input": {**call, "items": [item]}}]}, {"text": "A run on Friday."}]
    keyed.post(f"/coach/weeks/{week}/ask", data={"message": "Plan this week with a run of 5 km"})
    proposal = db_session.query(CoachProposal).order_by(CoachProposal.id.desc()).first()
    assert proposal.status == "pending", proposal.reply
    keyed.post(f"/coach/proposals/{proposal.id}/accept")
    db_session.expire_all()
    return proposal


def test_plan_this_week_goes_once_the_coachs_plan_is_accepted(keyed, fake, db_session):
    _finish_fit(keyed)
    _planned_by_coach(keyed, fake, db_session)

    assert _plan_area(_page(keyed)) is None
    # The next week isn't planned yet, so it still offers.
    assert _plan_area(_page(keyed, "2026-10-26")) is not None


def test_a_week_planned_from_another_week_counts_too(keyed, fake, db_session):
    _finish_fit(keyed)
    call = {"week_start": "2026-10-26", "day": 4, "kind": "run", "focus": "Easy run", "planned_effort": "easy", "reason": "Friday is free."}
    item = {"exercise": "easy_run", "sets": None, "reps": None, "duration_seconds": None, "distance_meters": 5000}
    fake.replies += [
        {"tool_calls": [{"name": "get_week", "input": {"week_start": "2026-10-26"}}]},
        {"tool_calls": [{"name": "add_session", "input": {**call, "items": [item]}}]},
        {"text": "Next week has a run on Friday."},
    ]
    keyed.post(f"/coach/weeks/{WEEK}/ask", data={"message": "Plan next week with a run of 5 km"})
    proposal = db_session.query(CoachProposal).one()
    assert proposal.status == "pending", proposal.reply
    # DS-30: the chat, the same on every week, leads to the week the preview is in.
    assert 'href="/coach/?week=2026-10-26">See preview</a>' in _page(keyed)
    keyed.post(f"/coach/proposals/{proposal.id}/accept")

    assert _plan_area(_page(keyed, "2026-10-26")) is None
    assert _plan_area(_page(keyed)) is not None


def test_plan_this_week_is_back_after_undo_or_when_the_plan_is_removed(keyed, fake, db_session):
    _finish_fit(keyed)
    proposal = _planned_by_coach(keyed, fake, db_session)
    keyed.post(f"/coach/proposals/{proposal.id}/undo")
    assert _plan_area(_page(keyed)) is not None

    _planned_by_coach(keyed, fake, db_session)
    keyed.post(f"/coach/sessions/{db_session.query(CoachSession).one().id}/delete")
    assert _plan_area(_page(keyed)) is not None
