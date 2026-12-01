"""AC-17: the coach can stop and ask; your answer continues the same request with its draft.

Written before the code. The contract:

    ask_user(question, options)   2–4 short options; you may also type your own answer
    agent.propose(...)            returns {"status": "asking", "question", "options", "resume"}
    agent.propose(..., resume=…)  with the answer as `request`, picks up where it stopped

On the page the question shows in the chat with one button per option; each
posts to the same ask route as a typed message. Nothing reaches the board, and
no preview shows, until the coach finishes.
"""

import json
import re

import pytest
from sqlalchemy import text

from app import create_app
from app.coach import agent
from app.coach.providers import FakeProvider
from app.models import CoachProposal, CoachSession

from tests.test_agent_loop import CAT
from tests.test_coach_contract import TODAY, WEEK_START, _move, _week
from tests.test_preview_undo import WEEK, _add, _ask, _board_rows, _call, _latest, client, fake, frozen_today, keystore, week  # noqa: F401

OPTIONS = ["Friday", "Saturday"]


def _question(question="Which day suits you?", options=OPTIONS):
    return {"name": "ask_user", "input": {"question": question, "options": list(options)}}


def _propose(fake, request="Move Thursday's run", resume=None):
    def complete(system, messages, tools):
        return fake.complete("coach", system=system, messages=messages, tools=tools)

    return agent.propose(
        complete,
        week=_week(),
        catalog=CAT,
        rebalancer_sessions=[],
        request=request,
        context={"week_start": WEEK_START, "today": TODAY, "units": "metric", "profile": {}, "goal": None, "week_check": []},
        readers={},
        **({"resume": resume} if resume is not None else {}),
    )


def _results(call):
    return [b for m in call["messages"] if isinstance(m["content"], list) for b in m["content"] if b.get("type") == "tool_result"]


def _sent_back(fake):
    """What the app told the coach about its last tool calls, lower-cased."""
    return json.dumps(_results(fake.calls[-1])[-1]["content"]).lower()


# --- the tool ---------------------------------------------------------------------------


def test_ask_user_is_a_strict_tool_with_a_question_and_options():
    tool = next(t for t in agent.tool_definitions() if t["name"] == "ask_user")

    assert tool["strict"] is True
    assert set(tool["input_schema"]["required"]) == {"question", "options"}
    assert tool["input_schema"]["additionalProperties"] is False


# --- pausing and resuming (pure) ----------------------------------------------------------


def test_ac17_asking_pauses_the_request_with_the_question_and_options():
    fake = FakeProvider([{"tool_calls": [_question()]}])

    result = _propose(fake)

    assert result["status"] == "asking"
    assert (result["question"], result["options"]) == ("Which day suits you?", OPTIONS)
    assert len(fake.calls) == 1


def test_ac17_the_answer_resumes_with_the_same_draft():
    fake = FakeProvider([{"tool_calls": [_move(day=4), _question()]}, {"text": "Kept it on Friday."}])
    paused = _propose(fake)

    result = _propose(fake, request="Friday", resume=paused["resume"])

    assert result["status"] == "pending"
    assert any("Fri" in line for line in result["changes"])


def test_ac17_the_coach_receives_the_answer_as_the_reply_to_its_question():
    fake = FakeProvider([{"tool_calls": [_question()]}, {"text": "Saturday it is."}])
    paused = _propose(fake)

    _propose(fake, request="Saturday", resume=paused["resume"])

    answered = [r for r in _results(fake.calls[1]) if "Saturday" in json.dumps(r["content"])]
    assert len(answered) == 1


def test_what_survives_the_pause_is_plain_data_that_can_be_stored():
    fake = FakeProvider([{"tool_calls": [_move(day=4), _question()]}])

    resume = _propose(fake)["resume"]

    assert json.loads(json.dumps(resume)) == resume


def test_ac14_a_pause_does_not_reset_the_step_cap():
    cap = agent.llm_config.TASKS["coach"]["max_steps"]
    reads = [{"tool_calls": [{"name": "check_plan", "input": {}}]} for _ in range(cap)]
    fake = FakeProvider([{"tool_calls": [_question()]}, *reads, {"text": "Done."}])
    paused = _propose(fake)

    result = _propose(fake, request="Friday", resume=paused["resume"])

    assert len(fake.calls) <= cap
    assert result["status"] != "asking"


@pytest.mark.parametrize("options", [[], ["Only one"], ["a", "b", "c", "d", "e"], ["Friday", "Friday"], ["x" * 81, "y"]])
def test_a_question_with_unusable_options_goes_back_to_the_coach_not_to_you(options):
    fake = FakeProvider([{"tool_calls": [_question(options=options)]}, {"text": "Which day suits you, Friday or Saturday?"}])

    result = _propose(fake)

    assert result["status"] != "asking"
    assert len(fake.calls) == 2
    assert "options" in _sent_back(fake) and "unknown tool" not in _sent_back(fake)


def test_a_question_with_an_invented_number_goes_back_like_any_other_words():
    fake = FakeProvider([{"tool_calls": [_question("Should the run be 13.37 km?")]}, {"text": "How far should the run be?"}])

    result = _propose(fake)

    assert result["status"] != "asking"
    assert "13.37" in _sent_back(fake) and "unknown tool" not in _sent_back(fake)


def test_a_question_may_use_numbers_the_week_already_holds():
    fake = FakeProvider([{"tool_calls": [_question("Keep the run at 8000 metres?", ["Yes", "No"])]}])

    assert _propose(fake)["status"] == "asking"


# --- on the page --------------------------------------------------------------------------


def _thread(client):
    html = client.get(f"/coach/?week={WEEK}").get_data(as_text=True)
    return html, html[html.index("coach-panel-body") :]


