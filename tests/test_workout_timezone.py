"""An export writes every date in the offset of the day it was made, so a summer
run in a winter export reads an hour off (#16). Each workout's own HKTimeZone tag
says where it happened; that zone on that day gives the right clock time."""

import zipfile
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from app import parser
from app.models import Activity

try:
    ZoneInfo("America/New_York")
except (ZoneInfoNotFoundError, OSError):
    pytest.skip("no time zone database here (ai-jail: --map /var/db/timezone)", allow_module_level=True)


def _workout(start, end, zone=None, extra=""):
    tag = f'<MetadataEntry key="HKTimeZone" value="{zone}"/>' if zone else ""
    return (
        '<Workout workoutActivityType="HKWorkoutActivityTypeRunning" duration="30.0" durationUnit="min" '
        f'totalDistance="5.0" totalDistanceUnit="km" startDate="{start}" endDate="{end}">{tag}{extra}</Workout>'
    )


def _xml(*elements):
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<HealthData>{"".join(elements)}</HealthData>'.encode()


SUMMER_EXPORT = _workout("2026-01-15 08:00:00 -0400", "2026-01-15 08:30:00 -0400", "America/New_York")
WINTER_EXPORT = _workout("2026-01-15 07:00:00 -0500", "2026-01-15 07:30:00 -0500", "America/New_York")


def _import(tmp_path, db_session, *elements):
    path = tmp_path / "export.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("apple_health_export/export.xml", _xml(*elements))
    return parser.import_apple_health_zip(path, db_session)


def _offset(*elements):
    return parser.parse_apple_health_xml(_xml(*elements))[0]["utc_offset_minutes"]


def test_a_winter_run_in_a_summer_export_shows_its_own_time(tmp_path, db_session):
    _import(tmp_path, db_session, SUMMER_EXPORT)

    activity = db_session.query(Activity).one()
    assert activity.start_time == datetime(2026, 1, 15, 12, 0)
    assert activity.local_start_time == datetime(2026, 1, 15, 7, 0)


def test_a_summer_run_in_a_winter_export_shows_its_own_time():
    assert _offset(_workout("2026-07-15 06:00:00 -0500", "2026-07-15 06:30:00 -0500", "America/New_York")) == -240


def test_a_run_abroad_shows_the_time_there():
    assert _offset(_workout("2026-07-15 06:00:00 -0400", "2026-07-15 06:30:00 -0400", "America/Sao_Paulo")) == -180


def test_a_late_run_counts_on_the_day_it_happened(tmp_path, db_session):
    _import(tmp_path, db_session, _workout("2026-01-16 00:20:00 -0400", "2026-01-16 00:50:00 -0400", "America/New_York"))

    assert db_session.query(Activity).one().local_start_time.date() == date(2026, 1, 15)


def test_exports_made_in_different_seasons_agree(tmp_path, db_session):
    _import(tmp_path, db_session, SUMMER_EXPORT)

    assert _import(tmp_path, db_session, WINTER_EXPORT) == {"imported": 0, "skipped": 1}
    assert db_session.query(Activity).one().utc_offset_minutes == -300


def test_importing_again_corrects_workouts_already_there(tmp_path, db_session):
    _import(tmp_path, db_session, SUMMER_EXPORT)
    db_session.query(Activity).one().utc_offset_minutes = -240
    db_session.commit()

    _import(tmp_path, db_session, SUMMER_EXPORT)

    db_session.expire_all()
    assert db_session.query(Activity).one().utc_offset_minutes == -300


@pytest.mark.parametrize("zone", [None, "Not/AZone", "../etc/passwd", ""])
def test_without_a_usable_zone_the_exports_offset_stays(zone):
    assert _offset(_workout("2026-01-15 08:00:00 -0400", "2026-01-15 08:30:00 -0400", zone)) == -240


def test_another_records_zone_is_not_taken_for_the_workouts():
    sleep = (
        '<Record type="HKCategoryTypeIdentifierSleepAnalysis" startDate="2026-01-14 23:00:00 -0400" '
        'endDate="2026-01-15 06:00:00 -0400" value="x"><MetadataEntry key="HKTimeZone" value="Asia/Tokyo"/></Record>'
    )

    assert _offset(sleep, _workout("2026-01-15 08:00:00 -0400", "2026-01-15 08:30:00 -0400")) == -240
    assert _offset(sleep, SUMMER_EXPORT) == -300


def test_one_workouts_zone_does_not_carry_over_to_the_next():
    untagged = _workout("2026-01-20 08:00:00 -0400", "2026-01-20 08:30:00 -0400")

    windows = parser.parse_apple_health_xml(_xml(SUMMER_EXPORT, untagged))

    assert [w["utc_offset_minutes"] for w in windows] == [-300, -240]
