"""
ARM route blueprint for auth pages
Covers
- user_loader
- unauthorized_handler [GET]
- login [GET, POST]
- logout [POST]
- update_password [GET, POST]
"""
from sqlite3 import OperationalError
import bcrypt
from flask import redirect, render_template, request, Blueprint, flash, session, url_for
from flask_login import login_required, current_user, login_user, logout_user
from sqlalchemy.exc import SQLAlchemyError

from arm.ui import app, db, constants, login_manager, security
from arm.models.user import User
from arm.ui.forms import SetupForm, DBUpdate, PasswordReset
import arm.ui.utils as ui_utils
import arm.config.config as cfg

route_auth = Blueprint('route_auth', __name__,
                       template_folder='templates',
                       static_folder='../static')

MIN_PASSWORD_LENGTH = 8
SESSION_PW_KEY = "arm_pwv"
login_throttle = security.LoginThrottle(max_failures=5, lockout=30)


def _as_bytes(value):
    if value is None:
        return b""
    if isinstance(value, str):
        return value.encode("utf-8")
    return bytes(value)


def check_user_password(user, raw_password):
    """Constant-time check of raw_password (bytes) against the stored bcrypt hash."""
    if user is None or user.password is None:
        return False
    stored = _as_bytes(user.password)
    try:
        return bcrypt.checkpw(raw_password, stored)
    except (TypeError, ValueError):
        try:
            import hmac
            return hmac.compare_digest(bcrypt.hashpw(raw_password, _as_bytes(user.hash)), stored)
        except (TypeError, ValueError):
            return False


def password_version(user):
    """Fingerprint of the stored password hash; kept in the session."""
    return security.password_fingerprint(getattr(user, "password", None), app.config.get("SECRET_KEY"))


def _client_key():
    return request.remote_addr or "unknown"


@route_auth.route('/login', methods=['GET', 'POST'])
def login():
    """
    Login page if login is enabled
    :return: redirect
    """
    page_support_databaseupdate = "support/databaseupdate.html"

    # Check the database is current
    db_update = ui_utils.arm_db_check()
    if not db_update["db_current"] or not db_update["db_exists"]:
        dbform = DBUpdate(request.form)
        return render_template(page_support_databaseupdate, db_update=db_update, dbform=dbform)

    return_redirect = None
    try:
        admin = User.query.first()
    except (OperationalError, SQLAlchemyError) as e:
        # Handle no data found when querying the db
        flash(constants.NO_ADMIN_ACCOUNT, "danger")
        app.logger.error(constants.NO_ADMIN_ACCOUNT)
        app.logger.error(f"ERROR: Missing Data in the ARM User Table: {e}")
        dbform = DBUpdate(request.form)
        db_update = ui_utils.arm_db_check()
        return render_template(page_support_databaseupdate, db_update=db_update, dbform=dbform)

    # if a user is logged in
    if current_user.is_authenticated:
        return_redirect = redirect(constants.HOME_PAGE)

    form = SetupForm()
    if request.method == 'POST' and return_redirect is None:
        wait = login_throttle.seconds_left(_client_key())
        if wait:
            flash(f"Too many failed sign-ins. Try again in {wait} seconds.", "danger")
            return render_template('login.html', form=form), 429
    if return_redirect is None and form.validate_on_submit():
        login_username = form.username.data.strip()
        login_password = form.password.data.strip().encode('utf-8')
        if admin is None:
            app.logger.error("No admin account found in the user table")
            flash(constants.NO_ADMIN_ACCOUNT, "danger")
        elif login_username == admin.email and check_user_password(admin, login_password):
            login_throttle.success(_client_key())
            session.clear()
            login_user(admin)
            session[SESSION_PW_KEY] = password_version(admin)
            app.logger.debug("user was logged in - redirecting")
            if ui_utils.user_has_default_password(admin):
                flash("Change the default admin password before continuing.", "warning")
                return_redirect = redirect(url_for("route_auth.profile"))
            else:
                return_redirect = redirect(constants.HOME_PAGE)
        else:
            login_throttle.failure(_client_key())
            app.logger.warning(f"Failed sign-in from {_client_key()}")
            flash("Wrong username or password.", "danger")

    # If nothing has gone wrong, give them the login page
    if request.method == 'GET' or return_redirect is None:
        session["page_title"] = "Sign In"
        return_redirect = render_template('login.html', form=form)

    return return_redirect