def _pause(client, fake, week, with_move=True):
    calls = ([_call("move_session", session_id=week["run"], day=5)] if with_move else []) + [_question()]
    fake.replies.append({"tool_calls": calls})
    return _ask(client)


def test_ac17_the_question_shows_in_the_chat_with_a_button_per_option(client, fake, week):
    _pause(client, fake, week)

    html, thread = _thread(client)

    assert "Which day suits you?" in thread
    for option in OPTIONS:
        assert re.search(rf'name="message"[^>]*value="{option}"', thread)
    assert f'action="/coach/weeks/{WEEK}/ask"' in thread


def test_ac15_while_the_coach_waits_nothing_is_on_the_board_and_no_preview_shows(client, db_session, fake, week):
    before = _board_rows(db_session)

    _pause(client, fake, week)

    html, _ = _thread(client)
    assert _board_rows(db_session) == before
    assert "proposal-bar" not in html and "ghost-add" not in html


def test_ac17_tapping_an_option_finishes_the_request_with_the_earlier_change(client, db_session, fake, week):
    _pause(client, fake, week)
    fake.replies.append({"text": "Saturday is free."})

    _ask(client, "Saturday")

    proposal = _latest(db_session)
    assert proposal.status == "pending"
    assert any("Sat" in line for line in proposal.changes)
    assert "proposal-bar" in _thread(client)[0]


def test_typing_your_own_answer_resumes_too(client, db_session, fake, week):
    _pause(client, fake, week)
    fake.replies.append({"text": "Sunday works."})

    _ask(client, "Neither, make it Sunday")

    assert "Neither, make it Sunday" in json.dumps(_results(fake.calls[1]))
    assert _latest(db_session).status == "pending"


def test_an_answered_question_keeps_its_text_but_loses_its_buttons(client, fake, week):
    _pause(client, fake, week, with_move=False)
    fake.replies.append({"text": "Saturday it is."})
    _ask(client, "Saturday")

    _, thread = _thread(client)

    assert "Which day suits you?" in thread
    assert not re.search(r'name="message"[^>]*value="Friday"', thread)


def test_the_question_is_still_there_after_a_reload(client, fake, week):
    _pause(client, fake, week)

    first, again = _thread(client)[1], _thread(client)[1]

    assert "Which day suits you?" in first and "Which day suits you?" in again


def test_accepting_after_an_answer_applies_the_whole_draft(client, db_session, fake, week):
    _pause(client, fake, week)
    fake.replies.append({"text": "Saturday is free."})
    _ask(client, "Saturday")

    client.post(f"/coach/proposals/{_latest(db_session).id}/accept")

    db_session.expire_all()
    assert db_session.get(CoachSession, week["run"]).day_index == 5


def test_a_new_chat_drops_the_open_question_and_its_draft(client, db_session, fake, week):
    before = _board_rows(db_session)
    _pause(client, fake, week)

    client.post("/coach/conversations", data={"week": WEEK})
    fake.replies.append({"text": "Hello."})
    _ask(client, "Saturday")

    assert _results(fake.calls[1]) == []
    assert _board_rows(db_session) == before
    assert _latest(db_session).status != "pending"


def test_the_coach_asking_twice_in_one_request_works(client, db_session, fake, week):
    _pause(client, fake, week)
    fake.replies.append({"tool_calls": [_question("Easy or hard?", ["Easy", "Hard"])]})
    _ask(client, "Saturday")
    fake.replies.append({"text": "Saturday is free."})

    _ask(client, "Easy")

    assert _latest(db_session).status == "pending"
    assert any("Sat" in line for line in _latest(db_session).changes)


def test_an_edit_made_while_the_coach_waits_is_not_overwritten(client, db_session, fake, week):
    _pause(client, fake, week)
    client.post(f"/coach/sessions/{week['run']}/move", data={"day_index": "4"})
    fake.replies.append({"text": "Saturday is free."})
    _ask(client, "Saturday")

    client.post(f"/coach/proposals/{_latest(db_session).id}/accept")

    db_session.expire_all()
    assert db_session.get(CoachSession, week["run"]).day_index == 4


def test_every_call_of_a_paused_request_is_still_counted(client, db_session, fake, week):
    from app.models import CoachLlmCall

    _pause(client, fake, week)
    fake.replies.append({"text": "Saturday is free."})
    _ask(client, "Saturday")

    assert db_session.query(CoachLlmCall).count() == 2


# --- databases made before this existed ------------------------------------------------------

OLD_STATUSES = "('answer', 'failed', 'pending', 'accepted', 'discarded', 'stale', 'undone')"


def test_a_question_can_be_stored_in_a_database_created_before_ask_user(engine, keystore, fake):
    # SQLite can't change a CHECK on an existing table, and your real database has the old one.
    with engine.begin() as conn:
        ddl = conn.execute(text("SELECT sql FROM sqlite_master WHERE name = 'coach_proposals'")).scalar()
        conn.execute(text("DROP TABLE coach_proposals"))
        conn.execute(text(re.sub(r"status IN \([^)]*\)", f"status IN {OLD_STATUSES}", ddl)))
    old = create_app({"TESTING": True, "ENGINE": engine, "KEYSTORE": keystore, "PROVIDER_FACTORY": lambda key: fake}).test_client()
    old.post("/coach/sessions", data={"template": "running_day", "day_index": "3", "week_start": WEEK})
    fake.replies.append({"tool_calls": [_question()]})

    response = _ask(old)

    assert response.status_code == 303
    assert "Which day suits you?" in old.get(f"/coach/?week={WEEK}").get_data(as_text=True)
