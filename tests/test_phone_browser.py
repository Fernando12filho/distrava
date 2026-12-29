"""Phone pages in a real browser, at iPhone size. Found on TestFlight (M5):
from the Coach page no tap went anywhere (tabs, Send, week arrows), and long
pages stopped scrolling before their end, the last rows under the tab bar.
Skipped where Playwright isn't installed (it's dev-only)."""

import threading
from datetime import date, datetime, timedelta

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
from werkzeug.serving import make_server  # noqa: E402

from app import create_app  # noqa: E402
from app.coach.keystore import MemoryKeystore  # noqa: E402
from app.coach.providers import FakeProvider  # noqa: E402
from app.coach.week import week_start_for  # noqa: E402
from regression_fixtures import seed_best_effort_runs, seed_load_schedule  # noqa: E402

IPHONE = {"width": 393, "height": 852}


@pytest.fixture()
def fake():
    return FakeProvider([])


@pytest.fixture()
def server(engine, db_session, fake):
    seed_load_schedule(db_session)
    seed_best_effort_runs(db_session)
    store = MemoryKeystore()
    store.set("sk-ant-api03-test-key-not-real")
    app = create_app(
        {"TESTING": True, "ENGINE": engine, "LAYOUT": "phone", "KEYSTORE": store, "PROVIDER_FACTORY": lambda key: fake}
    )
    monday = week_start_for(date.today()).isoformat()
    app.test_client().post(
        "/coach/sessions", data={"template": "running_day", "day_index": str(date.today().weekday()), "week_start": monday}
    )
    srv = make_server("127.0.0.1", 0, app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.port}"
    srv.shutdown()


@pytest.fixture()
def browser():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _open(browser, server, path):
    page = browser.new_page(viewport=IPHONE, has_touch=True)
    page.goto(f"{server}{path}", wait_until="networkidle")
    return page


def _coach(browser, server, pane):
    page = _open(browser, server, "/coach/")
    page.tap(f".p-coach-seg [data-pane={pane}]")
    assert page.evaluate("document.body.dataset.pane") == pane
    return page


# Taps on the Coach page ------------------------------------------------------


@pytest.mark.parametrize("pane", ["chat", "week"])
@pytest.mark.parametrize("tab, path", [("today", "/dashboard"), ("activities", "/activities"), ("more", "/more")])
def test_a_bottom_tab_leaves_the_coach_page(browser, server, pane, tab, path):
    page = _coach(browser, server, pane)

    with page.expect_navigation():
        page.tap(f".p-tabs [data-tab={tab}]")

    assert page.url.split("?")[0].rstrip("/").endswith(path)


def test_tapping_send_in_chat_sends_the_message(browser, server, fake):
    fake.replies.append({"text": "Saturday is free, so the run fits there."})
    page = _coach(browser, server, "chat")

    page.fill(".composer textarea", "Can I move my run?")
    page.tap(".composer button[type=submit]")

    page.wait_for_selector("text=Saturday is free, so the run fits there.", timeout=5000)


def test_tapping_a_session_in_the_week_opens_its_sheet(browser, server):
    page = _coach(browser, server, "week")

    with page.expect_navigation():
        page.locator(".p-pane-week a[href*='session=']").first.tap()

    assert "session=" in page.url


@pytest.mark.parametrize("arrow", ["Previous week", "Next week"])
def test_the_week_arrows_change_the_week(browser, server, arrow):
    page = _coach(browser, server, "week")
    before = page.url

    with page.expect_navigation():
        page.tap(f"[aria-label='{arrow}']")

    assert "week=" in page.url and page.url != before


# Activities load as you scroll -----------------------------------------------


def _scroll_until_settled(page, rounds=12):
    count = -1
    for _ in range(rounds):
        page.evaluate("window.scrollTo(0, document.scrollingElement.scrollHeight)")
        page.wait_for_timeout(300)
        page.wait_for_load_state("networkidle")
        now = page.locator(".p-row").count()
        if now == count:
            break
        count = now
    return count


