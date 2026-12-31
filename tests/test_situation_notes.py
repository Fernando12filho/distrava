"""Situation notes (#63, UC-16, AC-19): travel, equipment, little time. The coach
proposes one, you accept it, it applies only inside its dates, and you can delete it."""

import json
import re
from datetime import date

import pytest
from sqlalchemy import create_engine, inspect, text

from app import create_app
from app.coach import agent, notes
from app.coach.tools import ToolError
from app.models import CoachNote

from tests.test_coach_contract import TODAY, WEEK_START, _week
from tests.test_preview_undo import WEEK, _add, _ask, _board_rows, _call, _latest, client, fake, frozen_today, keystore  # noqa: F401

TRIP = {"text": "Travelling, dumbbells only", "from": "2026-10-26", "to": "2026-11-08"}


def _remember(note="Travelling, dumbbells only", from_date="2026-10-26", to_date="2026-11-08", reason="So I plan around the trip."):
    return {"name": "remember", "input": {"note": note, "from_date": from_date, "to_date": to_date, "reason": reason}}


def _saved(db_session):
    db_session.expire_all()
    return [(n.text, n.starts_on.isoformat(), n.ends_on.isoformat()) for n in db_session.query(CoachNote)]


def _page(client, week=WEEK):
    return client.get(f"/coach/?week={week}").get_data(as_text=True)


# --- the rules of a note --------------------------------------------------------------


def test_a_note_is_a_text_with_dates():
    assert notes.parse(_remember()["input"], TODAY) == TRIP


@pytest.mark.parametrize(
    "changed, message",
    [
        ({"note": " "}, "text"),
        ({"note": "x" * 121}, "120"),
        ({"from_date": "soon"}, "YYYY-MM-DD"),
        ({"from_date": "2026-11-09"}, "before"),
        ({"from_date": "2026-10-01", "to_date": "2026-10-20"}, "past"),
        # Not a fixed setting: something lasting belongs in the training profile.
        ({"to_date": "2027-10-26"}, "90 days"),
    ],
)
def test_a_note_without_a_clear_end_is_refused(changed, message):
    with pytest.raises(ToolError, match=message):
        notes.parse({**_remember()["input"], **changed}, TODAY)


def test_ac_19_a_week_only_sees_the_notes_inside_it():
    assert notes.during([TRIP], date(2026, 10, 19), date(2026, 10, 25)) == []
    assert notes.during([TRIP], date(2026, 11, 2), date(2026, 11, 8)) == [TRIP]
    assert notes.during([TRIP], date(2026, 11, 9), date(2026, 11, 15)) == []


def test_ac_19_the_coach_gets_only_the_notes_of_the_week_it_reads():
    context = {"week_start": WEEK_START, "today": TODAY, "units": "metric", "profile": {}, "week_check": [], "notes": [TRIP]}

    assert agent.payload(_week(), context)["notes"] == []
    assert agent.payload(_week(), {**context, "week_start": date(2026, 10, 26)})["notes"] == [TRIP]


# --- told, previewed, accepted, undone, deleted -----------------------------------------


def test_nothing_is_saved_until_you_accept(client, db_session, fake):
    fake.replies += [{"tool_calls": [_remember()]}, {"text": "Noted, once you accept."}]

    _ask(client, "I'm travelling for the next two weeks with dumbbells only")

    proposal = _latest(db_session)
    assert proposal.status == "pending"
    assert proposal.changes == ["Note, Oct 26 – Nov 08: Travelling, dumbbells only"]
    assert _saved(db_session) == []
    assert "Note, Oct 26 – Nov 08: Travelling, dumbbells only" in _page(client)

    client.post(f"/coach/proposals/{proposal.id}/accept")
    assert _saved(db_session) == [("Travelling, dumbbells only", "2026-10-26", "2026-11-08")]


def test_discarding_saves_nothing(client, db_session, fake):
    fake.replies += [{"tool_calls": [_remember()]}, {"text": "Noted."}]
    _ask(client)

    client.post(f"/coach/proposals/{_latest(db_session).id}/discard")

    assert _saved(db_session) == []


