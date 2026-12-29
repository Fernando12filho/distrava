"""Phone Coach: the week as a list of days (DS-19), a session sheet (DS-20),
one summary line (DS-21) and a full-screen chat whose work stays visible (DS-22).
M5 #47. The desktop Coach page is unchanged; its own tests cover it."""

import re
from datetime import date, datetime, time, timedelta

import pytest

from app import create_app
from app.coach import keystore
from app.coach.week import week_start_for
from app.models import CoachGoal, CoachSession, CoachWeek


@pytest.fixture()
def phone_app(engine):
    return create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": "phone"})


@pytest.fixture()
def phone(phone_app):
    return phone_app.test_client()


@pytest.fixture()
def connected():
    keystore.default_keystore().set("sk-test-" + "x" * 30)


def _session(db_session, day_index=None, focus="Back & Biceps", kind="gym", status="planned"):
    today = date.today()
    week = db_session.query(CoachWeek).filter_by(week_start=week_start_for(today)).first()
    if week is None:
        week = CoachWeek(week_start=week_start_for(today))
        db_session.add(week)
    session = CoachSession(
        week=week, day_index=today.weekday() if day_index is None else day_index, position=0, kind=kind, focus=focus, status=status
    )
    db_session.add(session)
    db_session.commit()
    return session


def _goal(db_session):
    db_session.add(CoachGoal(summary="Run a half marathon", starts_on=date.today(), answers={"want": "own"}, setup_open=False))
    db_session.commit()


# DS-19
def test_coach_has_a_week_and_chat_switch(phone):
    html = phone.get("/coach/").get_data(as_text=True)

    assert re.findall(r'data-pane="(\w+)"', html)[:2] == ["week", "chat"]


def test_coach_keeps_what_the_coach_script_needs(phone):
    # coach.js swaps .coach-layout after every live form and streams into .coach-panel-body.
    html = phone.get("/coach/").get_data(as_text=True)

    for hook in ('class="coach-layout', 'class="coach-board', 'class="coach-panel-body', 'id="move-error"'):
        assert hook in html, hook


def test_the_week_is_a_list_of_seven_days_with_today_marked(phone):
    html = phone.get("/coach/").get_data(as_text=True)

    days = re.findall(r'<section class="p-day([^"]*)" data-day="(\d)"', html)
    assert [d for _, d in days] == [str(i) for i in range(7)]
    assert "today" in days[date.today().weekday()][0]
    assert 'id="week-grid"' not in html  # no drag-and-drop columns on a phone


def test_a_session_shows_on_its_day(phone, db_session):
    _session(db_session, focus="Back & Biceps")

    html = phone.get("/coach/").get_data(as_text=True)
    today_row = html.split(f'data-day="{date.today().weekday()}"')[1].split("</section>")[0]

    assert "Back &amp; Biceps" in today_row


def test_a_workout_without_a_plan_shows_on_its_day(phone, make_activity):
    today = date.today()
    start = datetime.combine(today, time(7, 0))
    run = make_activity(start_time=start, end_time=start + timedelta(minutes=30), dedup_key=f"Run|{today}")

    html = phone.get("/coach/").get_data(as_text=True)
    today_row = html.split(f'data-day="{today.weekday()}"')[1].split("</section>")[0]

    assert f'href="/activities/{run.id}?from=coach&amp;week=' in today_row


# DS-20
def test_tapping_a_session_opens_its_sheet(phone, db_session):
    session = _session(db_session)

    board = phone.get("/coach/").get_data(as_text=True)
    assert "data-session-sheet" not in board
    assert f"session={session.id}" in board

    html = phone.get(f"/coach/?session={session.id}").get_data(as_text=True)
    sheet = html.split("data-session-sheet")[1]

    assert f'action="/coach/sessions/{session.id}/status"' in sheet
    assert f'action="/coach/sessions/{session.id}/delete"' in sheet
    assert len(re.findall(rf'action="/coach/sessions/{session.id}/move"', sheet)) == 1
    assert len(re.findall(r'name="day_index" value="\d"', sheet)) == 6  # every other day


def test_the_sheet_closes_back_to_the_week(phone, db_session):
    session = _session(db_session)
    week = week_start_for(date.today()).isoformat()

    html = phone.get(f"/coach/?session={session.id}").get_data(as_text=True)

    assert re.search(rf'href="/coach/\?week={week}"[^>]*data-sheet-close', html)


# DS-21
def test_week_check_and_hard_sets_fold_into_one_line(phone):
    html = phone.get("/coach/").get_data(as_text=True)

    summary = re.search(r'<details class="p-week-summary[^"]*".*?<summary[^>]*>(.*?)</summary>', html, re.S)
    assert summary
    assert "Week check" in summary.group(1)
    assert "Hard sets" in summary.group(1)


# DS-22
def test_chat_has_the_composer_when_the_coach_is_connected(phone, connected):
    html = phone.get("/coach/").get_data(as_text=True)

    assert 'class="composer"' in html or "class=\"composer" in html
    assert "p-pane-chat" in html


def test_without_a_key_the_chat_says_how_to_connect(phone):
    html = phone.get("/coach/").get_data(as_text=True)

    assert "Coach not connected" in html


def test_while_the_coach_works_the_week_says_so(phone_app, phone):
    with phone_app.app_context():
        from app.coach.routes import _working

        _working().start("Plan this week", week_start_for(date.today()))

    html = phone.get("/coach/").get_data(as_text=True)

    assert "data-working-banner" in html
    assert "data-coach-working" in html


def test_the_coach_tab_pulses_on_other_pages_while_it_works(phone_app, phone, make_activity):
    make_activity()
    with phone_app.app_context():
        from app.coach.routes import _working

        _working().start("Plan this week", week_start_for(date.today()))

    html = phone.get("/dashboard").get_data(as_text=True)

    assert re.search(r'data-tab="coach"[^>]*data-busy', html)


def test_the_coach_tab_is_quiet_when_nothing_runs(phone, make_activity):
    make_activity()

    html = phone.get("/dashboard").get_data(as_text=True)

    assert "data-busy" not in html


def test_goal_setup_opens_in_the_chat(phone):
    html = phone.get("/coach/").get_data(as_text=True)

    assert re.search(r'data-pane="chat"[^>]*>\s*Set your goal', html)
    assert 'id="goal-setup"' in html


def test_phone_coach_has_at_most_two_decimals(phone, db_session):
    _goal(db_session)
    _session(db_session)

    assert not re.search(r"\d\.\d{3,}", phone.get("/coach/").get_data(as_text=True))
