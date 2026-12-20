"""Jobs UI: History list, job-detail page, title search, and /json AJAX.

History lives at /jobs. Home cards poll /json?mode=joblist.
/history, /database, and /listlogs redirect here so old bookmarks still work.
"""

import datetime
import json
import os
import re
from flask_login import LoginManager, login_required, current_user  # noqa: F401
from flask import render_template, request, Blueprint, flash, redirect, url_for, session
from werkzeug.routing import ValidationError

import arm.ui.utils as ui_utils
from arm.ripper import music_brainz
from arm.title_format import clean_for_filename
from arm.ui import app, db, constants, json_api, security
from arm.models.job import Job, JobState
import arm.config.config as cfg
from arm.config.config_utils import display_date_format
from arm.ui.forms import TitleSearchForm, ChangeParamsForm, TrackFormDynamic
from arm.ui.settings import rip_profile as rip_profile_utils

route_jobs = Blueprint('route_jobs', __name__,
                       template_folder='templates',
                       static_folder='../static')


def _is_music_job(job):
    """True for audio CD jobs.

    Type can live in video_type and/or disctype; older rows often have only one.
    """
    return (job.video_type or "").lower() == "music" or (job.disctype or "").lower() == "music"


def _search_title(job):
    """Prefill Title Search, but not with ARM's unidentified placeholders."""
    title = str(getattr(job, "title", None) or "").strip()
    if title.lower() in ("", "not identified", "none", "null", "title unknown", "unknown title"):
        return ""
    return title


def _search_year(job):
    """Prefill year, but not SQLAlchemy's stringified None."""
    year = str(getattr(job, "year", None) or "").strip()
    if year.lower() in ("", "none", "null"):
        return ""
    return year


_DISC_LABELS = {
    "dvd": "DVD",
    "bluray": "Blu-ray",
    "bluray4k": "4K Blu-ray",
    "music": "Audio CD",
    "data": "Data Disc",
}
_VIDEO_TYPE_LABELS = {"movie": "Movie", "series": "Series"}


def _has_value(value):
    return value is not None and str(value).strip().lower() not in ("", "none", "null", "n/a")


def title_with_year(title, year=None):
    """"Inception (2010)", "Inception" without a year, "Unknown Title" without a title."""
    name = str(title).strip() if _has_value(title) else "Unknown Title"
    if _has_value(year) and str(year).strip() != "0000":
        return f"{name} ({str(year).strip()})"
    return name


def job_title(job):
    """Display title of a job: the custom title if set, then the year."""
    title = getattr(job, "title_manual", None)
    if not _has_value(title):
        title = getattr(job, "title", None)
    return title_with_year(title, getattr(job, "year", None))


def history_when(moment, now=None):
    """Short start time: "Today, 1:32 AM", "Yesterday, 8:20 PM", "Dec 18, 3:48 PM" or "Dec 18, 2025"."""
    if moment is None:
        return ""
    now = now or datetime.datetime.now()
    day = moment.date()
    clock = json_api.clock_time(moment)
    if day == now.date():
        return f"Today, {clock}"
    if day == (now - datetime.timedelta(days=1)).date():
        return f"Yesterday, {clock}"
    month_day = f"{moment.strftime('%b')} {moment.day}"
    if moment.year == now.year:
        return f"{month_day}, {clock}"
    return f"{month_day}, {moment.year}"


def job_type_label(job):
    """"Movie · Blu-ray", "Series · DVD", "Audio CD" or "Data Disc"."""
    if _is_music_job(job):
        return "Audio CD"
    video = _VIDEO_TYPE_LABELS.get(str(getattr(job, "video_type", "") or "").lower(), "")
    disc = _DISC_LABELS.get(str(getattr(job, "disctype", "") or "").lower(), "")
    return " · ".join(part for part in (video, disc) if part)


