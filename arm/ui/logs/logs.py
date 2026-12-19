"""Log viewer (/logs, /logreader) and a bookmark redirect for /listlogs."""

import os
import time
from pathlib import Path
from flask_login import LoginManager, login_required  # noqa: F401
from flask import render_template, request, Blueprint, send_file, session, redirect, url_for
from werkzeug.routing import ValidationError

import arm.ui.utils as ui_utils
from arm.ui import app
import arm.config.config as cfg
from arm.models.job import Job, JOB_STATUS_FINISHED

route_logs = Blueprint('route_logs', __name__,
                       template_folder='templates',
                       static_folder='../static')


@route_logs.route('/logs')
@login_required
def logs():
    """
    This is the main page for viewing a logfile

    The page polls /logreader for a finite snapshot of the file.
    """
    mode = request.args['mode']
    logfile = request.args['logfile']
    session["page_title"] = "Log"

    return render_template('logview.html', file=logfile, mode=mode, log_title=_log_job_title(logfile))


def _log_job_title(logfile):
    """"Inception (2010)" for a rip's log, or "" for system logs."""
    try:
        job = Job.query.filter_by(logfile=logfile).order_by(Job.job_id.desc()).first()
    except Exception:  # noqa: BLE001
        return ""
    if job is None:
        return ""
    from arm.ui.jobs.jobs import job_title
    return job_title(job)


@route_logs.route('/listlogs', defaults={'path': ''})
@login_required
def listlogs(path):
    """Old log-list page; the files now sit at the bottom of History."""
    return redirect(url_for("route_jobs.view_jobs") + "#other-logs")


@route_logs.route('/logreader')
@login_required
def logreader():
    """
    The default logreader output function

    This will display or allow downloading the requested logfile.
    View modes return a finite snapshot so the page can poll without holding a thread.
    """
    log_path = cfg.arm_config['LOGPATH']
    mode = request.args.get('mode')
    session["page_title"] = "Logs"

    # We should use the job id and not get the raw logfile from the user
    # Maybe search database and see if we can match the logname with a previous rip ?
    full_path = os.path.join(log_path, request.args.get('logfile'))
    ui_utils.validate_logfile(
        request.args.get('logfile'),
        mode,
        Path(full_path),
        require_exists=(mode == "download"),
    )

    if mode == "download":
        return send_file(full_path, as_attachment=True)
    if mode not in ("armcat", "full", "tail"):
        raise ValidationError

    try:
        stat = os.stat(full_path)
        etag = f'"{mode}-{stat.st_size}-{stat.st_mtime_ns}"'
    except OSError:
        stat = None
        etag = f'"{mode}-missing"'
    active = "1" if _log_is_active(request.args.get('logfile'), stat) else "0"
    if request.headers.get("If-None-Match") == etag:
        # Unchanged since the last poll: do not re-read the file.
        response = app.response_class("", status=304)
    else:
        text = ui_utils.read_log_for_view(full_path, mode)
        response = app.response_class(text, mimetype='text/plain')
    response.headers["ETag"] = etag
    response.headers["X-Log-Active"] = active
    response.headers["Cache-Control"] = "no-store"
    return response


LOG_IDLE_SECONDS = 600


def _log_is_active(logfile, stat):
    """True while the log's job is unfinished, or (no job) it changed recently."""
    try:
        job = Job.query.filter_by(logfile=logfile).order_by(Job.job_id.desc()).first()
    except Exception:  # noqa: BLE001
        job = None
    if job is not None:
        finished = {state.value for state in JOB_STATUS_FINISHED}
        return job.status not in finished
    if stat is None:
        return True
    return (time.time() - stat.st_mtime) < LOG_IDLE_SECONDS
