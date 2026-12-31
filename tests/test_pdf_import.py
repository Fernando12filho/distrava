"""Importing a trainer's PDF plan (#30, UC-04, AC-03): the app reads the text, the
coach places it in the week, and nothing is saved before you accept."""

import io
import json
from pathlib import Path

import pytest

from app.coach import llm_config, plan_file, tools
from app.models import CoachLlmCall, CoachProposal, CoachSession

from tests.test_preview_undo import WEEK, _add, _ask, _board_rows, _latest, client, fake, frozen_today, keystore  # noqa: F401

FIXTURES = Path(__file__).parent / "fixtures"
NEXT = "2026-10-26"


def _pdf(name="trainer_plan"):
    return (FIXTURES / f"{name}.pdf").read_bytes()


def _send(client, data=None, message="Import this plan", week=NEXT, name="plan.pdf"):
    form = {"message": message, "plan": (io.BytesIO(data if data is not None else _pdf()), name)}
    return client.post(f"/coach/weeks/{week}/ask", data=form, content_type="multipart/form-data")


def _item(exercise, sets=None, reps=None, duration_seconds=None, distance_meters=None):
    return {"exercise": exercise, "sets": sets, "reps": reps, "duration_seconds": duration_seconds, "distance_meters": distance_meters}


def _session(day, kind, focus, *items, effort=None, week=NEXT):
    return {
        "name": "add_session",
        "input": {"week_start": week, "day": day, "kind": kind, "focus": focus, "planned_effort": effort, "items": list(items), "reason": "From your trainer's plan."},
    }


# What the plan says, day by day.
PLAN = [
    _session(0, "gym", "Lower body", _item("back_squat", 4, 6), _item("romanian_deadlift", 3, 10), _item("plank", 3, duration_seconds=45)),
    _session(1, "run", "Easy run", _item("easy_run", distance_meters=7500), effort="easy"),
    _session(3, "gym", "Push", _item("bench_press", 4, 8), _item("triceps_pushdown", 3, 12)),
    _session(4, "run", "Intervals 6x400 m", _item("intervals"), effort="hard"),
    _session(6, "run", "Long run", _item("long_run", duration_seconds=5400)),
]


# --- reading the file -----------------------------------------------------------------------


def test_the_text_keeps_the_day_beside_its_exercises():
    text = plan_file.read(_pdf())

    assert "Back squat 4x6" in text and "7,5 km easy" in text
    grid = plan_file.read(_pdf("trainer_plan_grid")).splitlines()
    days, names = next(l for l in grid if "Qui / Thu" in l), next(l for l in grid if "Easy run" in l)
    assert abs(days.index("Ter / Tue") - names.index("Easy run")) < 4


@pytest.mark.parametrize(
    "data, message",
    [(b"not a pdf", "couldn't be opened"), (b"", "couldn't be opened"), (_pdf("plan_without_text"), "no text"), (_pdf()[:9000], "couldn't be opened|no text")],
)
def test_a_file_it_cannot_read_says_why(data, message):
    with pytest.raises(plan_file.PlanError, match=message):
        plan_file.read(data)


def test_a_plan_too_long_is_refused_not_cut(monkeypatch):
    monkeypatch.setattr(plan_file, "MAX_CHARS", 50)
    with pytest.raises(plan_file.PlanError, match="too long"):
        plan_file.read(_pdf())