def test_a_note_and_a_change_are_accepted_and_undone_as_one(client, db_session, fake):
    run = _add(client, db_session, "running_day", 3)
    before = _board_rows(db_session)
    fake.replies += [{"tool_calls": [_remember(), _call("move_session", session_id=run, day=5)]}, {"text": "Done."}]
    _ask(client)
    proposal = _latest(db_session)

    client.post(f"/coach/proposals/{proposal.id}/accept")
    assert len(_saved(db_session)) == 1 and _board_rows(db_session) != before

    client.post(f"/coach/proposals/{proposal.id}/undo")
    assert _saved(db_session) == [] and _board_rows(db_session) == before
    assert _latest(db_session).status == "undone"


def test_undo_still_works_after_you_deleted_the_note(client, db_session, fake):
    fake.replies += [{"tool_calls": [_remember()]}, {"text": "Noted."}]
    _ask(client)
    proposal = _latest(db_session)
    client.post(f"/coach/proposals/{proposal.id}/accept")
    note = db_session.query(CoachNote).one()

    assert client.post(f"/coach/notes/{note.id}/delete", data={"week": WEEK}).status_code == 303
    assert _saved(db_session) == []
    client.post(f"/coach/proposals/{proposal.id}/undo")
    assert _latest(db_session).status == "undone"


def test_a_note_survives_a_question_in_between(client, db_session, fake):
    ask = {"name": "ask_user", "input": {"question": "How often will you train there?", "options": ["Now and then", "Most days"]}}
    fake.replies += [{"tool_calls": [_remember(), ask]}, {"text": "Good, I'll plan around it."}]
    _ask(client)
    _ask(client, "Most days")

    client.post(f"/coach/proposals/{_latest(db_session).id}/accept")
    assert len(_saved(db_session)) == 1


def test_a_number_you_did_not_say_is_refused_in_a_note(client, db_session, fake):
    fake.replies += [{"tool_calls": [_remember(note="Only 25 minutes a day")]}, {"text": "How long do you have?"}]

    _ask(client, "I have little time next week")

    assert _latest(db_session).status == "answer"


# --- on the board ------------------------------------------------------------------------


@pytest.fixture()
def note(db_session):
    saved = CoachNote(text=TRIP["text"], starts_on=date(2026, 10, 26), ends_on=date(2026, 11, 8))
    db_session.add(saved)
    db_session.commit()
    return saved


@pytest.mark.parametrize("layout", ["desktop", "phone"])
def test_ac_19_a_note_shows_on_its_weeks_only_and_can_be_deleted_there(engine, note, layout):
    page = create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": layout}).test_client()

    inside = _page(page, "2026-10-26")
    assert "Travelling, dumbbells only" in inside and "Oct 26 – Nov 08" in inside
    assert f'action="/coach/notes/{note.id}/delete"' in inside
    assert "Travelling" not in _page(page, "2026-11-09")


def test_ac_19_the_coach_hears_a_note_when_planning_its_week(client, fake, note):
    fake.replies += [{"text": "OK."}, {"text": "OK."}]
    client.post("/coach/weeks/2026-10-26/ask", data={"message": "Plan my week"})
    client.post("/coach/weeks/2026-11-09/ask", data={"message": "Plan my week"})

    weeks = [json.loads(re.search(r"<week>(.*)</week>", c["messages"][-1]["content"], re.S).group(1)) for c in fake.calls]
    assert weeks[0]["notes"] == [TRIP]
    assert weeks[1]["notes"] == []


def test_a_note_that_does_not_exist_is_not_found(client):
    assert client.post("/coach/notes/99/delete", data={"week": WEEK}).status_code == 404


def test_an_existing_database_gains_the_dates(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    with create_engine(url).begin() as conn:
        conn.execute(text("CREATE TABLE coach_notes (id INTEGER PRIMARY KEY, created_at DATETIME, text TEXT NOT NULL, tags JSON NOT NULL)"))

    app = create_app({"TESTING": True, "DATABASE_URL": url})

    assert {"starts_on", "ends_on"} <= {c["name"] for c in inspect(app.engine).get_columns("coach_notes")}
    assert "notes" in {c["name"] for c in inspect(app.engine).get_columns("coach_proposals")}
