"""Phone Activities list (DS-17) and run page (DS-18), M5 #47."""

import re
from datetime import date, datetime, time, timedelta

import pytest

from app import create_app


@pytest.fixture()
def phone(engine):
    return create_app({"TESTING": True, "ENGINE": engine, "LAYOUT": "phone"}).test_client()


def _monday(d):
    return d - timedelta(days=d.weekday())


def _at(d, hour=8):
    return datetime.combine(d, time(hour, 0))


def _run(make_activity, day, km=5.0, key="r"):
    start = _at(day)
    return make_activity(
        start_time=start, end_time=start + timedelta(minutes=30), distance_meters=km * 1000,
        dedup_key=f"Run|{key}|{day}", source_id=f"{key}-{day}",
    )


def _lift(make_activity, day, hr=91.0):
    start = _at(day, 18)
    return make_activity(
        activity_type="TraditionalStrengthTraining", start_time=start, end_time=start + timedelta(minutes=33),
        duration_seconds=1980, distance_meters=0.0, avg_hr=hr, max_hr=120.0, elevation_gain_meters=None,
        dedup_key=f"Gym|{day}", source_id=f"gym-{day}",
    )


# DS-17
def test_activities_has_filter_chips(phone, make_activity):
    _run(make_activity, date.today())

    html = phone.get("/activities").get_data(as_text=True)

    chips = re.findall(r'class="p-chip[^"]*"[^>]*href="([^"]+)"', html)
    assert any("type=Run" in href for href in chips)
    assert any("type=Gym" in href for href in chips)


def test_activities_are_grouped_by_week(phone, make_activity):
    this_monday = _monday(date.today())
    _run(make_activity, this_monday, key="a")
    _run(make_activity, this_monday - timedelta(days=7), key="b")
    _run(make_activity, this_monday - timedelta(days=21), key="c")

    html = phone.get("/activities").get_data(as_text=True)
    groups = re.findall(r'<h2 class="p-group">\s*([^<]+?)\s*</h2>', html)

    assert len(groups) == 3
    assert groups[0].startswith("This week")
    assert groups[1].startswith("Last week")


def test_a_run_row_shows_distance_and_a_lift_row_shows_heart_rate(phone, make_activity):
    today = date.today()
    _run(make_activity, today, km=5.02)
    _lift(make_activity, today, hr=91.0)

    html = phone.get("/activities").get_data(as_text=True)
    nums = re.findall(r'<span class="p-row-num">\s*(.*?)\s*</span>', html, re.S)

    assert any("km" in n for n in nums)
    assert any("91" in n and "bpm" in n for n in nums)


def _runs_on_days(make_activity, count):
    today = date.today()
    for n in range(count):
        _run(make_activity, today - timedelta(days=n), key=f"d{n}")


def _load_more_href(html):
    found = re.findall(r'<a[^>]*data-load-more[^>]*href="([^"]+)"|<a[^>]*href="([^"]+)"[^>]*data-load-more', html)
    return [a or b for a, b in found]


# Lazy loading: the phone list grows as you scroll instead of paging.
def test_activities_end_with_a_link_that_loads_older_ones(phone, make_activity):
    _runs_on_days(make_activity, 12)

    first = phone.get("/activities").get_data(as_text=True)
    last = phone.get("/activities?page=2").get_data(as_text=True)

    assert [h.replace("&amp;", "&") for h in _load_more_href(first)] == ["/activities?page=2"]
    assert _load_more_href(last) == []


def test_loading_older_activities_keeps_the_filter(phone, make_activity):
    _runs_on_days(make_activity, 12)

    html = phone.get("/activities?type=Run").get_data(as_text=True)

    (href,) = _load_more_href(html)
    assert "type=Run" in href and "page=2" in href


def test_each_week_group_names_its_week(phone, make_activity):
    this_monday = _monday(date.today())
    _run(make_activity, this_monday, key="a")
    _run(make_activity, this_monday - timedelta(days=7), key="b")

    html = phone.get("/activities").get_data(as_text=True)

    assert re.findall(r'data-week="([\d-]+)"', html) == [
        this_monday.isoformat(), (this_monday - timedelta(days=7)).isoformat()
    ]


def test_activities_page_has_no_page_numbers(phone, make_activity):
    _runs_on_days(make_activity, 12)

    html = phone.get("/activities").get_data(as_text=True)

    assert "p-pager" not in html and "1 / 2" not in html


def test_activities_page_has_no_desktop_table(phone, make_activity):
    _run(make_activity, date.today())

    html = phone.get("/activities").get_data(as_text=True)

    assert "table-header-row" not in html


# DS-18
def test_run_page_shows_six_stats(phone, make_activity):
    run = _run(make_activity, date.today())

    html = phone.get(f"/activities/{run.id}").get_data(as_text=True)

    assert len(re.findall(r"data-stat=", html)) == 6


def test_run_page_shows_one_chart_at_a_time(phone, make_activity):
    run = _run(make_activity, date.today())

    html = phone.get(f"/activities/{run.id}").get_data(as_text=True)

    assert re.findall(r'data-chart="(\w+)"', html) == ["pace", "hr", "elev"]
    for canvas in ("paceChart", "hrChart", "elevChart"):
        assert f'id="{canvas}"' in html