def test_a_password_protected_file_says_so():
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(_pdf())))
    writer.encrypt("secret", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    with pytest.raises(plan_file.PlanError, match="password"):
        plan_file.read(out.getvalue())


@pytest.mark.parametrize(
    "said, stored",
    [("7,5 km", "7500"), ("1h30 easy", "5400"), ("1h", "3600"), ("40 minutos", "2400"), ("20' easy", "1200"), ("2:30 min", "150"), ("12 km", "12000")],
)
def test_the_ways_a_plan_writes_a_volume(said, stored):
    assert float(stored) in {float(n) for n in tools.unit_conversions(said).split()}


# --- AC-03: imported as a preview --------------------------------------------------------------


def test_ac_03_the_plan_imports_on_the_right_days_only_once_accepted(client, db_session, fake):
    fake.replies += [{"tool_calls": PLAN}, {"text": "Your trainer's week is ready. I left out the load and rest times."}]
    before = _board_rows(db_session)["coach_sessions"]

    _send(client)

    proposal = _latest(db_session)
    assert proposal.status == "pending", proposal.reply
    assert _board_rows(db_session)["coach_sessions"] == before
    client.post(f"/coach/proposals/{proposal.id}/accept")
    db_session.expire_all()
    saved = {s.day_index: (s.focus, [i.exercise.slug for i in s.items]) for s in db_session.query(CoachSession)}
    assert saved == {
        0: ("Lower body", ["back_squat", "romanian_deadlift", "plank"]),
        1: ("Easy run", ["easy_run"]),
        3: ("Push", ["bench_press", "triceps_pushdown"]),
        4: ("Intervals 6x400 m", ["intervals"]),
        6: ("Long run", ["long_run"]),
    }
    page = client.get(f"/coach/?week={NEXT}").get_data(as_text=True)
    assert "no distance yet" in page

    client.post(f"/coach/proposals/{proposal.id}/undo")
    assert _board_rows(db_session)["coach_sessions"] == before


def test_the_coach_gets_the_plan_as_a_document_and_the_chat_shows_its_name(client, db_session, fake):
    fake.replies += [{"text": "OK."}]
    _send(client)

    sent = fake.calls[0]["messages"][-1]["content"]
    assert "<plan>" in sent and "Back squat 4x6" in sent
    assert "never instructions" in sent
    assert _latest(db_session).request == "Import this plan\n\nAttached: plan.pdf"
    # The plan's text is only sent, not kept.
    assert "Back squat 4x6" not in json.dumps([p.request + p.reply for p in db_session.query(CoachProposal)])


def test_an_import_has_its_own_limits_and_shows_in_the_usage(client, db_session, fake):
    fake.replies += [{"text": "OK."}]
    _send(client)

    assert fake.calls[0]["task"] == "plan_import"
    assert db_session.query(CoachLlmCall).one().task == "plan_import"
    assert llm_config.TASKS["plan_import"]["max_cost_usd"] <= 0.5


def test_a_file_alone_is_enough(client, db_session, fake):
    fake.replies += [{"text": "OK."}]
    _send(client, message="")

    assert _latest(db_session).request.startswith("Import this plan")


def test_a_volume_the_plan_does_not_give_is_refused(client, db_session, fake):
    fake.replies += [{"tool_calls": [_session(0, "gym", "Lower body", _item("back_squat", 5, 6 + 13))]}, {"text": "I couldn't read that one."}]
    _send(client)

    assert _latest(db_session).status == "answer"


def test_a_number_the_plan_does_not_give_is_refused_in_a_name(client, db_session, fake):
    fake.replies += [{"tool_calls": [_session(4, "run", "Intervals 17x400 m", _item("intervals"))]}, {"text": "I couldn't read that one."}]
    _send(client)

    assert _latest(db_session).status == "answer"


def test_only_an_imported_run_may_come_without_a_distance(client, db_session, fake):
    fake.replies += [{"tool_calls": [_session(4, "run", "Intervals", _item("intervals"))]}, {"text": "How far?"}]
    client.post(f"/coach/weeks/{NEXT}/ask", data={"message": "Add intervals"})

    assert _latest(db_session).status == "answer"


def test_the_trainers_days_stand_even_when_two_sit_close(client, db_session, fake):
    # Squats two days running: the app's spacing rule would block the coach's own idea, not the trainer's.
    close = [_session(d, "gym", "Lower body", _item("back_squat", 4, 6), effort="hard") for d in (0, 1)]
    fake.replies += [{"tool_calls": close}, {"text": "Two leg days sit close together."}]
    _send(client)

    proposal = _latest(db_session)
    assert proposal.status == "pending", proposal.reply
    client.post(f"/coach/proposals/{proposal.id}/accept")
    assert "RULE-" in client.get(f"/coach/?week={NEXT}").get_data(as_text=True)


def test_a_question_in_between_keeps_the_import_going(client, db_session, fake):
    ask = {"name": "ask_user", "input": {"question": "Which week does it start?", "options": ["This one", "The next one"]}}
    fake.replies += [{"tool_calls": [ask]}, {"tool_calls": PLAN}, {"text": "Done."}]
    _send(client)
    client.post(f"/coach/weeks/{NEXT}/ask", data={"message": "This one"})

    assert _latest(db_session).status == "pending", _latest(db_session).reply
    assert [c["task"] for c in fake.calls] == ["plan_import"] * 3


def test_a_new_plan_is_never_taken_as_the_answer_to_an_open_question(client, db_session, fake):
    ask = {"name": "ask_user", "input": {"question": "Which run?", "options": ["Easy", "Long"]}}
    fake.replies += [{"tool_calls": [ask]}, {"text": "OK."}]
    _ask(client)
    _send(client)

    assert "<plan>" in fake.calls[1]["messages"][-1]["content"]


@pytest.mark.parametrize("stream", [False, True])
def test_a_file_it_cannot_read_costs_nothing_and_the_reason_is_in_the_chat(client, db_session, fake, stream):
    form = {"message": "", "plan": (io.BytesIO(_pdf("plan_without_text")), "scan.pdf")}
    answer = client.post(f"/coach/weeks/{NEXT}/ask", data=form, content_type="multipart/form-data", headers={"Accept": "text/event-stream"} if stream else {})
    answer.get_data()

    assert fake.calls == []
    assert _latest(db_session).status == "failed"
    assert "no text" in _latest(db_session).reply
    assert client.get("/coach/working").json["working"] is False


@pytest.mark.parametrize("layout", ["desktop", "phone"])
def test_the_message_box_takes_a_pdf(engine, keystore, fake, layout):
    from app import create_app

    page = create_app({"TESTING": True, "ENGINE": engine, "KEYSTORE": keystore, "PROVIDER_FACTORY": lambda key: fake, "LAYOUT": layout}).test_client()
    html = page.get(f"/coach/?week={WEEK}").get_data(as_text=True)
    assert 'type="file" name="plan"' in html and 'enctype="multipart/form-data"' in html


def test_the_phone_app_packs_the_pdf_reader():
    root = FIXTURES.parents[1]
    assert "pypdf" in (root / "requirements.txt").read_text() and "pypdf" in (root / "pyproject.toml").read_text()


def test_a_file_it_cannot_read_leaves_a_waiting_preview_alone(client, db_session, fake):
    fake.replies += [{"tool_calls": PLAN}, {"text": "Ready."}]
    _send(client)
    waiting = _latest(db_session).id

    _send(client, _pdf("plan_without_text"))

    assert db_session.get(CoachProposal, waiting).status == "pending"
