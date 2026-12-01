"""Leaving the page doesn't stop the coach.

The page streams the coach's answer as it's written (#43). Going to another
page drops that stream; the request must still finish and be saved, so the
answer is there when you come back.
"""

import http.client
import json
import threading
import time
from urllib.parse import urlencode

import pytest
from werkzeug.serving import make_server

from app import create_app
from app.coach.keystore import MemoryKeystore
from app.coach.providers import FakeProvider
from app.models import CoachLlmCall, CoachProposal

WEEK = "2026-10-19"


class GatedFake(FakeProvider):
    """Answers the first call at once and holds the second until the test lets it go."""

    def __init__(self, replies):
        super().__init__(replies)
        self.gate = threading.Event()

    def complete(self, task, system, messages, tools=None, on_text=None):
        if self.calls:
            assert self.gate.wait(5), "the test never released the coach"
        return super().complete(task, system, messages, tools=tools, on_text=on_text)


@pytest.fixture()
def coach(engine):
    fake = GatedFake([
        {"tool_calls": [{"name": "check_plan", "input": {}}]},
        {"text": "Your week looks balanced. Nothing to change."},
    ])
    store = MemoryKeystore()
    store.set("sk-ant-api03-Abc_def-123456789")
    app = create_app({"TESTING": True, "ENGINE": engine, "KEYSTORE": store, "PROVIDER_FACTORY": lambda key: fake})
    app.test_client().post("/coach/sessions", data={"template": "running_day", "day_index": "3", "week_start": WEEK})
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield fake, server.port
    fake.gate.set()
    server.shutdown()


def _ask_then_leave(port):
    """Starts a streamed request like the page does, reads the first step, then hangs up."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(
        "POST",
        f"/coach/weeks/{WEEK}/ask",
        body=urlencode({"message": "Is my week OK?"}),
        headers={"Accept": "text/event-stream", "Content-Type": "application/x-www-form-urlencoded"},
    )
    response = conn.getresponse()
    while not response.fp.readline().startswith(b"data: "):
        pass
    response.close()
    conn.close()


def _wait_for(check, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return False


def test_leaving_the_page_mid_answer_still_saves_the_answer(coach, db_session):
    fake, port = coach

    _ask_then_leave(port)
    fake.gate.set()

    def saved():
        db_session.expire_all()
        return db_session.query(CoachProposal).filter_by(reply="Your week looks balanced. Nothing to change.").count() == 1

    assert _wait_for(saved)


def test_leaving_the_page_mid_answer_still_records_what_it_cost(coach, db_session):
    fake, port = coach

    _ask_then_leave(port)
    fake.gate.set()

    def recorded():
        db_session.expire_all()
        return db_session.query(CoachLlmCall).count() == 2

    assert _wait_for(recorded)


def test_coming_back_shows_the_answer(coach, db_session):
    fake, port = coach

    _ask_then_leave(port)
    fake.gate.set()

    def shown():
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", f"/coach/?week={WEEK}")
        html = conn.getresponse().read().decode()
        conn.close()
        return "Your week looks balanced." in html

    assert _wait_for(shown)


# --- coming back while the coach is still working ------------------------------------


def _get(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", path)
    response = conn.getresponse()
    body = response.read().decode()
    conn.close()
    return response.status, body


def _is_working(port):
    return json.loads(_get(port, "/coach/working")[1])["working"]


def _post(port, path, data):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("POST", path, body=urlencode(data), headers={"Content-Type": "application/x-www-form-urlencoded"})
    status = conn.getresponse().status
    conn.close()
    return status


def test_coming_back_mid_answer_shows_the_coach_is_still_working(coach):
    fake, port = coach
    _ask_then_leave(port)

    _status, html = _get(port, f"/coach/?week={WEEK}")

    assert "data-coach-working" in html
    assert "Is my week OK?" in html
    assert "Checked the week" in html or "check" in html.lower()


def test_while_the_coach_works_you_cant_start_a_second_request(coach, db_session):
    fake, port = coach
    _ask_then_leave(port)

    assert _post(port, f"/coach/weeks/{WEEK}/ask", {"message": "Plan this week"}) == 409

    fake.gate.set()
    assert _wait_for(lambda: not _is_working(port))
    db_session.expire_all()
    assert [p.request for p in db_session.query(CoachProposal)] == ["Is my week OK?"]


def test_while_the_coach_works_the_page_offers_no_way_to_start_another(coach):
    fake, port = coach
    _ask_then_leave(port)

    _status, html = _get(port, f"/coach/?week={WEEK}")

    assert "data-plan-week" not in html
    assert '<textarea name="message"' not in html or "disabled" in html[html.index('<textarea name="message"') :][:200]


def test_the_page_can_ask_whether_the_coach_is_still_working(coach):
    fake, port = coach
    assert not _is_working(port)

    _ask_then_leave(port)
    assert _is_working(port)
    assert json.loads(_get(port, "/coach/working")[1])["request"] == "Is my week OK?"

    fake.gate.set()
    assert _wait_for(lambda: not _is_working(port))


def test_a_coach_that_fails_mid_request_does_not_stay_working(engine, db_session):
    from app.coach.providers import ProviderError

    store = MemoryKeystore()
    store.set("sk-ant-api03-Abc_def-123456789")
    fake = FakeProvider([ProviderError("Anthropic is overloaded right now.")])
    client = create_app({"TESTING": True, "ENGINE": engine, "KEYSTORE": store, "PROVIDER_FACTORY": lambda key: fake}).test_client()
    client.post("/coach/sessions", data={"template": "running_day", "day_index": "3", "week_start": WEEK})

    client.post(f"/coach/weeks/{WEEK}/ask", data={"message": "Is my week OK?"})

    assert client.get("/coach/working").get_json()["working"] is False
    assert "data-coach-working" not in client.get(f"/coach/?week={WEEK}").get_data(as_text=True)


def test_in_a_browser_coming_back_shows_the_answer_without_a_reload(coach):
    sync_api = pytest.importorskip("playwright.sync_api")
    fake, port = coach
    base = f"http://127.0.0.1:{port}"
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"{base}/coach/?week={WEEK}", wait_until="networkidle")
        page.fill(".composer textarea", "Is my week OK?")
        page.click(".composer button[type=submit]")
        page.wait_for_selector(".msg-live-steps li")

        page.goto(f"{base}/settings", wait_until="networkidle")
        page.goto(f"{base}/coach/?week={WEEK}", wait_until="networkidle")
        assert page.locator("[data-coach-working]").count() == 1
        assert page.locator(".composer textarea").is_disabled()

        page.evaluate("window.__notReloaded = true")
        fake.gate.set()
        page.wait_for_selector("text=Your week looks balanced.", timeout=8000)
        assert page.evaluate("window.__notReloaded === true")
        assert page.locator("[data-coach-working]").count() == 0
        browser.close()
