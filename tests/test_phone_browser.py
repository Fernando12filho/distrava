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
