"""Phone layouts (M5, #47): same routes and data, the phone's own templates.

The phone app starts Flask with LAYOUT="phone". Desktop pages must not change,
and a screen without a phone design yet still opens inside the phone shell, so
the tabs are always there to get back.
"""

import re
from datetime import date, timedelta

import pytest

from app import create_app
from app.coach.week import week_start_for
from app.models import CoachGoal, CoachSession, CoachWeek


@pytest.fixture()
def phone(engine):
    return create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": "phone"}).test_client()


@pytest.fixture()
def has_data(make_activity):
    make_activity()


def _tabs(html):
    match = re.search(r"<nav[^>]*data-phone-tabs[^>]*>(.*?)</nav>", html, re.S)
    assert match, "no phone tab bar"
    return match.group(1)


def _active_tab(html):
    return re.findall(r'data-tab="(\w+)"[^>]*aria-current="page"', _tabs(html))


def _plan_today(db_session, focus="Back & Biceps", kind="gym", status="planned"):
    today = date.today()
    week = CoachWeek(week_start=week_start_for(today))
    db_session.add(week)
    db_session.add(CoachSession(week=week, day_index=today.weekday(), position=0, kind=kind, focus=focus, status=status))
    db_session.commit()


def test_desktop_stays_the_default(client, has_data):
    html = client.get("/dashboard").get_data(as_text=True)

    assert 'class="sidebar"' in html
    assert "data-phone-tabs" not in html


def test_the_layout_can_come_from_the_environment(engine, monkeypatch, has_data):
    # Lets the phone pages be viewed and screenshotted from the desktop.
    monkeypatch.setenv("DISTRAVA_LAYOUT", "phone")
    html = create_app({"TESTING": True, "ENGINE": engine}).test_client().get("/dashboard").get_data(as_text=True)

    assert "data-phone-tabs" in html


# DS-14 (P1): bottom tabs replace the sidebar.
def test_phone_has_four_tabs_and_no_sidebar(phone, has_data):
    html = phone.get("/dashboard").get_data(as_text=True)

    assert re.findall(r'data-tab="(\w+)"', _tabs(html)) == ["today", "activities", "coach", "more"]
    assert 'class="sidebar"' not in html


@pytest.mark.parametrize(
    "path, tab",
    [("/dashboard", "today"), ("/activities", "activities"), ("/coach/", "coach"), ("/more", "more"), ("/settings", "more"), ("/import", "more"), ("/records", "more")],
)
def test_the_active_tab_follows_the_page(phone, has_data, path, tab):
    html = phone.get(path, follow_redirects=True).get_data(as_text=True)

    assert _active_tab(html) == [tab]


def test_a_run_page_sits_under_activities(phone, make_activity):
    activity = make_activity()

    html = phone.get(f"/activities/{activity.id}").get_data(as_text=True)

    assert _active_tab(html) == ["activities"]


def test_a_screen_without_a_phone_design_opens_in_the_phone_shell(phone, has_data):
    response = phone.get("/settings")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "data-phone-tabs" in html
    assert "Training profile" in html


# DS-15 (P2): a large title per page.
def test_phone_pages_have_a_large_title(phone, has_data):
    html = phone.get("/dashboard").get_data(as_text=True)

    assert re.search(r'<h1 class="p-title">\s*Today\s*</h1>', html)


# DS-16 (P3): Today leads with today's session, then the goal.
def test_today_leads_with_todays_session(phone, db_session, has_data):
    _plan_today(db_session, focus="Back & Biceps")

    html = phone.get("/dashboard").get_data(as_text=True)

    assert "data-today-session" in html
    assert html.index("Back &amp; Biceps") < html.index("Training calendar")


def test_today_without_a_plan_points_to_the_coach(phone, has_data):
    html = phone.get("/dashboard").get_data(as_text=True)

    assert "Nothing planned today" in html
    assert 'href="/coach/"' in html


def test_today_shows_the_goal_and_its_week(phone, db_session, has_data):
    today = date.today()
    db_session.add(
        CoachGoal(summary="Run a half marathon", starts_on=today, ends_on=today + timedelta(days=83), answers={}, setup_open=False)
    )
    db_session.commit()

    html = phone.get("/dashboard").get_data(as_text=True)

    assert "data-goal-strip" in html
    assert "Run a half marathon" in html
    assert "Week 1 of 12" in html


def test_today_leaves_out_the_streak(phone, has_data):
    html = phone.get("/dashboard").get_data(as_text=True)

    assert "streak" not in html.lower()


def test_phone_today_with_no_data_offers_import(phone):
    html = phone.get("/dashboard").get_data(as_text=True)

    assert "Nothing imported yet" in html
    assert "data-phone-tabs" in html


# DS-24 (P11): More lists Import, Records and Settings.
def test_more_lists_the_other_screens(phone, has_data):
    html = phone.get("/more").get_data(as_text=True)

    for path in ("/import", "/records", "/settings"):
        assert f'href="{path}"' in html
    assert "nothing leaves this phone" in html


# DS-26 (#75): which version is on the phone.
def test_more_says_which_version_is_running(phone):
    phone.application.config["BUILD_VERSION"] = {"label": "dev · 2b8e6c0 · Dec 4", "build": "202612042101"}

    html = phone.get("/more").get_data(as_text=True)

    assert "dev · 2b8e6c0 · Dec 4" in html
    assert "Build 202612042101" in html


def test_more_shows_no_version_line_without_one(phone):
    assert "data-build-version" not in phone.get("/more").get_data(as_text=True)


def test_more_is_phone_only(client):
    response = client.get("/more")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")


def test_settings_on_the_phone_names_the_ios_keychain(phone, client):
    phone_html = phone.get("/settings").get_data(as_text=True)
    desktop_html = client.get("/settings").get_data(as_text=True)

    assert "iOS Keychain" in phone_html
    assert "macOS keychain" not in phone_html
    assert "leaves this machine" not in phone_html
    assert "macOS keychain" in desktop_html


def test_phone_numbers_have_at_most_two_decimals(phone, has_data):
    html = phone.get("/dashboard").get_data(as_text=True)

    assert not re.search(r"\d\.\d{3,}", html)
