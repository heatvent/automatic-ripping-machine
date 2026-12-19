"""Forms used in the arm ui"""
from flask_wtf import FlaskForm
from wtforms import StringField, SubmitField, SelectField, \
    IntegerField, BooleanField, PasswordField, Form, FieldList, FormField, \
    HiddenField, FileField
from wtforms.validators import DataRequired, Optional

from arm.config.config_utils import ENUM_SETTING_CHOICES


class TitleSearchForm(FlaskForm):
    """Main title search form used on pages\n
      - /titlesearch
      - /customTitle
      - /list_titles"""
    title = StringField('Title', validators=[DataRequired()])
    year = StringField('Year')
    submit = SubmitField('Submit')


class ChangeParamsForm(FlaskForm):
    """Change config parameters form, used on pages\n
          - /changeparams"""
    # Same names as Settings → Rip Method.
    RIPMETHOD = SelectField('Rip Method', choices=list(ENUM_SETTING_CHOICES["RIPMETHOD"]))
    DISCTYPE = SelectField('Disc Type', choices=[('dvd', 'DVD'), ('bluray', 'Blu-ray'),
                                                 ('music', 'Audio CD'), ('data', 'Data Disc')])
    # "music", "dvd", "bluray" and "data"
    MAINFEATURE = BooleanField('Main Movie Only')
    MINLENGTH = IntegerField('Minimum Length (Seconds)')
    MAXLENGTH = IntegerField('Maximum Length (Seconds)')
    submit = SubmitField('Save')


class SettingsForm(FlaskForm):
    """settings form used on pages\n
              - /settings"""
    MANUAL_WAIT = StringField('MANUAL_WAIT', validators=[Optional()])
    DATE_FORMAT = StringField('DATE_FORMAT', validators=[Optional()])
    HB_PRESET_DVD = StringField('HB_PRESET_DVD', validators=[Optional()])
    HB_PRESET_BD = StringField('HB_PRESET_BD', validators=[Optional()])
    HANDBRAKE_CLI = StringField('HANDBRAKE_CLI', validators=[Optional()])
    DBFILE = StringField('DBFILE', validators=[Optional()])
    LOGPATH = StringField('LOGPATH', validators=[Optional()])
    INSTALLPATH = StringField('INSTALLPATH', validators=[Optional()])
    RAW_PATH = StringField('RAW_PATH', validators=[Optional()])
    TRANSCODE_PATH = StringField('TRANSCODE_PATH', validators=[Optional()])
    COMPLETED_PATH = StringField('COMPLETED_PATH', validators=[Optional()])
    submit = SubmitField('Submit')


class UiSettingsForm(FlaskForm):
    """UI settings form, used on Settings → General → Web UI.

    notify_refresh is posted as a hidden field so the existing DB column still
    round-trips. Do not add a visible control unless the toasts come back.
    """
    index_refresh = IntegerField('index_refresh', validators=[DataRequired()])
    use_icons = StringField('use_icons')
    save_remote_images = StringField('save_remote_images')
    bootstrap_skin = StringField('bootstrap_skin', validators=[Optional()])
    language = StringField('language', validators=[Optional()])
    database_limit = IntegerField('database_limit', validators=[DataRequired()])
    notify_refresh = IntegerField('notify_refresh', validators=[DataRequired()])
    submit = SubmitField('Submit')


class SetupForm(FlaskForm):
    """"
    ARM User Login form.
    This form is used on:
      - /login

    Fields:
        username (StringField): The user's username (required).
        password (PasswordField): The user's password (required).
        submit (SubmitField): Button to submit the login form.
    """
    username = StringField('username', validators=[DataRequired()])
    password = PasswordField('password', validators=[DataRequired()])
    submit = SubmitField('Submit')


class PasswordReset(FlaskForm):
    """
    Password reset form.
    This form is used on:
      - /update_password (for authenticated users to change their password)

    Fields:
        username (StringField): The user's username (required).
        old_password (PasswordField): The user's current password (required).
        new_password (PasswordField): The new password to set (required).
        submit (SubmitField): Button to submit the form.
    """
    username = StringField('username', validators=[DataRequired()])
    old_password = PasswordField('password', validators=[DataRequired()])
    new_password = PasswordField('password', validators=[DataRequired()])
    submit = SubmitField('Submit')


class AbcdeForm(FlaskForm):
    """CSRF wrapper for CD ripper (abcde) settings on /settings."""


class RestoreBackupForm(FlaskForm):
    """Restore an ARM backup zip on the Maintenance tab."""
    backup_file = FileField('backup_file')
    submit = SubmitField('Restore')


class RipProfileForm(FlaskForm):
    """CSRF wrapper for Settings → Rip Profile (fields are plain inputs)."""


class MaintenanceActionForm(FlaskForm):
    """CSRF wrapper for Maintenance tab delete actions."""
    action = HiddenField('action', validators=[DataRequired()])
    confirm_text = StringField('confirm_text', validators=[Optional()])


class SystemInfoDrives(FlaskForm):
    """
    SystemInformation Form, to update system drive name (nickname) and description
      - /systeminfo
      - /settings
    """
    id = IntegerField('Drive ID', validators=[DataRequired()])
    name = StringField('Name', validators=[DataRequired()])
    description = StringField('Description', validators=[Optional()])
    drive_mode = SelectField('Drive Mode',
                             validators=[DataRequired()],
                             choices=[
                                 ('auto', 'Auto'),
                                 ('manual', 'Manual')
                             ],
                             )
    submit = SubmitField('Submit')


class DBUpdate(FlaskForm):
    """
    Update or re-install the arm DB file
      - /db_update  (called from /index)
    """
    dbfix = StringField('dbfix', validators=[DataRequired()])
    submit = SubmitField('Submit')


class TrackForm(Form):
    """
    ID and Checkbox status for fields in TrackFormDynamic
    """
    track_ref = HiddenField('ID')
    checkbox = BooleanField('Checkbox')


class TrackFormDynamic(FlaskForm):
    """
    Dynamic form for Job Tracks
    - /jobdetail (called by jobs)
    """
    track_ref = FieldList(FormField(TrackForm), min_entries=1)
