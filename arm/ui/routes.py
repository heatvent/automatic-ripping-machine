#!/usr/bin/env python3
"""
Main routes for the A.R.M ui
Covers
- index [GET]
- error [GET]
- errorhandler [GET]
- setup [GET] -- penned for removal
Other routes handled in flask blueprints
- auth, database, history, jobs, logs, settings
"""
import os
import json
from pathlib import Path, PurePath
from werkzeug.exceptions import HTTPException
from flask import Flask, render_template, request, flash, \
    redirect, url_for, session, send_from_directory   # noqa: F401
from flask.logging import default_handler  # noqa: F401
from flask_login import LoginManager, login_required, \
    current_user, login_user, logout_user  # noqa: F401
from sqlalchemy.exc import SQLAlchemyError

import arm.ui.utils as ui_utils
from arm.ui import app, db, constants
from arm.models.job import Job
import arm.config.config as cfg
from arm.ui.forms import DBUpdate
from arm.ui.jobs.jobs import job_title, history_when

HOME_RECENT_COUNT = 4

# Load UISettings into Jinja (index_refresh, database_limit). The local name is
# unused; the side effect of arm_db_cfg() is what matters.
armui_cfg = ui_utils.arm_db_cfg()

# The Flask-Login manager, user_loader and unauthorized handler live in
# arm.ui (manager) and arm.ui.auth.auth (callbacks).


@app.route('/favicon.ico')
def favicon():
    """Serve the disc favicon from the site root so browsers pick it up."""
    return send_from_directory(
        os.path.join(app.static_folder, 'img'),
        'favicon.ico',
        mimetype='image/vnd.microsoft.icon',
    )


@app.route('/')
@app.route('/index.html')
@app.route('/index')
@login_required
def home():
    """
    The main homepage showing current rips
    """
    # Check the database is current
    db_update = ui_utils.arm_db_check()
    if not db_update["db_current"] or not db_update["db_exists"]:
        dbform = DBUpdate(request.form)
        app.logger.debug(f"Error with ARM DB: [{db_update['db_current']}]-[{db_update['db_exists']}]")
        return render_template("support/databaseupdate.html",
                               db_update=db_update,
                               dbform=dbform)

    # Page titles
    session["arm_name"] = cfg.arm_config['ARM_NAME']
    session["page_title"] = "Home"

    recent = []
    if os.path.isfile(cfg.arm_config['DBFILE']):
        try:
            # Active jobs come from /json?mode=joblist; Home lists the last few finished ones.
            recent = (db.session.query(Job)
                      .filter(Job.status.in_(['fail', 'success']))
                      .order_by(Job.job_id.desc())
                      .limit(HOME_RECENT_COUNT).all())
        except SQLAlchemyError as e:
            # db isn't setup
            app.logger.error(f"Error getting jobs from DB: {e}")
            return redirect(url_for('setup'))

    # Set authentication state for index
    authenticated = ui_utils.authenticated_state()

    app.logger.debug(f'Authentication state: {authenticated}')

    return render_template("index.html",
                           authenticated=authenticated,
                           recent=recent,
                           job_title=job_title,
                           history_when=history_when)


@app.route('/help')
def help_page():
    """In-app documentation for using ARM."""
    session["page_title"] = "Help"
    return render_template("help.html")


@app.route('/error')
def was_error():
    """
    Catch all error page
    :return: Error page
    """
    return render_template(constants.ERROR_PAGE, title='Error')


@app.errorhandler(404)
def handle_not_found(_error):
    """Plain "Page Not Found" card instead of the default page."""
    if request.path.startswith('/json') or request.args.get('json'):
        return {'success': False, 'error': 'Not found'}, 404
    return render_template(constants.ERROR_PAGE, title='Page Not Found', code=404), 404


@app.errorhandler(413)
def handle_too_large(_error):
    """Upload bigger than MAX_CONTENT_LENGTH (backup restore)."""
    limit_mb = int(app.config.get("MAX_CONTENT_LENGTH") or 0) // (1024 * 1024)
    if request.path.startswith("/restore_backup"):
        flash(f"That file is too large to restore (limit {limit_mb} MB).", "danger")
        return redirect("/settings#maintenance")
    return f"Request too large (limit {limit_mb} MB).", 413


@app.errorhandler(Exception)
def handle_exception(sent_error):
    """
    Exception handler - This breaks all the normal debug functions \n
    :param sent_error: error
    :return: error page
    """
    # pass through HTTP errors
    if isinstance(sent_error, HTTPException):
        return sent_error

    app.logger.error(f"Unhandled error on {request.method} {request.path}: {sent_error}", exc_info=sent_error)
    if request.path.startswith('/json') or request.args.get('json'):
        return_json = {
            'success': False,
            'path': request.path,
            'Error': 'Internal server error. See the ARM log for details.',
        }
        return app.response_class(response=json.dumps(return_json, indent=4, sort_keys=True),
                                  status=500,
                                  mimetype=constants.JSON_TYPE)

    return render_template(constants.ERROR_PAGE, error="Internal server error. See the ARM log for details."), 500


@app.route('/setup')
def setup():
    """
    This is the initial setup page for fresh installs
    This is no longer recommended for upgrades

    This function will do various checks to make sure everything can be setup for ARM
    Directory ups, create the db, etc
    """
    # perm_file = Path(PurePath(cfg.arm_config['INSTALLPATH'], "installed"))
    # app.logger.debug("perm " + str(perm_file))
    # # Check for install file and that db is correctly setup
    # if perm_file.exists() and ui_utils.setup_database():
    #     flash(f"{perm_file} exists, setup cannot continue. To re-install please delete this file.", "danger")
    #     return redirect("/")
    # dir0 = Path(PurePath(cfg.arm_config['DBFILE']).parent)
    # dir1 = Path(cfg.arm_config['RAW_PATH'])
    # dir3 = Path(cfg.arm_config['COMPLETED_PATH'])
    # dir4 = Path(cfg.arm_config['LOGPATH'])
    # arm_directories = [dir0, dir1, dir2, dir3, dir4]

    # try:
    #     for arm_dir in arm_directories:
    #         if not Path.exists(arm_dir):
    #             os.makedirs(arm_dir)
    #             flash(f"{arm_dir} was created successfully.", "success")
    # except FileNotFoundError as error:
    #     flash(f"Creation of the directory {dir0} failed {error}", "danger")
    #     app.logger.debug(f"Creation of the directory failed - {error}")
    # else:
    #     flash("Successfully created all of the ARM directories", "success")
    #     app.logger.debug("Successfully created all of the ARM directories")

    try:
        if ui_utils.setup_database():
            flash("Setup of the database was successful.", "success")
            app.logger.debug("Setup of the database was successful.")
            perm_file = Path(PurePath(cfg.arm_config['INSTALLPATH'], "installed"))
            write_permission_file = open(perm_file, "w")
            write_permission_file.write("boop!")
            write_permission_file.close()
            return redirect(constants.HOME_PAGE)
        flash("Couldn't setup database", "danger")
        app.logger.debug("Couldn't setup database")
        return redirect("/error")
    except Exception as error:
        flash(str(error))
        app.logger.error("Setup - " + str(error))
        return redirect(constants.HOME_PAGE)