def format_size(num_bytes):
    """GB with one decimal from 1 GB, else whole MB or KB; "—" when unknown."""
    try:
        value = float(num_bytes or 0)
    except (TypeError, ValueError):
        return "—"
    if value <= 0:
        return "—"
    if value >= 1024 ** 3:
        return f"{value / 1024 ** 3:,.1f} GB"
    if value >= 1024 ** 2:
        return f"{round(value / 1024 ** 2):,} MB"
    return f"{max(1, round(value / 1024)):,} KB"


def _technical_value(value, date_format):
    """Technical Details cell: dates formatted, empty as "—", booleans as Yes/No."""
    if value is None or str(value).strip() in ("", "None", "null"):
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if hasattr(value, "strftime"):
        try:
            return value.strftime(date_format)
        except (TypeError, ValueError):
            return str(value)
    return str(value)


def technical_rows(job, date_format):
    """(name, value) rows for the Technical Details box on the job page."""
    rows = []
    for key in sorted(job.__dict__):
        if key.startswith("_") or key in ("config", "tracks"):
            continue
        rows.append((key, _technical_value(getattr(job, key, None), date_format)))
    if job.config is not None:
        for key in ("MAINFEATURE",):
            rows.append((key, _technical_value(getattr(job.config, key, None), date_format)))
    return rows


