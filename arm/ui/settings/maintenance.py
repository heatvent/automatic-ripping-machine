"""Maintenance tab helpers: job stats, bulk deletes, backup/restore."""
import logging
import os
import shutil
import sqlite3

from sqlalchemy import or_, text

from arm.models.config import Config
from arm.models.job import JOB_STATUS_FINISHED, Job, JobState
from arm.models.track import Track
from arm.ui import db, security
from arm.ui.settings import DriveUtils as drive_utils
from arm.ui.settings.backup_zip import (
    BackupError,
    MEMBER_ABCDE,
    MEMBER_APPRISE,
    MEMBER_ARM_YAML,
    MEMBER_DB,
    atomic_replace,
    build_backup_zip,
    extract_backup_zip,
)

FINISHED_STATUSES = tuple(state.value for state in JOB_STATUS_FINISHED)

log = logging.getLogger("armui")


def backup_paths():
    """Live config and database paths included in a backup zip."""
    import arm.config.config as cfg
    return {
        "arm_yaml": cfg.arm_config_path,
        "apprise": cfg.apprise_config_path,
        "abcde": cfg.abcde_config_path,
        "dbfile": cfg.arm_config.get("DBFILE"),
    }


def make_backup_zip():
    """Return (BytesIO, filename) for a downloadable backup."""
    import arm.config.config as cfg
    version = "unknown"
    install = cfg.arm_config.get("INSTALLPATH", "/opt/arm")
    version_file = os.path.join(install, "VERSION")
    try:
        with open(version_file, encoding="utf-8") as handle:
            version = handle.read().strip() or version
    except OSError:
        pass
    return build_backup_zip(backup_paths(), arm_version=version)


def job_stats():
    """Counts shown on the Maintenance tab."""
    total = Job.query.count()
    failed = Job.query.filter(Job.status == JobState.FAILURE.value).count()
    unfinished = Job.query.filter(
        or_(Job.status.is_(None), Job.status.notin_(FINISHED_STATUSES))
    ).count()
    return {
        "total": total,
        "failed": failed,
        "unfinished": unfinished,
        "finished": Job.query.filter(Job.status.in_(FINISHED_STATUSES)).count(),
    }


def _delete_job_row(job):
    """Remove one job row and its tracks/config. Does not delete ripped files."""
    drive_utils.job_cleanup(job.job_id)
    Track.query.filter_by(job_id=job.job_id).delete()
    Config.query.filter_by(job_id=job.job_id).delete()
    db.session.delete(job)


def delete_jobs(scope):
    """Delete failed jobs, or all finished jobs. Returns (deleted, skipped)."""
    if scope == "failed":
        jobs = Job.query.filter(Job.status == JobState.FAILURE.value).all()
        skipped = 0
    elif scope == "all":
        jobs = Job.query.filter(Job.status.in_(FINISHED_STATUSES)).all()
        skipped = Job.query.filter(
            or_(Job.status.is_(None), Job.status.notin_(FINISHED_STATUSES))
        ).count()
    else:
        raise BackupError("Unknown maintenance action.")

    deleted = 0
    for job in jobs:
        _delete_job_row(job)
        deleted += 1
    db.session.commit()
    _vacuum_sqlite()
    return deleted, skipped


def _vacuum_sqlite():
    """Reclaim space after bulk deletes. Safe to ignore if SQLite is busy."""
    try:
        db.session.commit()
        db.session.remove()
        with db.engine.connect() as conn:
            conn = conn.execution_options(isolation_level="AUTOCOMMIT")
            conn.execute(text("VACUUM"))
    except Exception as err:  # noqa: BLE001
        log.warning("SQLite VACUUM after maintenance failed: %s", err)


def _checkpoint_and_close(dbfile):
    """Flush WAL and drop the SQLAlchemy connection before replacing arm.db."""
    if not dbfile or not os.path.isfile(dbfile):
        db.session.remove()
        db.engine.dispose()
        return
    try:
        conn = sqlite3.connect(dbfile)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error as err:
        log.warning("Could not checkpoint SQLite before restore: %s", err)
    db.session.remove()
    db.engine.dispose()


def _validate_yaml_member(path, label, require_mapping=True):
    import yaml
    try:
        with open(path, encoding="utf-8") as handle:
            loaded = yaml.safe_load(handle)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as err:
        raise BackupError(f"The {label} in the backup is not valid YAML.") from err
    if loaded is None and not require_mapping:
        return {}
    if not isinstance(loaded, dict):
        raise BackupError(f"The {label} in the backup is not a settings file.")
    return loaded