@route_auth.route("/logout", methods=['POST'])
def logout():
    """
    Log user out (POST only, CSRF protected)
    :return:
    """
    logout_user()
    session.pop(SESSION_PW_KEY, None)
    flash("Signed Out", "success")
    return redirect('/')


@route_auth.route('/profile', methods=['GET', 'POST'])
@route_auth.route('/update_password', methods=['GET', 'POST'])
@login_required
def profile():
    """
    Account page: change password and log out.
    /update_password remains as an alias used by the default-password gate.
    """
    user = User.query.first()
    if user is None:
        flash(constants.NO_ADMIN_ACCOUNT, "danger")
        return redirect('/login')
    session["page_title"] = "Profile"
    form = PasswordReset()

    if form.validate_on_submit():
        username = form.username.data.strip()
        new_password = form.new_password.data.strip().encode('utf-8')
        old_password = form.old_password.data.strip().encode('utf-8')

        user = User.query.filter_by(email=username).first() or user

        if check_user_password(user, old_password):
            if new_password == b"password":
                flash("Choose a password other than the default.", "danger")
                return render_template('profile.html', user=user.email, form=form)
            if len(new_password) < MIN_PASSWORD_LENGTH:
                flash(f"The new password must be at least {MIN_PASSWORD_LENGTH} characters.", "danger")
                return render_template('profile.html', user=user.email, form=form)
            salt = bcrypt.gensalt()
            user.password = bcrypt.hashpw(new_password, salt)
            user.hash = salt
            try:
                db.session.commit()
                app.logger.info("Password successfully updated")
                # Every session (this one included) now has a stale password version.
                logout_user()
                session.clear()
                flash("Password Updated. Sign in with your new password.", "success")
                return redirect(url_for("route_auth.login"))
            except Exception as error:
                db.session.rollback()
                flash("Could not update the password. See the log.", "danger")
                app.logger.error(f"Error in updating password: {error}")
        else:
            flash("The current password is wrong.", "danger")
            app.logger.error("Current password does not match")

    return render_template('profile.html', user=user.email, form=form)


@login_manager.user_loader
def load_user(user_id):
    """
    Logged in check. The session must carry the current password version, so a
    password change signs out every other browser.
    :param user_id:
    :return:
    """
    try:
        user = User.query.get(int(user_id))
    except (OperationalError, SQLAlchemyError, TypeError, ValueError) as e:
        app.logger.error("Error getting user")
        app.logger.error(f"ERROR: {e}")
        return None
    if user is None:
        return None
    if session.get(SESSION_PW_KEY) != password_version(user):
        return None
    return user


@login_manager.unauthorized_handler
def unauthorized():
    """
    User isn't authorised to view the requested page
    :return: redirect to login page, or 401 JSON for API calls
    """
    if request.path.startswith("/json"):
        return app.response_class(
            response='{"success": false, "error": "Authentication required"}',
            status=401,
            mimetype=constants.JSON_TYPE,
        )
    return redirect('/login')


@app.before_request
def require_non_default_password():
    """Block the rest of the UI until the default admin password is changed."""
    if cfg.arm_config.get("DISABLE_LOGIN"):
        return None
    if not current_user.is_authenticated:
        return None
    endpoint = request.endpoint or ""
    if endpoint in ("route_auth.profile", "route_auth.logout", "route_auth.login", "static"):
        return None
    if request.path.startswith("/static"):
        return None
    admin = User.query.first()
    if not ui_utils.user_has_default_password(admin):
        return None
    if request.path.startswith("/json"):
        return app.response_class(
            response='{"success": false, "error": "Change the default admin password"}',
            status=403,
            mimetype=constants.JSON_TYPE,
        )
    flash("Change the default admin password before continuing.", "warning")
    return redirect(url_for("route_auth.profile"))
