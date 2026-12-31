import tempfile
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from math import ceil
from pathlib import Path
from urllib.parse import urlencode

from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy import and_, func, or_

from app import analytics, library, parser, training_rules
from app.coach.catalog import CATALOG
from app import health_sync as health_sync_module
from app.coach import assistant
from app.coach import profile as training_profile
from app.coach.week import week_start_for
from app.models import Activity, ActivityStream, BestEffort, CoachSession, TrainingProfile, UserSettings

bp = Blueprint("main", __name__)

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
ALLOWED_IMPORT_EXTENSIONS = {".zip", ".gpx", ".csv"}
ACTIVITIES_PER_PAGE = 10
DEFAULT_RESTING_HR = 60
DEFAULT_MAX_HR = 190


def _resolve_hr_profile(settings, today):
    if settings and settings.resting_hr:
        resting_hr = settings.resting_hr
    elif settings and settings.observed_resting_hr:
        resting_hr = settings.observed_resting_hr
    else:
        resting_hr = DEFAULT_RESTING_HR
    if settings and settings.max_hr:
        return resting_hr, settings.max_hr
    if settings and settings.birth_year:
        estimate = analytics.default_max_hr(settings.birth_year, today.year)
    else:
        estimate = DEFAULT_MAX_HR
    # RULE-METRIC-02: a higher max actually reached replaces the estimate.
    observed = settings.observed_max_hr if settings else None
    return resting_hr, max(estimate, observed) if observed else estimate


def get_db():
    if "db_session" not in g:
        g.db_session = current_app.session_factory()
    return g.db_session


@bp.route("/")
def index():
    return redirect(url_for("main.dashboard"))


def _detail_page_title(activity):
    label = analytics.categorize_activity_type(activity.activity_type)["label"]
    # With the time, since two workouts on one day are otherwise the same title.
    return f"{label} · {activity.local_start_time.strftime('%b %d, %Y · %H:%M')}"


# Newest-first like the list, with id breaking ties so equal start times can't loop or strand you.
def _activity_neighbours(db, activity):
    start, own_id = activity.start_time, activity.id
    newer = (
        db.query(Activity)
        .filter(or_(Activity.start_time > start, and_(Activity.start_time == start, Activity.id > own_id)))
        .order_by(Activity.start_time.asc(), Activity.id.asc())
        .first()
    )
    older = (
        db.query(Activity)
        .filter(or_(Activity.start_time < start, and_(Activity.start_time == start, Activity.id < own_id)))
        .order_by(Activity.start_time.desc(), Activity.id.desc())
        .first()
    )
    return newer, older


def _get_units(settings):
    return settings.units if settings and settings.units else "metric"


def _avg_pace_seconds(activity):
    if not activity.distance_meters:
        return None
    return activity.duration_seconds / (activity.distance_meters / 1000)


def _activity_row(activity, units="metric"):
    cat = analytics.categorize_activity_type(activity.activity_type)
    dist_value, dist_unit = analytics.convert_distance(activity.distance_meters, units) if activity.distance_meters else (None, None)
    pace_seconds = _avg_pace_seconds(activity)
    pace_value, _pace_unit = analytics.convert_pace(pace_seconds, units) if pace_seconds is not None else (None, None)
    local_day = activity.local_start_time.date()
    return {
        "id": activity.id,
        "date": activity.local_start_time.strftime("%b %d"),
        # The phone list groups rows by week (DS-17).
        "week_start": local_day - timedelta(days=local_day.weekday()),
        "week_end": local_day + timedelta(days=6 - local_day.weekday()),
        "day": activity.local_start_time.strftime("%a"),
        "category": cat["category"],
        "type": cat["label"],
        "dot": cat["dot"],
        "dist": f"{dist_value:.1f} {dist_unit}" if dist_value is not None else "—",
        "dur": analytics.format_duration(activity.duration_seconds),
        "pace": analytics.format_pace(pace_value) or "—",
        "hr": f"{activity.avg_hr:.0f}" if activity.avg_hr is not None else "—",
    }


def _sort_value(activity, sort_key):
    if sort_key == "dist":
        return activity.distance_meters or 0.0
    if sort_key == "dur":
        return activity.duration_seconds or 0
    if sort_key == "pace":
        pace = _avg_pace_seconds(activity)
        return pace if pace is not None else float("inf")
    if sort_key == "hr":
        return activity.avg_hr if activity.avg_hr is not None else -1
    return activity.start_time


def _qs(overrides):
    params = {k: v for k, v in request.args.to_dict().items()}
    params.update(overrides)
    params = {k: v for k, v in params.items() if v not in (None, "")}
    return "?" + urlencode(params) if params else ""