def test_scrolling_activities_loads_every_one_without_leaving_the_page(browser, server):
    page = _open(browser, server, "/activities")
    total = int(page.inner_text(".p-eyebrow").split()[0])
    assert page.locator(".p-row").count() < total
    page.evaluate("window.__notReloaded = true")

    assert _scroll_until_settled(page) == total
    assert page.evaluate("window.__notReloaded === true")
    assert page.locator("[data-load-more]").count() == 0


def test_a_week_split_across_loads_stays_one_group(browser, server, make_activity):
    # 21 workouts in one week (later than anything seeded, so it lists first)
    # can't fit a page of 10: the week has to continue on the next load.
    monday = datetime(2030, 1, 7, 7, 0)
    for n in range(21):
        start = monday + timedelta(days=n // 3, hours=n % 3)
        make_activity(start_time=start, end_time=start + timedelta(minutes=30), dedup_key=f"split-{n}", source_id=f"split-{n}")
    page = _open(browser, server, "/activities")
    # Read from the server, not the page: the list may already have loaded more.
    first_page, second_page = (
        page.evaluate(
            f"fetch('/activities?page={n}').then((r) => r.text()).then((html) => [...new DOMParser()"
            ".parseFromString(html, 'text/html').querySelectorAll('[data-week]')].map((el) => el.dataset.week))"
        )
        for n in (1, 2)
    )
    assert first_page[-1] == second_page[0], "the test data no longer splits a week across pages"
    _scroll_until_settled(page)

    weeks = page.eval_on_selector_all("[data-week]", "els => els.map((el) => el.dataset.week)")
    assert len(weeks) == len(set(weeks))


# Scrolling to the end --------------------------------------------------------

LONG_PAGES = ["/dashboard", "/activities", "/activities/1", "/coach/", "/more", "/settings", "/import", "/records"]


@pytest.mark.parametrize("path", LONG_PAGES)
def test_scrolled_to_the_end_the_last_content_clears_the_tab_bar(browser, server, path):
    page = _open(browser, server, path)
    page.evaluate("window.scrollTo(0, document.scrollingElement.scrollHeight)")

    content_bottom = page.evaluate(
        # A closed fold's body isn't on screen, though Chromium still sizes it.
        """() => Math.max(...[...document.querySelectorAll('main.p-body *')]
              .filter((el) => { const fold = el.closest('details:not([open])');
                                return !fold || fold.querySelector(':scope > summary').contains(el); })
              .map((el) => el.getBoundingClientRect())
              .filter((r) => r.width > 0 && r.height > 0)
              .map((r) => r.bottom))"""
    )
    tabs_top = page.evaluate("document.querySelector('.p-tabs').getBoundingClientRect().top")

    assert content_bottom <= tabs_top


# Apple Health (M5 #53, DS-25) ---------------------------------------------------

from simulated_export import Workout  # noqa: E402
from simulated_healthkit import FakeHealthKit  # noqa: E402

HEALTH_RUN = Workout("Run", datetime(2026, 11, 8, 10, 45), 48.5, km=8.03, avg_hr=151.0)
HEALTH_LIFT = Workout("Strength", datetime(2026, 11, 9, 16, 36), 33.0, avg_hr=91.0)


@pytest.fixture()
def health():
    return FakeHealthKit([HEALTH_RUN])


@pytest.fixture()
def health_server(tmp_path, health):
    # Syncs run on their own thread here, as on the phone, so the database is a
    # file as on the phone: the shared in-memory connection the other tests use
    # can't take a sync thread and a page request at the same moment.
    app = create_app(
        {"TESTING": True, "DATABASE_URL": f"sqlite:///{tmp_path / 'fitness.db'}", "LAYOUT": "phone", "HEALTH_SOURCE": health}
    )
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.port}"
    srv.shutdown()


def _rows_become(page, count):
    page.wait_for_function(f"document.querySelectorAll('.p-row').length === {count}", timeout=8000)