def test_run_page_goes_back_to_activities_and_walks_to_neighbours(phone, make_activity):
    today = date.today()
    _run(make_activity, today - timedelta(days=1), key="old")
    run = _run(make_activity, today, key="new")

    html = phone.get(f"/activities/{run.id}").get_data(as_text=True)

    assert 'href="/activities"' in html
    assert 'data-nav="older"' in html


def test_run_page_asks_how_hard_it_was(phone, make_activity):
    run = _run(make_activity, date.today())

    html = phone.get(f"/activities/{run.id}").get_data(as_text=True)

    assert "How hard was the whole session?" in html
    assert f'action="/activities/{run.id}/effort"' in html


def test_a_lift_has_no_chart_switch(phone, make_activity):
    lift = _lift(make_activity, date.today())

    html = phone.get(f"/activities/{lift.id}").get_data(as_text=True)

    assert "data-chart=" not in html
    assert "How hard was the whole session?" in html


def test_phone_activity_pages_have_at_most_two_decimals(phone, make_activity):
    run = _run(make_activity, date.today(), km=5.0234567)

    for path in ("/activities", f"/activities/{run.id}"):
        assert not re.search(r"\d\.\d{3,}", phone.get(path).get_data(as_text=True)), path


# DS-28 (#81): the route on a run --------------------------------------------------


def _with_points(db_session, activity, points):
    from app.models import ActivityStream

    n = 20
    lat = [40.0 + i / 1000 if i < points else None for i in range(n)]
    lon = [-74.0 + (i % 5) / 1000 if i < points else None for i in range(n)]
    data = {"time": [i * 60 for i in range(n)], "hr": [140] * n, "distance": [i * 200.0 for i in range(n)], "lat": lat, "lon": lon, "elevation": [None] * n}
    db_session.add(ActivityStream(activity_id=activity.id, stream_data=data))
    db_session.commit()


def test_a_run_with_gps_has_its_route_above_the_charts(phone, make_activity, db_session):
    run = _run(make_activity, date.today())
    _with_points(db_session, run, 20)

    html = phone.get(f"/activities/{run.id}").get_data(as_text=True)

    assert html.index('id="route-map"') < html.index("data-chart=")
    assert "No GPS route recorded" not in html


@pytest.mark.parametrize("points", [0, 1])
def test_a_run_without_gps_says_so_in_one_line(phone, make_activity, db_session, points):
    run = _run(make_activity, date.today())
    _with_points(db_session, run, points)

    html = phone.get(f"/activities/{run.id}").get_data(as_text=True)

    assert 'id="route-map"' not in html
    assert "No GPS route recorded" in html


def test_a_lift_says_nothing_about_routes(phone, make_activity):
    html = phone.get(f"/activities/{_lift(make_activity, date.today()).id}").get_data(as_text=True)

    assert "route" not in re.sub(r"<script.*?</script>", "", html, flags=re.S).lower()


# DS-31 (#83): back goes where you came from ----------------------------------------


def _back(html):
    return re.search(r'<a class="p-back" href="([^"]+)">‹ ([^<]+)</a>', html).groups()


def test_back_goes_to_activities_unless_told_otherwise(phone, make_activity):
    run = _run(make_activity, date.today())

    for query in ("", "?from=nowhere", "?from=coach", "?from=coach&week=soon", "?from=https://example.com"):
        assert _back(phone.get(f"/activities/{run.id}{query}").get_data(as_text=True)) == ("/activities", "Activities"), query


def test_an_activity_opened_from_the_coach_goes_back_to_that_week(phone, make_activity):
    run = _run(make_activity, date.today())
    week = (date.today() - timedelta(days=date.today().weekday())).isoformat()

    html = phone.get("/coach/").get_data(as_text=True)
    link = re.search(rf'href="(/activities/{run.id}[^"]*)"', html).group(1).replace("&amp;", "&")

    assert _back(phone.get(link).get_data(as_text=True)) == (f"/coach/?week={week}", "Coach")


def test_an_activity_opened_from_today_goes_back_to_today(phone, make_activity):
    run = _run(make_activity, date.today())

    html = phone.get("/dashboard").get_data(as_text=True)
    link = re.search(rf'href="(/activities/{run.id}[^"]*)"', html).group(1).replace("&amp;", "&")

    assert _back(phone.get(link).get_data(as_text=True)) == ("/dashboard", "Today")


def test_rating_or_browsing_from_there_keeps_the_way_back(phone, make_activity):
    run = _run(make_activity, date.today())
    _run(make_activity, date.today() - timedelta(days=1))

    html = phone.get(f"/activities/{run.id}?from=today").get_data(as_text=True)

    older = re.search(r'data-nav="older" href="([^"]+)"', html).group(1)
    assert _back(phone.get(older).get_data(as_text=True)) == ("/dashboard", "Today")
    came_from = re.search(r'name="next" value="([^"]+)"', html).group(1)
    rated = phone.post(f"/activities/{run.id}/effort", data={"rpe": "4", "next": came_from}, follow_redirects=True)
    assert _back(rated.get_data(as_text=True)) == ("/dashboard", "Today")