def _date_param(name):
    raw = request.args.get(name)
    return date.fromisoformat(raw) if raw else None


TYPE_FILTER_OPTIONS = ["All", "Run", "Ride", "Gym", "Other"]
SORT_COLUMNS = [("date", "Date"), ("dist", "Distance"), ("dur", "Duration"), ("pace", "Pace"), ("hr", "HR")]


@bp.route("/activities")
def activity_list():
    db = get_db()
    units = _get_units(db.query(UserSettings).first())
    activities = db.query(Activity).all()

    # Filtering happens in Python on local time: start_time is stored in UTC,
    # so a database filter would put evening runs on the wrong day.
    try:
        date_from = _date_param("from")
        date_to = _date_param("to")
    except ValueError:
        abort(400)
    if date_from:
        activities = [a for a in activities if a.local_start_time.date() >= date_from]
    if date_to:
        activities = [a for a in activities if a.local_start_time.date() <= date_to]

    range_key = request.args.get("range", "all")
    if range_key != "all" and not date_from and not date_to:
        now = datetime.now()
        since = {
            "30": now - timedelta(days=30),
            "90": now - timedelta(days=90),
            "year": datetime(now.year, 1, 1),
        }.get(range_key)
        if since is not None:
            activities = [a for a in activities if a.local_start_time >= since]

    activity_type = request.args.get("type")
    if activity_type and activity_type != "All":
        activities = [
            a for a in activities if analytics.categorize_activity_type(a.activity_type)["category"] == activity_type
        ]

    sort_key = request.args.get("sort", "date")
    sort_dir = request.args.get("dir", "desc")
    activities.sort(key=lambda a: _sort_value(a, sort_key), reverse=(sort_dir != "asc"))

    total = len(activities)
    total_pages = max(1, ceil(total / ACTIVITIES_PER_PAGE))
    page = max(1, min(request.args.get("page", 1, type=int), total_pages))
    start = (page - 1) * ACTIVITIES_PER_PAGE
    page_activities = activities[start : start + ACTIVITIES_PER_PAGE]

    rows = [{**_activity_row(a, units)} for a in page_activities]

    active_type = activity_type or "All"
    type_filters = [
        {"label": t, "active": t == active_type, "href": url_for("main.activity_list") + _qs({"type": t, "page": 1})}
        for t in TYPE_FILTER_OPTIONS
    ]

    sort_links = {}
    for key, _label in SORT_COLUMNS:
        next_dir = "asc" if (sort_key == key and sort_dir == "desc") else "desc"
        sort_links[key] = {
            "href": url_for("main.activity_list") + _qs({"sort": key, "dir": next_dir, "page": 1}),
            "arrow": ("↑" if sort_dir == "asc" else "↓") if sort_key == key else "",
        }

    return render_template(
        "activity_list.html",
        this_week_start=week_start_for(date.today()),
        last_week_start=week_start_for(date.today()) - timedelta(days=7),
        rows=rows,
        total=total,
        page=page,
        total_pages=total_pages,
        range_start=start + 1 if total else 0,
        range_end=min(start + ACTIVITIES_PER_PAGE, total),
        sort_key=sort_key,
        sort_dir=sort_dir,
        active_type=active_type,
        active_range=range_key,
        type_filters=type_filters,
        sort_links=sort_links,
        prev_href=url_for("main.activity_list") + _qs({"page": page - 1}),
        next_href=url_for("main.activity_list") + _qs({"page": page + 1}),
    )


def _compute_splits(stream_data, split_meters=1000.0):
    times, distances = analytics.coalesce_stream_metric(stream_data["time"], stream_data["distance"])
    if len(times) < 2:
        return []

    splits = analytics.km_splits(times, distances, split_meters=split_meters)

    elev_times, elevations = analytics.coalesce_stream_metric(
        stream_data["time"], stream_data.get("elevation", [])
    )
    hr_times, hr_values = analytics.coalesce_stream_metric(stream_data["time"], stream_data.get("hr", []))
    cumulative_time = times[0]
    prev_elevation = analytics.value_at_time(elev_times, elevations, cumulative_time) if elev_times else None
    for split in splits:
        cumulative_time += split["duration_seconds"]
        curr_elevation = analytics.value_at_time(elev_times, elevations, cumulative_time) if elev_times else None
        if prev_elevation is not None and curr_elevation is not None:
            split["elevation_change_meters"] = curr_elevation - prev_elevation
        else:
            split["elevation_change_meters"] = None
        split["hr"] = analytics.value_at_time(hr_times, hr_values, cumulative_time) if hr_times else None
        prev_elevation = curr_elevation
    return splits