def test_opening_the_app_brings_new_workouts_in(browser, health_server):
    page = _open(browser, health_server, "/activities")

    _rows_become(page, 1)
    page.wait_for_selector("[data-health-status]:has-text('synced just now')")


def test_pulling_down_syncs_now(browser, health_server, health):
    page = _open(browser, health_server, "/activities")
    _rows_become(page, 1)
    page.wait_for_load_state("networkidle")
    health.workouts.append(HEALTH_LIFT)

    touch = page.context.new_cdp_session(page)
    touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": 200, "y": 200}]})
    for y in range(210, 330, 15):
        touch.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": 200, "y": y}]})
    assert "Release to sync" in page.inner_text("[data-pull]")
    touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    _rows_become(page, 2)


def test_a_short_pull_does_nothing(browser, health_server, health):
    page = _open(browser, health_server, "/activities")
    _rows_become(page, 1)
    page.wait_for_load_state("networkidle")
    health.workouts.append(HEALTH_LIFT)
    asked = len(health.anchors_asked)

    touch = page.context.new_cdp_session(page)
    touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": 200, "y": 200}]})
    touch.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": 200, "y": 230}]})
    touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    page.wait_for_timeout(1000)

    assert len(health.anchors_asked) == asked


def test_sync_now_shows_it_is_working_then_says_when(browser, health_server, health):
    page = _open(browser, health_server, "/more")
    page.wait_for_selector("[data-health-status]:has-text('synced just now')")
    original = health.workouts_since

    def slow(anchor, limit=None):
        import time
        time.sleep(1.0)
        return original(anchor, limit)

    health.workouts_since = slow
    page.tap("[data-health-sync]")

    page.wait_for_selector("[data-health-sync]:has-text('Syncing…')", timeout=2000)
    page.wait_for_selector("[data-health-sync]:has-text('Sync now')", timeout=8000)
    assert "synced just now" in page.inner_text("[data-health-status]")


def test_a_failed_sync_now_shows_what_went_wrong_and_copies_it(browser, health_server, health):
    context = browser.new_context(viewport=IPHONE, has_touch=True, permissions=["clipboard-read", "clipboard-write"])
    page = context.new_page()
    page.goto(f"{health_server}/more", wait_until="networkidle")
    page.wait_for_selector("[data-health-status]:has-text('synced just now')")
    health.workouts.append(HEALTH_LIFT)
    health.fail_samples_for = {"uuid-1"}

    page.tap("[data-health-sync]")

    page.wait_for_selector("[data-health-error]:has-text('HealthKit query failed')", timeout=8000)
    page.tap("[data-copy-health-detail]")
    page.wait_for_selector("[data-copy-health-detail]:has-text('Copied')")
    assert "in workout_samples" in page.evaluate("navigator.clipboard.readText()")
    context.close()


# DS-28 (#81)
def test_a_synced_run_draws_its_route(browser, health_server, health):
    start = health.workouts_since(None)[0][0]["start"]
    health.routes["uuid-0"] = [(start + n * 60, 40.0 + n / 1000, -74.0 + (n % 5) / 1000, 10.0) for n in range(40)]
    page = _open(browser, health_server, "/activities")
    _rows_become(page, 1)
    page.wait_for_load_state("networkidle")

    page.tap(".p-row")

    page.wait_for_selector("#route-map svg polyline", state="attached", timeout=8000)
    box = page.locator("#route-map svg").bounding_box()
    assert box["height"] >= 180 and box["x"] >= 0 and box["x"] + box["width"] <= IPHONE["width"]


# Found testing the coach on the iPhone (#83) ----------------------------------

LONG = "Saturday is free and the run fits there without clashing with anything else you planned. " * 6


@pytest.fixture()
def goal(db_session):
    # Without a goal the setup question holds the chat at its end and hides the jump.
    from app.models import CoachGoal

    db_session.add(CoachGoal(summary="Run a half", starts_on=date.today(), ends_on=date.today() + timedelta(days=60), setup_open=False))
    db_session.commit()