def format_track_length(length, is_music=False):
    """Format stored track length for the job-detail table.

    MusicBrainz stores milliseconds; MakeMKV stores seconds.
    Returns M:SS, or H:MM:SS when the track is an hour or longer.
    """
    try:
        value = int(length or 0)
    except (TypeError, ValueError):
        return "—"
    seconds = round(value / 1000) if is_music else value
    if seconds < 0:
        seconds = 0
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _fact(label, value, href=None):
    """One labeled row for the job-detail info grid, or None if the value is empty."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.upper() == "N/A":
        return None
    return {"label": label, "value": text, "href": href}


def _omdb_facts(search_results):
    """Movie/TV ratings and credits from OMDb or TMDb.

    Those APIs have no physical-media barcode; music jobs use MusicBrainz instead.
    """
    facts = []
    if not search_results or search_results.get("Error") or search_results.get("Response") == "False":
        return facts
    for rating in search_results.get("Ratings") or []:
        fact = _fact(rating.get("Source"), rating.get("Value"))
        if fact:
            facts.append(fact)
    extras = (
        ("Rated", "Rated"),
        ("Runtime", "Runtime"),
        ("Genre", "Genre"),
        ("Director", "Director"),
        ("Actors", "Cast"),
        ("Awards", "Awards"),
    )
    for key, label in extras:
        fact = _fact(label, search_results.get(key))
        if fact:
            facts.append(fact)
    imdb_id = search_results.get("imdbID")
    if imdb_id and str(imdb_id).upper() != "N/A":
        facts.append(_fact("IMDb", imdb_id, f"https://www.imdb.com/title/{imdb_id}/"))
    return [item for item in facts if item]


def _album_facts(job, album):
    """Album facts for job detail, including MusicBrainz barcode and catalog number."""
    facts = []
    if album:
        facts.extend([
            _fact("Artist", album.get("artist")),
            _fact("Album", album.get("album")),
            _fact("Year", album.get("year") or job.year),
            _fact("Label", album.get("label")),
            _fact("Barcode", album.get("barcode")),
            _fact("Catalog #", album.get("catalog")),
            _fact("Country", album.get("country")),
            _fact("Type", album.get("primary_type") or album.get("status")),
            _fact("MusicBrainz", album.get("mbid"), album.get("url")),
        ])
    else:
        facts.extend([
            _fact("Year", job.year),
            _fact("MusicBrainz", job.crc_id,
                  f"https://musicbrainz.org/release/{job.crc_id}"
                  if job.crc_id and len(str(job.crc_id)) == 36 else None),
        ])
    facts.append(_fact("Tracks", job.no_of_titles))
    facts.append(_fact("Disc Label", job.label))
    return [item for item in facts if item]


def _kb_text_to_size(kb_text):
    """get_info() gives sizes as "1,234.5" KB; show them like other sizes."""
    try:
        return format_size(float(str(kb_text).replace(",", "")) * 1024)
    except (TypeError, ValueError):
        return "—"


HISTORY_FILTERS = {"success": "Completed", "fail": "Failed"}


def _other_log_files(jobs):
    """System logs that are not attached to a rip in the current result set."""
    other_logs = []
    log_path = cfg.arm_config.get("LOGPATH")
    if (
        not isinstance(jobs, dict)
        and getattr(jobs, "page", 1) == 1
        and log_path
        and os.path.isdir(log_path)
    ):
        try:
            job_logs = {
                name for (name,) in db.session.query(Job.logfile).filter(Job.logfile.isnot(None)).all()
                if name
            }
            other_logs = [
                entry[:3] + [_kb_text_to_size(entry[3])] + entry[4:]
                for entry in ui_utils.get_info(log_path)
                if entry[0] not in job_logs
            ]
            other_logs.sort(key=lambda item: item[0].lower())
        except (OSError, Exception) as error:  # noqa: BLE001
            app.logger.error(f"Unable to list log files: {error}")
    return other_logs


@route_jobs.route('/jobs')
@login_required
def view_jobs():
    """History: finished and running jobs, newest first, with a status filter and a title search."""
    armui_cfg = ui_utils.arm_db_cfg()
    page = request.args.get('page', 1, type=int)
    status = request.args.get('status', '')
    status = status if status in HISTORY_FILTERS else ''
    query_text = " ".join(str(request.args.get('q') or '').split())[:100]
    jobs = {}
    if os.path.isfile(cfg.arm_config['DBFILE']):
        query = Job.query
        if status:
            query = query.filter(Job.status == status)
        if query_text:
            needle = f"%{json_api.escape_sql_like(query_text)}%"
            query = query.filter(db.or_(Job.title.ilike(needle, escape="\\"),
                                        Job.title_manual.ilike(needle, escape="\\"),
                                        Job.label.ilike(needle, escape="\\")))
        jobs = query.order_by(db.desc(Job.job_id)).paginate(
            page=page,
            max_per_page=int(armui_cfg.database_limit),
            error_out=False,
        )
    else:
        app.logger.error('ERROR: /jobs database file doesnt exist')
    session["page_title"] = "History"
    job_items = jobs.items if not isinstance(jobs, dict) else []
    return render_template(
        'jobs.html',
        jobs=job_items,
        pages=jobs,
        status=status,
        query_text=query_text,
        filters=HISTORY_FILTERS,
        other_logs=_other_log_files(jobs) if not (status or query_text) else [],
        job_title=job_title,
        job_type_label=job_type_label,
        history_when=history_when,
    )


@route_jobs.route('/jobdetail')
@login_required
def jobdetail():
    """Job detail: plot/ratings for video, MusicBrainz facts for CDs, plus tracks.

    Missing job_id flashes "Job not found" and returns to History.
    Music jobs hide the cinematic background; album art uses object-fit: contain
    so non-square Cover Art Archive images are not cropped.
    """
    manual_edit = False

    # Initialise form
    track_form = TrackFormDynamic()

    job_id = request.args.get('job_id')
    job = Job.query.get(job_id) if job_id else None
    if job is None:
        flash("Job not found", "danger")
        return redirect(url_for("route_jobs.view_jobs"))

    waiting = {
        JobState.MANUAL_WAIT_STARTED.value,
        JobState.VIDEO_WAITING.value,
        JobState.PLAYLIST_WAIT.value,
    }
    if job.status in waiting and not job.manual_start:
        manual_edit = True

    # Get Job and Track data
    tracks = job.tracks.all()
    track_form.track_ref.min_entries = len(tracks)
    app.logger.debug(f"Found [{len(tracks)}] tracks")
    track_form.track_ref.entries.clear()
    # Loop through each track entry and build the WTForms dynamically
    for track_row in tracks:
        track_form.track_ref.append_entry({'track_ref': track_row.track_id,
                                           'checkbox': track_row.process})
    # For Jobs that are not waiting and in manual mode, disable the process checkbox
    if not manual_edit:
        for entry in track_form.track_ref.entries:
            entry.checkbox.render_kw = {'disabled': 'disabled'}

    is_music = _is_music_job(job)
    plot = None
    extra_facts = []
    if is_music:
        from arm.ripper import music_brainz
        album = music_brainz.release_details_for_ui(job.crc_id, job.arm_version)
        extra_facts = _album_facts(job, album)
        job.background = None
        profile_line = "Audio CD · Album From MusicBrainz · All Tracks to the Music Folder"
    else:
        search_results = ui_utils.metadata_selector("get_details", job.title, job.year, job.imdb_id)
        if search_results and "Error" not in search_results:
            plot = search_results.get("Plot")
            job.background = search_results.get("background_url")
            extra_facts = _omdb_facts(search_results)
        cfg_job = job.config
        job_settings = dict(cfg.arm_config)
        value = getattr(cfg_job, "MAINFEATURE", None)
        if value is not None:
            job_settings["MAINFEATURE"] = value
        profile_line = rip_profile_utils.profile_summary(rip_profile_utils.profile_from_config(job_settings))

    date_format = display_date_format(cfg.arm_config)
    return render_template('jobdetail.html',
                           heading=title_with_year(job.title, job.year),
                           type_label=job_type_label(job),
                           drive_name=json_api.drive_display_name(job.devpath, job.job_id),
                           format_size=format_size,
                           technical_rows=technical_rows(job, date_format),
                           profile_line=profile_line,
                           jobs=job,
                           tracks=tracks,
                           is_music=is_music,
                           plot=plot,
                           extra_facts=extra_facts,
                           format_track_length=format_track_length,
                           manual_edit=manual_edit,
                           form=track_form,
                           date_format=date_format)


@route_jobs.route('/jobdetailload', methods=['POST'])
@login_required
def jobdetail_load():
    """
    Process updated track ID fields against a job and load to the ARM database if valid
    All data passed via POST
    """
    # Initialise form
    track_form = TrackFormDynamic()

    job_id = request.args.get('job_id')
    job = Job.query.get(job_id)

    # Data passed back from webpage, process and update track fields
    if request.method == 'POST' and track_form.validate_on_submit():
        app.logger.debug(f"Job id [{job.job_id}]")
        app.logger.debug(f"Returned [{len(track_form.track_ref.entries)}] tracks")
        for track_row in track_form.track_ref.entries:
            # app.logger.debug(f"Track deets [{track_row}]")
            track_id = track_row.data['track_ref']
            checkbox_value = track_row.data['checkbox']
            app.logger.debug(f"Setting [{track_id}] to [{checkbox_value}]")

            db_track = job.tracks.filter_by(track_id=track_id).first()
            if db_track:
                db_track.process = checkbox_value
                db.session.commit()

        # Set job to ready
        job.manual_start = True
        db.session.commit()
        app.logger.debug(f"Setting [{job.job_id}] to [{job.manual_start}], lets get ripping")
        flash("Titles Updated", "success")

    return redirect(url_for('route_jobs.jobdetail', job_id=job_id))


@route_jobs.route('/titlesearch')
@login_required
def title_search():
    """
    The initial search page
    """
    job_id = request.args.get('job_id')
    job = Job.query.get(job_id)
    submitted = bool(request.args.get("save") or request.args.get("title"))
    form = TitleSearchForm(request.args) if submitted else TitleSearchForm()
    if submitted and form.validate():
        flash(f'Results for {title_with_year(request.args.get("title"), request.args.get("year"))}', 'success')
        return redirect(url_for('route_jobs.list_titles', title=request.args.get("title"),
                                year=request.args.get("year"), job_id=job_id))
    return render_template('titlesearch.html', title='Update Title', form=form, job=job,
                           search_title=_search_title(job), search_year=_search_year(job),
                           is_music=_is_music_job(job))


def _load_job_or_none(job_id):
    if not ui_utils.job_id_validator(job_id):
        return None
    return Job.query.get(int(str(job_id).strip()))


@route_jobs.route('/customTitle', methods=['GET', 'POST'])
@login_required
def customtitle():
    """
    For setting custom title for series with multiple discs.
    GET shows the form; POST (CSRF protected) saves it.
    """
    job_id = request.values.get('job_id')
    job = _load_job_or_none(job_id)
    if job is None:
        flash("Job not found", "danger")
        return redirect(url_for("route_jobs.view_jobs"))
    form = TitleSearchForm(obj=job)
    if request.method == 'POST':
        raw_title = security.strip_control_chars(request.form.get("title"))
        raw_year = (request.form.get("year") or "").strip()
        if not raw_title:
            flash("Title can't be blank.", "danger")
        elif not security.year_is_valid(raw_year):
            flash("Year must be four digits, or left empty.", "danger")
        else:
            cleaned_title = clean_for_filename(raw_title)
            args = {
                'title': cleaned_title,
                'title_manual': cleaned_title,
                'year': raw_year,
            }
            ui_utils.database_updater(args, job)
            flash(f'Title Set to {title_with_year(job.title, job.year)}', "success")
            return redirect(url_for('home'))
    return render_template('customTitle.html', title='Change Title', form=form, job=job,
                           is_music=_is_music_job(job), search_title=_search_title(job),
                           search_year=_search_year(job))


@route_jobs.route('/gettitle')
@route_jobs.route('/select_title')
@login_required
def gettitle():
    """
    Used to display plot info from the search result page when the user clicks the title
    and to forward the user to save the selected details

    This was also used previously for the getdetails page but it no longer needed there
    """
    imdb_id = request.args.get('imdbID').strip() if request.args.get('imdbID') else None
    job_id = request.args.get('job_id').strip() if request.args.get('job_id') else None
    if imdb_id == "" or imdb_id is None:
        app.logger.debug("gettitle - no imdb supplied")
        flash("No Movie Selected", "danger")
        raise ValidationError("No imdb supplied")
    if job_id == "" or job_id is None:
        app.logger.debug("gettitle - no job supplied")
        flash(constants.NO_JOB, "danger")
        raise ValidationError(constants.NO_JOB)
    job = Job.query.get(job_id)
    if music_brainz.is_release_mbid(imdb_id):
        dvd_info = music_brainz.release_card_for_ui(
            imdb_id, getattr(job, "arm_version", None) or "unknown"
        )
        if not dvd_info:
            flash("MusicBrainz release not found", "danger")
            return redirect(url_for("route_jobs.title_search", job_id=job_id))
    else:
        dvd_info = ui_utils.metadata_selector("get_details", None, None, imdb_id)
    return render_template('showtitle.html', results=dvd_info, job_id=job_id)


_IMDB_ID_RE = re.compile(r"^[A-Za-z0-9-]{0,64}$")
_TYPE_RE = re.compile(r"^[A-Za-z]{0,20}$")


@route_jobs.route('/updatetitle', methods=['POST'])
@login_required
def updatetitle():
    """
    Save the details picked on the search result page (POST, CSRF protected).

    form fields
    title - new movie title
    year - new movie year (first four digits are kept, e.g. "2011-2019" -> 2011)
    imdbID - new movie IMDB reference (or MusicBrainz release id)
    type - new movie type
    poster - new movie poster URL (http/https only)
    job_id - job to update
    """
    job_id = request.form.get('job_id')
    job = _load_job_or_none(job_id)
    if job is None:
        flash("Job not found", "danger")
        return redirect(url_for("route_jobs.view_jobs"))
    old_title = job.title
    old_year = job.year
    app.logger.debug(f"Old Title and Year: {old_title}, {old_year}")

    raw_title = security.strip_control_chars(request.form.get('title'))
    if not raw_title:
        flash("Title can't be blank.", "danger")
        return redirect(url_for("route_jobs.title_search", job_id=job.job_id))
    year_match = re.match(r"\d{4}", security.strip_control_chars(request.form.get('year')))
    new_year = year_match.group(0) if year_match else ""
    new_type = security.strip_control_chars(request.form.get('type'))
    new_id = security.strip_control_chars(request.form.get('imdbID'))
    if not _TYPE_RE.match(new_type) or not _IMDB_ID_RE.match(new_id):
        flash("The selected title has invalid details.", "danger")
        return redirect(url_for("route_jobs.title_search", job_id=job.job_id))
    new_poster = security.clean_poster_url(request.form.get('poster'))

    app.logger.debug(f"New Title: {raw_title}")
    new_title = clean_for_filename(raw_title)
    app.logger.debug(f"Cleaned New Title: {new_title}")
    app.logger.debug(f"New Year: {new_year} Type: {new_type} IMDB: {new_id} Poster: {new_poster}")
    if (_is_music_job(job) or new_type.lower() == "music") and music_brainz.is_release_mbid(new_id):
        # Store the picked release with its own tracks, so abcde names the files
        # from this release and not from the first automatic match.
        try:
            applied_title = music_brainz.apply_release(job, new_id)
        except Exception as err:  # network or MusicBrainz errors: fall back below
            app.logger.warning(f"Could not apply MusicBrainz release {new_id}: {err}")
            db.session.rollback()
            applied_title = ""
        if applied_title:
            flash(f'Title Changed From {title_with_year(old_title, old_year)} to {applied_title}', "success")
            return redirect("/")
    job.title = job.title_manual = new_title
    job.year = job.year_manual = new_year
    if _is_music_job(job) or new_type.lower() == "music":
        job.video_type = job.video_type_manual = "Music"
        job.crc_id = new_id
        job.imdb_id = job.imdb_id_manual = None
        details = music_brainz.release_details_for_ui(
            new_id, getattr(job, "arm_version", None) or "unknown"
        ) or {}
        if details.get("artist") and details.get("album"):
            job.title_auto = (
                f"{clean_for_filename(details['artist'])} / "
                f"{clean_for_filename(details['album'])}"
            )
    else:
        job.video_type = job.video_type_manual = new_type
        job.imdb_id = job.imdb_id_manual = new_id
    job.poster_url = job.poster_url_manual = new_poster or None

    job.hasnicetitle = True
    db.session.commit()
    flash(f'Title Changed From {title_with_year(old_title, old_year)} to '
          f'{title_with_year(new_title, new_year)}', "success")
    return redirect("/")


@route_jobs.route('/changeparams')
@login_required
def changeparams():
    """
    For updating Config params or changing/correcting job.disctype manually
    """
    config_id = request.args.get('config_id')
    job = Job.query.get(config_id)
    config = job.config
    form = ChangeParamsForm(obj=config)
    return render_template('changeparams.html', title='Change Parameters', form=form, config=config)


@route_jobs.route('/list_titles')
@login_required
def list_titles():
    """
    The search results page

    This will display the returned search results from OMDB or TMDB from the users input search
    """
    title = request.args.get('title').strip() if request.args.get('title') else ''
    year = request.args.get('year').strip() if request.args.get('year') else ''
    job_id = request.args.get('job_id').strip() if request.args.get('job_id') else ''
    if job_id == "":
        app.logger.debug("list_titles - no job supplied")
        flash(constants.NO_JOB, "danger")
        raise ValidationError
    job = Job.query.get(job_id)
    form = TitleSearchForm(obj=job)
    if _is_music_job(job):
        search_results = music_brainz.search_releases_for_ui(
            title, year, getattr(job, "arm_version", None) or "unknown"
        )
        if not (search_results.get("Search") or []) and year:
            app.logger.debug("No MusicBrainz results with year. Trying without year")
            flash(f"No results for {title_with_year(title, year)}. Trying without the year.", 'danger')
            search_results = music_brainz.search_releases_for_ui(
                title, "", getattr(job, "arm_version", None) or "unknown"
            )
    else:
        search_results = ui_utils.metadata_selector("search", title, year)
        if search_results is None or 'Error' in search_results or (
                'Search' in search_results and len(search_results['Search']) < 1):
            app.logger.debug("No results found. Trying without year")
            if year:
                flash(f"No results for {title_with_year(title, year)}. Trying without the year.", 'danger')
            search_results = ui_utils.metadata_selector("search", title, "")

    if search_results is None or 'Error' in search_results or (
            'Search' in search_results and len(search_results['Search']) < 1):
        flash(f"No results for {title or 'that search'}.", 'danger')
    return render_template('list_titles.html', results=search_results or {"Search": []}, job_id=job_id,
                           form=form, title=title, year=year, is_music=_is_music_job(job))


# /json modes that change state: POST only (Flask-WTF checks the CSRF token).
POST_ONLY_JSON_MODES = frozenset({
    'delete', 'abandon', 'restart', 'select_playlist', 'change_job_params',
})


@route_jobs.route('/json', methods=['GET', 'POST'])
def feed_json():
    """AJAX endpoint used by Home, History, and job-detail buttons.

    mode= selects a handler in valid_modes (implemented in json_api or ui_utils).
    Unauthenticated callers get 401 except where Flask-Login is disabled.
    """
    # Check if users is authenticated
    authenticated = ui_utils.authenticated_state()
    mode = str(request.values.get('mode'))
    return_json = {'mode': mode, 'success': False}
    status = 200

    if authenticated:
        # Keys that handlers may request via valid_modes[mode]['args'].
        # Missing keys raise KeyError, so add new query params here first.
        valid_data = {
            'j_id': request.values.get('job'),
            'searchq': request.values.get('q'),
            'logpath': cfg.arm_config['LOGPATH'],
            'fail': 'fail',
            'success': 'success',
            'joblist': 'joblist',
            'mode': mode,
            'config_id': request.values.get('config_id'),
            'track': request.values.get('track'),
        }
        # Valid modes that should trigger functions
        valid_modes = {
            'delete': {'funct': json_api.delete_job, 'args': ('j_id', 'mode')},
            'abandon': {'funct': json_api.abandon_job, 'args': ('j_id',)},
            'full': {'funct': json_api.generate_log, 'args': ('logpath', 'j_id')},
            'search': {'funct': json_api.search, 'args': ('searchq',)},
            'getfailed': {
                'funct': json_api.get_x_jobs,
                'args': (JobState.FAILURE.value,),
            },
            'getsuccessful': {
                'funct': json_api.get_x_jobs,
                'args': (JobState.SUCCESS.value,),
            },
            'joblist': {'funct': json_api.get_x_jobs, 'args': ('joblist',)},
            'change_job_params': {'funct': json_api.change_job_params, 'args': ('config_id',)},
            'restart': {'funct': json_api.restart_ui, 'args': ()},
            'select_playlist': {'funct': json_api.select_playlist, 'args': ('j_id', 'track')},
        }
    else:
        valid_data = {}
        valid_modes = {}
    if not authenticated:
        return_json = {
            'success': False,
            'mode': mode,
            'error': 'Authentication required',
            'results': {},
        }
        status = 401
    elif mode in POST_ONLY_JSON_MODES and request.method != 'POST':
        return_json = {
            'success': False,
            'mode': mode,
            'error': 'POST required',
        }
        status = 405
    elif mode in valid_modes:
        args = [valid_data[x] for x in valid_modes[mode]['args']]
        return_json = valid_modes[mode]['funct'](*args)

    # return JSON data
    return app.response_class(response=json.dumps(return_json, indent=4, sort_keys=True),
                              status=status,
                              mimetype=constants.JSON_TYPE)