def _convert_splits_for_display(splits, units):
    for split in splits:
        if split["elevation_change_meters"] is not None:
            value, _unit = analytics.convert_elevation(split["elevation_change_meters"], units)
            split["elevation_change_display"] = value
        else:
            split["elevation_change_display"] = None
    return splits


def _time_in_zones_display(stream_data, max_hr, resting_hr):
    hr_times, hr_values = analytics.coalesce_stream_metric(stream_data["time"], stream_data.get("hr", []))
    if len(hr_times) < 2:
        return []
    bands = analytics.hr_zone_bands(max_hr, resting_hr)
    seconds_by_zone = analytics.time_in_zone(hr_times, hr_values, bands)
    total = sum(seconds_by_zone.values())
    if total <= 0:
        return []
    return [
        {
            **band,
            "time": analytics.format_duration(seconds_by_zone[band["zone_number"]]),
            "pct": round(seconds_by_zone[band["zone_number"]] / total * 100, 2),
        }
        for band in bands
    ]


def _hr_quality(activity, stream):
    """(show second-by-second HR detail?, note for the page or None).

    RULE-METRIC-07 flags dropouts and jumps; decision D10 hides zones, the HR
    chart and per-split HR when too little of the workout has readings.
    """
    if stream is None:
        return True, None
    times, hr = stream.stream_data["time"], stream.stream_data.get("hr", [])
    has_hr = activity.avg_hr is not None or any(v is not None for v in hr)
    if not has_hr:
        return True, None

    coverage = analytics.hr_coverage(times, hr, activity.duration_seconds, training_rules.HR_GAP_FLAG_SECONDS)
    if coverage < training_rules.HR_DETAIL_MIN_COVERAGE:
        note = "This workout has no second-by-second heart rate, so time in zones and the heart-rate chart are hidden."
        if activity.source == "apple_health":
            note += " Apple's export leaves it out for some workouts."
        return False, note

    parts = []
    if coverage < training_rules.HR_GAPS_NOTE_BELOW:
        parts.append(f"Heart rate has gaps: {coverage * 100:.0f}% of the workout covered.")
    jumps = analytics.hr_jump_count(times, hr, training_rules.HR_JUMP_FLAG_BPM_PER_S)
    if jumps:
        parts.append(f"{jumps} implausible jump{'s' if jumps != 1 else ''} in heart rate.")
    if parts:
        parts.append("Time in zones may be off.")
    return True, " ".join(parts) or None


def _activity_own_best_efforts(db, activity, stream_data):
    times, distances = analytics.coalesce_stream_metric(stream_data["time"], stream_data["distance"])
    if len(times) < 2:
        return []

    efforts = []
    for label, target_meters in parser.STANDARD_DISTANCES:
        seconds = analytics.best_effort(
            times, distances, target_meters,
            max_sample_gap=training_rules.EFFORT_MAX_SAMPLE_GAP_SECONDS,
            max_gap_speed_ratio=training_rules.EFFORT_GAP_SPEED_RATIO,
        )
        if seconds is None:
            continue
        global_best = db.query(BestEffort).filter_by(distance_label=label).first()
        is_pr = bool(global_best and global_best.activity_id == activity.id)
        efforts.append({"label": f"Fastest {label}", "value": analytics.format_duration(seconds), "is_pr": is_pr})
    return efforts


def _trim2(value):
    return f"{value:.2f}".rstrip("0").rstrip(".")


# RULE-LOAD-01. Shared by the activity page and a matched coach session, so
# both show the same rating for the same workout.
def _effort_view(activity):
    rating = activity.session_rpe
    effort_class = analytics.effort_class(rating)
    return {
        "activity_id": activity.id,
        "rating": rating,
        "class_label": effort_class.capitalize() if effort_class else None,
        "load": analytics.session_load(rating, activity.duration_seconds),
        "minutes": _trim2(activity.duration_seconds / 60),
        "delay_minutes": training_rules.SRPE_DELAY_MIN,
        "scale": [
            {"value": v, "label": training_rules.SRPE_ANCHORS.get(v, ""), "pressed": v == rating} for v in range(11)
        ],
    }