def _question(*options):
    return {"tool_calls": [{"name": "ask_user", "input": {"question": "Which kind of day?", "options": list(options)}}]}


def _from_end(page):
    return page.evaluate("(() => { const e = document.querySelector('.coach-panel-body'); return e.scrollHeight - e.scrollTop - e.clientHeight; })()")


def _slowly(fake, seconds=1.5):
    import time

    answer = fake.complete
    fake.complete = lambda *a, **k: (time.sleep(seconds), answer(*a, **k))[1]


def _asked_in_a_long_chat(browser, server, fake):
    fake.replies += [{"text": LONG}, {"text": LONG}, _question("Heavy", "Light")]
    page = _coach(browser, server, "chat")
    for n, text in enumerate(("one", "two", "three"), 1):
        page.fill(".composer textarea", text)
        page.tap(".composer button[type=submit]")
        page.wait_for_function(f"document.querySelectorAll('.msg.coach:not(.thinking)').length === {n} && !document.querySelector('.is-saving')")
    page.wait_for_selector(".ask-options")
    return page


def test_tapping_an_answer_shows_it_at_once_and_stays_at_the_newest_message(browser, server, fake, goal):
    page = _asked_in_a_long_chat(browser, server, fake)
    fake.replies.append({"text": "Done. " + LONG})
    _slowly(fake)

    page.locator(".ask-options button").first.tap()

    page.wait_for_selector(".msg.coach.thinking", timeout=1200)
    assert page.locator(".msg.user").last.inner_text() == "Heavy"
    assert not page.locator(".ask-options").is_visible()
    page.wait_for_selector("text=Done.", timeout=6000)
    page.wait_for_selector(".msg.coach.thinking", state="detached")
    page.wait_for_timeout(300)
    assert _from_end(page) <= 2


def test_tapping_an_answer_keeps_what_you_were_typing(browser, server, fake, goal):
    page = _asked_in_a_long_chat(browser, server, fake)
    fake.replies.append({"text": "Done."})
    page.fill(".composer textarea", "and also")

    page.locator(".ask-options button").first.tap()

    page.wait_for_selector("text=Done.")
    page.wait_for_function("!document.querySelector('.is-saving')")
    assert page.input_value(".composer textarea") == "and also"


def test_an_answer_that_fails_can_be_tapped_again(browser, server, fake, goal):
    page = _asked_in_a_long_chat(browser, server, fake)
    page.route("**/ask", lambda route: route.abort())

    page.locator(".ask-options button").first.tap()

    page.wait_for_selector("text=Couldn't reach the coach")
    assert page.locator(".ask-options button").first.is_enabled()
    assert page.locator(".ask-options button").first.inner_text() == "Heavy"
    assert page.input_value(".composer textarea") == ""


def test_plan_this_week_shows_the_coach_working_in_chat(browser, server, fake, goal):
    fake.replies.append({"text": "Your week is planned."})
    _slowly(fake)
    page = _coach(browser, server, "week")

    page.tap("[data-plan-week] button")

    page.wait_for_selector(".msg.coach.thinking", timeout=1200)
    assert page.evaluate("document.body.dataset.pane") == "chat"
    page.wait_for_selector("text=Your week is planned.", timeout=6000)


def test_see_preview_opens_the_week_with_the_preview(browser, server, fake, goal, db_session):
    from app.models import CoachSession

    run = db_session.query(CoachSession).one()
    fake.replies += [
        {"tool_calls": [{"name": "set_planned_effort", "input": {"session_id": run.id, "effort": "easy", "reason": "An easy day."}}]},
        {"text": "Made it easy."},
    ]
    page = _coach(browser, server, "chat")
    page.fill(".composer textarea", "make it easy")
    page.tap(".composer button[type=submit]")

    page.locator("[data-see-preview]").tap()

    assert page.evaluate("document.body.dataset.pane") == "week"
    assert page.locator("form[action$='/accept'] button").first.is_visible()