def _validate_arm_yaml(path):
    import arm.config.config as cfg
    loaded = _validate_yaml_member(path, "arm.yaml")
    for key in security.COMMAND_SETTING_KEYS:
        if key in loaded and security.command_setting_error(loaded.get(key), check_exists=False):
            raise BackupError(f"The backup arm.yaml has an unsafe {key} value.")
    for key in security.SCRIPT_SETTING_KEYS:
        value = loaded.get(key)
        if value and security.script_setting_error(value, check_exists=False):
            raise BackupError(f"The backup arm.yaml has an unsafe {key} value.")
    abcde_path = loaded.get("ABCDE_CONFIG_FILE")
    if abcde_path and security.abcde_path_error(abcde_path, cfg.arm_config_path):
        raise BackupError("The backup arm.yaml points ABCDE_CONFIG_FILE outside the config folder.")


def _validate_text_member(path, label):
    try:
        with open(path, "rb") as handle:
            data = handle.read()
        data.decode("utf-8")
    except (OSError, UnicodeDecodeError) as err:
        raise BackupError(f"The {label} in the backup is not a text file.") from err
    if b"\x00" in data:
        raise BackupError(f"The {label} in the backup is not a text file.")


def _validate_db_member(path):
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error as err:
        raise BackupError("The database in the backup cannot be opened.") from err
    try:
        result = conn.execute("PRAGMA integrity_check").fetchone()
        if not result or str(result[0]).lower() != "ok":
            raise BackupError("The database in the backup failed its integrity check.")
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.DatabaseError as err:
        raise BackupError("The database in the backup is damaged.") from err
    finally:
        conn.close()
    for table in ("job", "user"):
        if table not in tables:
            raise BackupError("The database in the backup is not an ARM database.")


def validate_backup_members(extracted):
    """Check every member before anything on disk is replaced."""
    if MEMBER_ARM_YAML in extracted:
        _validate_arm_yaml(extracted[MEMBER_ARM_YAML])
    if MEMBER_APPRISE in extracted:
        _validate_yaml_member(extracted[MEMBER_APPRISE], "apprise.yaml", require_mapping=False)
    if MEMBER_ABCDE in extracted:
        _validate_text_member(extracted[MEMBER_ABCDE], "abcde.conf")
    if MEMBER_DB in extracted:
        _validate_db_member(extracted[MEMBER_DB])


def restore_backup_zip(zip_source, extracted_dir):
    """Replace config files and the database from a backup zip.

    Every member is validated first. Current files are copied aside and put
    back if any replacement fails. The caller should ask the user to restart
    the web UI afterwards.
    """
    stats = job_stats()
    if stats["unfinished"]:
        raise BackupError(
            "Restore is blocked while a rip or transcode is running."
        )
    _manifest, extracted = extract_backup_zip(zip_source, extracted_dir)
    validate_backup_members(extracted)
    paths = backup_paths()
    dbfile = paths.get("dbfile")
    plan = [
        (MEMBER_ARM_YAML, paths.get("arm_yaml")),
        (MEMBER_APPRISE, paths.get("apprise")),
        (MEMBER_ABCDE, paths.get("abcde")),
        (MEMBER_DB, dbfile),
    ]
    plan = [(member, dest) for member, dest in plan if extracted.get(member) and dest]
    if MEMBER_DB in extracted:
        _checkpoint_and_close(dbfile)

    aside_dir = os.path.join(extracted_dir, "_previous")
    os.makedirs(aside_dir, exist_ok=True)
    saved = {}
    for index, (member, dest) in enumerate(plan):
        if os.path.isfile(dest):
            copy = os.path.join(aside_dir, f"{index}")
            shutil.copy2(dest, copy)
            saved[dest] = copy
        else:
            saved[dest] = None

    done = []
    try:
        for member, dest in plan:
            if member == MEMBER_DB:
                for suffix in ("-wal", "-shm"):
                    leftover = dest + suffix
                    if os.path.isfile(leftover):
                        os.remove(leftover)
            atomic_replace(extracted[member], dest)
            done.append(dest)
    except Exception as err:
        log.error("Restore failed, putting the previous files back: %s", err)
        for dest in done:
            previous = saved.get(dest)
            try:
                if previous:
                    atomic_replace(previous, dest)
                elif os.path.isfile(dest):
                    os.remove(dest)
            except OSError as undo_err:
                log.error("Could not roll back %s: %s", dest, undo_err)
        raise BackupError("Restore failed; the previous files were put back.") from err
    return True