def _parse_rating(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        abort(400)
    if not 0 <= value <= 10:
        abort(400)
    return value


@bp.route("/activities/<int:activity_id>/effort", methods=["POST"])
def rate_effort(activity_id):
    db = get_db()
    activity = db.get(Activity, activity_id)
    if activity is None:
        abort(404)
    activity.session_rpe = _parse_rating(request.form.get("rpe"))
    db.commit()
    target = request.form.get("next", "")
    # Only paths inside the app: "//host" and "https://..." would leave it.
    if not (target.startswith("/") and not target.startswith("//")):
        target = url_for("main.activity_detail", activity_id=activity_id)
    return redirect(target, code=303)


def _came_from(args):
    """DS-31: where "back" on an activity goes, as {url, label, params}. The page that
    links here names itself; anything else means the Activities list."""
    source = args.get("from")
    if source == "today":
        label = "Today" if current_app.config.get("LAYOUT") == "phone" else "Dashboard"
        return {"url": url_for("main.dashboard"), "label": label, "params": {"from": "today"}}
    if source == "coach":
        try:
            week = date.fromisoformat(args.get("week", "")).isoformat()
        except ValueError:
            week = None
        if week:
            return {"url": url_for("coach.board_page", week=week), "label": "Coach", "params": {"from": "coach", "week": week}}
    return {"url": url_for("main.activity_list"), "label": "Activities", "params": {}}


@bp.route("/activities/<int:activity_id>")
def activity_detail(activity_id):
    db = get_db()
    activity = db.get(Activity, activity_id)
    if activity is None:
        return "Activity not found", 404

    settings = db.query(UserSettings).first()
    units = _get_units(settings)
    category = analytics.categorize_activity_type(activity.activity_type)
    # Splits/best-efforts/pace are a running concept — Apple Health streams for
    # non-running workouts (e.g. Volleyball) can carry stray incidental distance
    # samples that would otherwise produce nonsensical pace values here.
    is_pace_based = category["category"] == "Run"

    stream = db.query(ActivityStream).filter_by(activity_id=activity_id).first()
    splits = []
    efforts = []
    hr_zones = []
    hr_detail, hr_note = _hr_quality(activity, stream)
    if stream is not None and hr_detail:
        resting_hr, max_hr = _resolve_hr_profile(settings, date.today())
        hr_zones = _time_in_zones_display(stream.stream_data, max_hr, resting_hr)
    if stream is not None and is_pace_based:
        split_meters = analytics.split_distance_meters(units)
        splits = _convert_splits_for_display(
            analytics.annotate_splits_for_display(_compute_splits(stream.stream_data, split_meters)), units
        )
        if not hr_detail:
            for split in splits:
                split["hr"] = None
        efforts = _activity_own_best_efforts(db, activity, stream.stream_data)

    dist_value, dist_unit = (
        analytics.convert_distance(activity.distance_meters, units) if activity.distance_meters else (None, None)
    )
    pace_seconds = _avg_pace_seconds(activity) if is_pace_based else None
    pace_value, pace_unit = analytics.convert_pace(pace_seconds, units) if pace_seconds is not None else (None, None)
    elev_value, elev_unit = (
        analytics.convert_elevation(activity.elevation_gain_meters, units)
        if activity.elevation_gain_meters is not None
        else (None, None)
    )

    # DS-27: a gym session has no pace or splits, but its heart rate reads over time.
    hr_over_time = not is_pace_based and stream is not None and hr_detail and any(
        v is not None for v in stream.stream_data.get("hr", [])
    )

    newer, older = _activity_neighbours(db, activity)
    return render_template(
        "activity_detail.html",
        hr_over_time=hr_over_time,
        # Two points make a line; the map is drawn from the stream by the page.
        has_route=stream is not None and sum(v is not None for v in stream.stream_data.get("lat") or []) >= 2,
        activity=activity,
        newer=newer,
        older=older,
        came_from=_came_from(request.args),
        display_title=_detail_page_title(activity),
        category=category,
        splits=splits,
        efforts=efforts,
        hr_zones=hr_zones,
        hr_detail=hr_detail,
        hr_note=hr_note,
        effort=_effort_view(activity),
        is_pace_based=is_pace_based,
        units=units,
        dist_value=dist_value,
        dist_unit=dist_unit or "km",
        pace_value=pace_value,
        pace_unit=pace_unit or "km",
        elev_value=elev_value,
        elev_unit=elev_unit or "m",
        split_unit_label="mile" if units == "imperial" else "kilometer",
        split_col_label="MI" if units == "imperial" else "KM",
    )


@bp.route("/activities/<int:activity_id>/stream.json")
def activity_stream(activity_id):
    db = get_db()
    activity = db.get(Activity, activity_id)
    if activity is None:
        return jsonify({"error": "not found"}), 404

    stream = db.query(ActivityStream).filter_by(activity_id=activity_id).first()
    if stream is None:
        return jsonify({"hr": [], "pace": [], "elevation": [], "distance": [], "time": []})
    return jsonify(analytics.round_stream(stream.stream_data))


@bp.route("/import", methods=["GET"])
def import_page():
    return render_template("import.html", accept=",".join(sorted(ALLOWED_IMPORT_EXTENSIONS)))


@bp.route("/import", methods=["POST"])
def import_file():
    if "file" not in request.files:
        return jsonify({"error": "no file provided"}), 400

    upload = request.files["file"]
    filename = upload.filename or ""
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_IMPORT_EXTENSIONS:
        return jsonify({"error": f"unsupported file type: {suffix}"}), 400

    upload.seek(0, 2)
    size = upload.tell()
    upload.seek(0)
    max_upload_bytes = current_app.config.get("MAX_UPLOAD_BYTES", MAX_UPLOAD_BYTES)
    if size > max_upload_bytes:
        return jsonify({"error": "file too large"}), 413

    db = get_db()
    tmp_path = Path(tempfile.gettempdir()) / filename
    upload.save(tmp_path)
    started = time.monotonic()
    try:
        if suffix == ".zip":
            result = parser.import_apple_health_zip(tmp_path, db)
        elif suffix == ".gpx":
            result = parser.import_gpx(tmp_path, db, tz=current_app.config.get("LOCAL_TIMEZONE"))
        else:
            result = parser.import_csv(tmp_path, db)
    finally:
        tmp_path.unlink(missing_ok=True)
    elapsed = time.monotonic() - started

    earliest, latest = db.query(func.min(Activity.start_time), func.max(Activity.start_time)).one()
    date_range = f"{earliest.strftime('%b %Y')} → {latest.strftime('%b %Y')}" if earliest and latest else None

    result.update(
        {
            "filename": filename,
            "size_bytes": size,
            "elapsed_seconds": round(elapsed, 1),
            "date_range": date_range,
        }
    )
    return jsonify(result), 200


@bp.route("/settings", methods=["GET", "POST"])
def settings_page():
    db = get_db()
    settings = db.query(UserSettings).first()

    profile = db.query(TrainingProfile).first()

    if request.method == "POST":
        try:
            profile_values = training_profile.parse_profile(request.form)
        except ValueError as err:
            return str(err), 400
        if any(field in request.form for field in training_profile.FIELDS):
            if profile is None:
                profile = TrainingProfile()
                db.add(profile)
            for field, value in profile_values.items():
                setattr(profile, field, value)
        if settings is None:
            settings = UserSettings()
            db.add(settings)
        resting_hr = request.form.get("resting_hr")
        max_hr = request.form.get("max_hr")
        birth_year = request.form.get("birth_year")
        weight_input = request.form.get("weight_kg")
        units = request.form.get("units") or "metric"
        settings.resting_hr = int(resting_hr) if resting_hr else None
        settings.max_hr = int(max_hr) if max_hr else None
        settings.birth_year = int(birth_year) if birth_year else None
        settings.weight_kg = analytics.weight_to_kg(float(weight_input), units) if weight_input else None
        settings.units = units
        sex = request.form.get("sex")
        settings.sex = sex if sex in training_rules.TRIMP_WEIGHTING else None
        db.commit()
        if request.headers.get("X-Requested-With") == "fetch":
            return "", 204
        return redirect(url_for("main.settings_page"))

    resolved_resting_hr, resolved_max_hr = _resolve_hr_profile(settings, date.today())
    db_url = current_app.config.get("DATABASE_URL", "")
    db_path = db_url[len("sqlite:///") :] if db_url.startswith("sqlite:///") else db_url
    db_size_mb = None
    path = Path(db_path)
    if path.exists():
        db_size_mb = path.stat().st_size / (1024 * 1024)

    units = _get_units(settings)
    weight_value, weight_unit = (
        analytics.convert_weight(settings.weight_kg, units) if settings and settings.weight_kg else (None, "kg" if units == "metric" else "lb")
    )

    return render_template(
        "settings.html",
        settings=settings,
        profile=profile,
        ai=assistant.settings_view(db, date.today(), request.args.get("ai")),
        resolved_max_hr=resolved_max_hr,
        zones=analytics.hr_zone_bands(resolved_max_hr, resolved_resting_hr),
        resolved_resting_hr=resolved_resting_hr,
        resting_hr_source=(
            f"Apple Health, {training_rules.RESTING_HR_WINDOW_DAYS} days to {settings.observed_resting_hr_on:%b %d}"
            if settings and not settings.resting_hr and settings.observed_resting_hr
            else None
        ),
        db_path=db_path,
        db_size_mb=db_size_mb,
        units=units,
        weight_value=weight_value,
        weight_unit=weight_unit,
    )


def _record_entry(record):
    return {
        "value": analytics.format_duration(record["seconds"]),
        "date": record["date"].strftime("%b %d, %Y"),
        "delta": f"−{analytics.format_duration(record['improvement'])}" if record["improvement"] else None,
        "url": url_for("main.activity_detail", activity_id=record["activity_id"]),
    }


# Apple Health on the phone (M5 #53, DS-25) ----------------------------------


def _health_sync():
    sync = current_app.health_sync
    if sync is None:
        abort(404)
    return sync


def _health_view(sync):
    status = sync.status()
    last = status["last_sync_at"]
    return {
        "connected": not status["needs_authorization"],
        "running": status["running"],
        "last_sync_at": last.strftime("%Y-%m-%dT%H:%M:%SZ") if last else None,
        "last_added": status["last_added"],
        # DS-35: set only when Apple Health holds older workouts back.
        "history_since": f"{datetime.fromtimestamp(status['history_from']):%b %d, %Y}" if status["history_from"] else None,
        "workouts": status["workouts"],
        "last_error": status["last_error"],
        "last_error_detail": status["last_error_detail"],
        "interrupted": status["interrupted"],
        "label": health_sync_module.status_label(status, datetime.now(timezone.utc)),
    }


@bp.app_context_processor
def health_context():
    sync = current_app.health_sync
    if sync is None or current_app.config.get("LAYOUT") != "phone":
        return {}
    return {"health": _health_view(sync)}


@bp.route("/health/status")
def health_status():
    # Answers everywhere, so a page can ask; only the phone app has Apple Health.
    if current_app.health_sync is None:
        return jsonify({"available": False})
    return jsonify({"available": True, **_health_view(current_app.health_sync)})


@bp.route("/health/sync", methods=["POST"])
def health_sync_now():
    sync = _health_sync()
    # Opening the app sends auto=1 and is spaced out; a pull or Sync now always reads.
    started = sync.start(force=request.form.get("auto") != "1")
    return jsonify({"started": started, **_health_view(sync)})


@bp.route("/health/connect", methods=["POST"])
def health_connect():
    _health_sync().connect()
    back = request.form.get("next", "")
    return redirect(back if back.startswith("/") and not back.startswith("//") else url_for("main.dashboard"))


# DS-24: the phone's fourth tab. The desktop sidebar already lists these screens.
@bp.route("/more")
def more_page():
    if current_app.config.get("LAYOUT") != "phone":
        return redirect(url_for("main.dashboard"))
    return render_template("more.html", build_version=current_app.config.get("BUILD_VERSION"))


def _library_entry(slug):
    entry = next(e for e in CATALOG if e["slug"] == slug)
    detail = library.DETAILS[slug]
    equipment = entry["equipment"].replace("_", " ") if entry["equipment"] != "none" else "no equipment"
    return {**detail, "slug": slug, "name": entry["name"], "equipment": equipment, "level_label": library.LEVELS[detail["level"]]}


def _library_origin():
    """The Coach week an exercise was opened from, kept while moving between its swaps."""
    came_from = _came_from(request.args)
    return came_from if came_from["params"].get("from") == "coach" else None


# DS-32: the library is a place to look things up, never part of the plan.
@bp.route("/library")
def library_page():
    groups = [{**g, "exercises": [_library_entry(s) for s in g["slugs"]]} for g in library.MOBILITY["groups"]]
    muscles = [{**m, "main": [_library_entry(slot[0])["name"] for slot in m["slots"]] if m["ranked"] else []} for m in library.MUSCLES]
    return render_template("library.html", muscles=muscles, mobility=library.MOBILITY, mobility_groups=groups)


@bp.route("/library/muscles/<key>")
def library_muscle(key):
    muscle = library.muscle(key)
    if muscle is None:
        abort(404)
    main = [slot[0] for slot in muscle["slots"]] if muscle["ranked"] else []
    exercises = [
        {**_library_entry(slug), "role": "Main" if slug in main else "Extra" if slug in muscle["add_ons"] else ""}
        for slug in library.exercise_slugs(muscle)
    ]
    return render_template("library_muscle.html", muscle=muscle, exercises=exercises, levels=library.LEVELS, level_help=library.LEVEL_HELP)


@bp.route("/library/exercises/<slug>")
def library_exercise(slug):
    if slug not in library.DETAILS:
        abort(404)
    return render_template(
        "library_exercise.html",
        exercise=_library_entry(slug),
        level_help=library.LEVEL_HELP[library.DETAILS[slug]["level"]],
        swaps=[_library_entry(s) for s in library.swaps_for(slug)],
        muscles=library.muscles_of(slug),
        is_mobility=library.is_mobility(slug),
        origin=_library_origin(),
    )


@bp.route("/records")
def records_page():
    db = get_db()
    efforts = {label: [] for label, _meters in parser.STANDARD_DISTANCES}
    rows = db.query(Activity, ActivityStream).join(ActivityStream, ActivityStream.activity_id == Activity.id).all()
    for activity, stream in rows:
        if not parser.is_best_effort_eligible(activity):
            continue
        times, distances = analytics.coalesce_stream_metric(stream.stream_data["time"], stream.stream_data["distance"])
        if len(times) < 2:
            continue
        for label, meters in parser.STANDARD_DISTANCES:
            seconds = analytics.best_effort(
                times, distances, meters,
                max_sample_gap=training_rules.EFFORT_MAX_SAMPLE_GAP_SECONDS,
                max_gap_speed_ratio=training_rules.EFFORT_GAP_SPEED_RATIO,
            )
            if seconds is not None:
                efforts[label].append((activity.local_start_time, seconds, activity.id))

    records = []
    for label, _meters in parser.STANDARD_DISTANCES:
        progression = analytics.pr_progression(efforts[label])
        if not progression:
            continue
        chronological = list(reversed(progression))
        records.append(
            {
                "label": label,
                "current": _record_entry(progression[0]),
                "progression": [_record_entry(r) for r in progression],
                "chart": {
                    "dates": [r["date"].strftime("%b %d, %Y") for r in chronological],
                    "seconds": [round(r["seconds"]) for r in chronological],
                },
            }
        )
    return render_template("records.html", records=records)


@bp.route("/settings/wipe", methods=["POST"])
def settings_wipe():
    db = get_db()
    db.query(ActivityStream).delete()
    db.query(BestEffort).delete()
    db.query(Activity).delete()
    # SQLite reuses the ids of an emptied table, so a kept link would point at the wrong workout later.
    db.query(CoachSession).update({CoachSession.matched_activity_id: None})
    db.commit()
    return redirect(url_for("main.settings_page"))


def _pct_delta(current, previous):
    if not previous:
        return None
    return (current - previous) / previous * 100


WEEKLY_VOLUME_WEEKS = 12
CALENDAR_DAYS = 35
RACE_PREDICTION_TARGETS = [("5K", 5000.0), ("10K", 10000.0), ("Half Marathon", 21097.0), ("Marathon", 42195.0)]


@bp.route("/dashboard")
def dashboard():
    db = get_db()
    today = date.today()

    activities = db.query(Activity).order_by(Activity.start_time.asc()).all()
    has_data = len(activities) > 0

    this_week_start = today - timedelta(days=6)
    last_week_start = today - timedelta(days=13)
    last_week_end = today - timedelta(days=7)

    this_week = [a for a in activities if this_week_start <= a.local_start_time.date() <= today]
    last_week = [a for a in activities if last_week_start <= a.local_start_time.date() <= last_week_end]

    this_week_distance = sum(a.distance_meters for a in this_week)
    last_week_distance = sum(a.distance_meters for a in last_week)
    this_week_duration = sum(a.duration_seconds for a in this_week)
    last_week_duration = sum(a.duration_seconds for a in last_week)

    settings = db.query(UserSettings).first()
    units = _get_units(settings)
    resting_hr, max_hr = _resolve_hr_profile(settings, today)
    # RULE-METRIC-03: sex-specific constants; unset keeps the male pair.
    sex = settings.sex if settings and settings.sex else "male"

    daily_totals = {}
    for a in activities:
        if a.avg_hr is None:
            continue
        day = a.local_start_time.date()
        load = analytics.trimp(a.duration_seconds / 60, a.avg_hr, resting_hr, max_hr, gender=sex)
        daily_totals[day] = daily_totals.get(day, 0.0) + load

    training_load = 0.0
    training_load_delta = None
    if daily_totals:
        start_date = min(daily_totals.keys())
        loads = analytics.build_daily_trimp_loads(daily_totals, start_date, today)
        fitness_series = analytics.ctl_atl(loads)
        training_load = fitness_series[-1]["atl"]
        trend_index = len(fitness_series) - 1 - 7
        if trend_index >= 0:
            training_load_delta = _pct_delta(training_load, fitness_series[trend_index]["atl"])

    calendar_start = today - timedelta(days=CALENDAR_DAYS - 1)
    calendar = analytics.calendar_levels(daily_totals, calendar_start, today)
    streak = analytics.current_streak(calendar)

    dist_unit = analytics.convert_distance(0.0, units)[1]
    weekly_volume = []
    for weeks_back in range(WEEKLY_VOLUME_WEEKS - 1, -1, -1):
        week_end = today - timedelta(days=7 * weeks_back)
        week_start = week_end - timedelta(days=6)
        total_meters = sum(a.distance_meters for a in activities if week_start <= a.local_start_time.date() <= week_end)
        total_value, _unit = analytics.convert_distance(total_meters, units)
        weekly_volume.append(round(total_value, 1))

    weekly_loads = defaultdict(float)
    for day, load in daily_totals.items():
        weekly_loads[day.isocalendar()[:2]] += load
    if weekly_loads:
        best_week_key, best_week_load = max(weekly_loads.items(), key=lambda kv: kv[1])
        best_week_label = "This week" if best_week_key == today.isocalendar()[:2] else f"Week {best_week_key[1]}, {best_week_key[0]}"
    else:
        best_week_load = 0.0
        best_week_label = "—"

    recent = [_activity_row(a, units) for a in list(reversed(activities))[:5]]

    best_efforts = db.query(BestEffort).order_by(BestEffort.distance_meters.asc()).all()
    five_k = next((be for be in best_efforts if be.distance_label == "5K"), None)
    one_k = next((be for be in best_efforts if be.distance_label == "1K"), None)
    runs = [a for a in activities if analytics.categorize_activity_type(a.activity_type)["category"] == "Run"]
    longest_run = max(runs, key=lambda a: a.distance_meters, default=None)

    recent_prs = []
    if five_k:
        recent_prs.append(
            {
                "label": "Fastest 5K",
                "value": analytics.format_duration(five_k.duration_seconds),
                "date": five_k.activity.local_start_time.strftime("%b %d, %Y"),
            }
        )
    if one_k:
        recent_prs.append(
            {
                "label": "Best 1K",
                "value": analytics.format_duration(one_k.duration_seconds),
                "date": one_k.activity.local_start_time.strftime("%b %d, %Y"),
            }
        )
    if longest_run:
        longest_value, longest_unit = analytics.convert_distance(longest_run.distance_meters, units)
        recent_prs.append(
            {
                "label": "Longest run",
                "value": f"{longest_value:.1f} {longest_unit}",
                "date": longest_run.local_start_time.strftime("%b %d, %Y"),
            }
        )
    recent_prs.append({"label": "Highest weekly load", "value": f"{best_week_load:.0f}", "date": best_week_label})

    # Longest PR distance is the most reliable Riegel basis: extrapolating up
    # from short efforts overstates endurance far more than scaling between
    # race-length efforts does.
    prediction_basis = max(best_efforts, key=lambda be: be.distance_meters, default=None)
    race_predictions = []
    vo2max = None
    if prediction_basis is not None:
        for label, target_meters in RACE_PREDICTION_TARGETS:
            seconds = analytics.riegel_predict(
                prediction_basis.duration_seconds, prediction_basis.distance_meters, target_meters
            )
            caution = (
                training_rules.RIEGEL_LONG_CAUTION
                if target_meters > training_rules.RIEGEL_RELIABLE_UP_TO_METERS
                else None
            )
            race_predictions.append({"label": label, "value": analytics.format_duration(seconds), "caution": caution})
        # RULE-METRIC-05: a race-equivalent score (VDOT), not a measured VO2max.
        vo2max = analytics.estimate_vo2max(prediction_basis.distance_meters, prediction_basis.duration_seconds)

    last_import = max((a.created_at for a in activities if a.created_at), default=None)
    weekly_distance_value, _unit = analytics.convert_distance(this_week_distance, units)

    # Imported here: app.coach.routes imports this module at load time.
    from app.coach.routes import goal_strip, today_plan

    return render_template(
        "dashboard.html",
        today=today,
        today_sessions=today_plan(db, today, units),
        goal=goal_strip(db, today),
        has_data=has_data,
        last_import=last_import,
        weekly_distance_value=weekly_distance_value,
        dist_unit=dist_unit,
        weekly_distance_delta=_pct_delta(this_week_distance, last_week_distance),
        weekly_duration_hours=this_week_duration / 3600,
        weekly_duration_delta=_pct_delta(this_week_duration, last_week_duration),
        weekly_count=len(this_week),
        weekly_count_delta=len(this_week) - len(last_week),
        training_load=training_load,
        training_load_delta=training_load_delta,
        calendar=calendar,
        streak=streak,
        calendar_start=calendar_start,
        calendar_end=today,
        weekly_volume=weekly_volume,
        weekly_volume_unit_label="miles" if units == "imperial" else "kilometers",
        recent=recent,
        recent_prs=recent_prs,
        race_predictions=race_predictions,
        prediction_basis_label=prediction_basis.distance_label if prediction_basis else None,
        vo2max=vo2max,
    )
