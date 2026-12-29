"""The library (research/exercise-catalog.md, research/mobility.md): what each
exercise trains, what to do when a machine is taken, and how it looks."""

import html
import re
from pathlib import Path

import pytest

from app import create_app, library
from app.coach.catalog import CATALOG
from app.models import CoachSession

ROOT = Path(__file__).resolve().parent.parent
RESEARCH = (ROOT / "research" / "exercise-catalog.md").read_text() + (ROOT / "research" / "mobility.md").read_text()
PICTURES = ROOT / "app" / "static" / "exercises"
BY_SLUG = {e["slug"]: e for e in CATALOG}


@pytest.fixture()
def phone(engine):
    return create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": "phone"}).test_client()


def _text(response):
    return re.sub(r"\s+", " ", response.get_data(as_text=True))


# --- content --------------------------------------------------------------------


def test_every_strength_and_mobility_exercise_is_explained():
    expected = {e["slug"] for e in CATALOG if e["category"] in ("strength", "mobility", "stretching")}
    # A whole-body routine, not one exercise.
    assert set(library.DETAILS) == expected - {"full_body_stretch"}


def test_every_library_entry_is_in_the_catalog_and_says_how_it_goes():
    for slug, detail in library.DETAILS.items():
        assert slug in BY_SLUG, slug
        assert detail["how"].endswith("."), slug
        assert detail["level"] in library.LEVELS, slug


def test_every_muscle_lists_known_exercises_and_a_research_note():
    for muscle in library.MUSCLES:
        listed = library.exercise_slugs(muscle)
        assert listed and len(listed) == len(set(listed)), muscle["key"]
        assert set(listed) <= set(library.DETAILS), muscle["key"]
        assert muscle["note"], muscle["key"]


def test_sources_come_only_from_the_research_files():
    for entry in [*library.MUSCLES, library.MOBILITY]:
        for source in entry["sources"]:
            name, year = source.rsplit(" ", 1)
            assert name in RESEARCH and year in RESEARCH, source


def test_every_picture_exists_twice_and_is_a_plain_drawing():
    assert (PICTURES / "LICENSE.md").read_text().count("CC BY-SA 4.0")
    with_picture = {s for s, d in library.DETAILS.items() if d["picture"]}
    assert {p.name for p in PICTURES.glob("*.svg")} == {f"{s}-{n}.svg" for s in with_picture for n in (1, 2)}
    for path in PICTURES.glob("*.svg"):
        text = path.read_text().lower()
        assert "<script" not in text and "http" not in text.replace("http://www.w3.org", ""), path.name


@pytest.mark.parametrize(
    "slug, expected",
    [
        ("bench_press", ["dumbbell_bench_press", "push_up", "machine_chest_press"]),
        ("pull_up", ["lat_pulldown"]),
        ("lat_pulldown", ["pull_up"]),
        ("back_squat", ["leg_press", "goblet_squat", "walking_lunge"]),
        ("romanian_deadlift", []),
        ("easy_run", []),
    ],
)
def test_swaps_train_the_same_movement(slug, expected):
    assert library.swaps_for(slug) == expected


# --- pages ----------------------------------------------------------------------


@pytest.mark.parametrize("layout", ["client", "phone"])
def test_the_library_opens_with_muscles_and_mobility_and_no_pictures(request, layout):
    text = _text(request.getfixturevalue(layout).get("/library"))

    for muscle in library.MUSCLES:
        assert f'/library/muscles/{muscle["key"]}' in text
    assert "/library/exercises/calf_stretch" in text
    assert "<img" not in text


@pytest.mark.parametrize("layout", ["client", "phone"])
def test_a_muscle_page_lists_its_exercises_with_level_and_no_pictures(request, layout):
    text = _text(request.getfixturevalue(layout).get("/library/muscles/hamstrings"))

    assert "Romanian deadlift" in text and "Seated leg curl" in text
    assert "Learn first" in text
    assert "Morin 2025" in text
    assert "<img" not in text


@pytest.mark.parametrize("layout", ["client", "phone"])
def test_an_exercise_page_shows_how_swaps_pictures_and_credit(request, layout):
    text = _text(request.getfixturevalue(layout).get("/library/exercises/bench_press"))

    assert library.DETAILS["bench_press"]["how"] in html.unescape(text)
    assert text.count("<img") == 2
    assert "Everkinetic" in text and "CC BY-SA 4.0" in text
    assert "/library/exercises/push_up" in text


def test_an_exercise_without_a_picture_shows_no_empty_box_or_credit(client):
    text = _text(client.get("/library/exercises/hip_thrust"))

    assert "<img" not in text and "Everkinetic" not in text


def test_a_close_picture_says_what_differs(client):
    assert library.DETAILS["lat_pulldown"]["picture_note"] in _text(client.get("/library/exercises/lat_pulldown"))


@pytest.mark.parametrize("path", ["/library/muscles/nope", "/library/exercises/nope", "/library/exercises/easy_run"])
def test_unknown_pages_are_not_found(client, path):
    assert client.get(path).status_code == 404


def test_mobility_makes_no_claims_and_counts_nothing(client):
    text = _text(client.get("/library"))

    assert "not been shown to prevent injuries" in text
    assert "streak" not in text and "missed" not in text


def test_the_menus_lead_to_the_library(client, phone):
    assert 'href="/library"' in _text(client.get("/dashboard"))
    assert 'href="/library"' in _text(phone.get("/more"))


# --- on the Coach week ----------------------------------------------------------


def _chest_day(client, db_session):
    client.post("/coach/sessions", data={"template": "chest_triceps", "day_index": "2", "week_start": "2026-10-19"})
    db_session.expire_all()
    return db_session.query(CoachSession).one()


@pytest.mark.parametrize("layout", ["client", "phone"])
def test_good_swaps_come_first_in_the_swap_list_and_only_once(request, layout, db_session):
    client = request.getfixturevalue(layout)
    session = _chest_day(client, db_session)
    page = client.get(f"/coach/?week=2026-10-19&session={session.id}").get_data(as_text=True)
    form = re.search(r'action="/coach/items/%d/swap".*?</form>' % session.items[0].id, page, re.S).group(0)

    groups = re.findall(r'<optgroup label="([^"]+)">(.*?)</optgroup>', form, re.S)
    assert groups[0][0] == "Good swaps"
    assert re.findall(r'value="(\w+)"', groups[0][1]) == ["dumbbell_bench_press", "push_up", "machine_chest_press"]
    slugs = re.findall(r'<option value="(\w+)"', form)
    assert len(slugs) == len(set(slugs))


@pytest.mark.parametrize("layout", ["client", "phone"])
def test_an_exercise_on_the_week_opens_its_page_and_back_returns_to_the_week(request, layout, db_session):
    client = request.getfixturevalue(layout)
    session = _chest_day(client, db_session)
    page = client.get(f"/coach/?week=2026-10-19&session={session.id}").get_data(as_text=True)

    assert "/library/exercises/bench_press?from=coach&amp;week=2026-10-19" in page
    text = _text(client.get("/library/exercises/bench_press?from=coach&week=2026-10-19"))
    assert 'href="/coach/?week=2026-10-19"' in text
    assert "/library/exercises/push_up?from=coach&amp;week=2026-10-19" in text


def test_the_coach_is_told_mobility_is_optional():
    from app.coach import agent

    assert "RULE-MOB-06" in agent._INSTRUCTIONS


def test_exercises_that_need_a_machine_or_bench_are_not_offered_as_bodyweight():
    assert BY_SLUG["back_extension"]["equipment"] == "machine"
