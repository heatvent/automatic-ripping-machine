#!/usr/bin/env python3
"""
The main runner for Automatic Ripping Machine

For help please visit https://github.com/automatic-ripping-machine/automatic-ripping-machine
"""
import argparse  # noqa: E402
import logging  # noqa: E402
import sys
import time  # noqa: E402
import datetime  # noqa: E402
import re  # noqa: E402
from argparse import Namespace
from importlib.util import find_spec
from pathlib import Path
from signal import signal, SIGTERM
from typing import Optional

import pyudev  # noqa: E402

# If the arm module can't be found, add the folder this file is in to PYTHONPATH
# This is a bad workaround for non-existent packaging
if find_spec("arm") is None:
    sys.path.append(str(Path(__file__).parents[2]))

import arm.config.config as cfg  # noqa E402
from arm.models.config import Config  # noqa: E402
from arm.models.job import Job, JobState, job_has_terminal_status  # noqa: E402
from arm.models.system_drives import SystemDrives  # noqa: E402
from arm.ripper import (arm_ripper, identify, logger,  # noqa: E402
                        music_brainz, utils)
from arm.ripper.ARMInfo import ARMInfo  # noqa E402
from arm.ui import app, constants, db  # noqa E402
from arm.ui.settings import DriveUtils as drive_utils  # noqa E402

job: Optional[Job] = None
args: Optional[Namespace] = None
log_file: Optional[str] = None


def entry():
    """ Entry to program, parses arguments"""
    parser = argparse.ArgumentParser(description='Process disc using ARM')
    parser.add_argument('-d', '--devpath', help='Devpath', required=True)
    parser.add_argument(
        "--syslog",
        help="Log to /dev/log",
        required=False,
        default=True,
        action=argparse.BooleanOptionalAction,
    )
    return parser.parse_args()


def log_udev_params(dev_path):
    """log all udev parameters"""

    logging.debug("******************* Logging udev attributes *******************")
    context = pyudev.Context()
    device = pyudev.Devices.from_device_file(context, dev_path)
    for key, value in device.items():
        logging.debug(f"{key}:{value}")
    logging.debug("******************* End udev attributes *******************")


def log_arm_params(job):
    """log all entry parameters"""

    # log arm parameters
    logging.info("******************* Logging ARM variables *******************")
    for key in ("devpath", "mountpoint", "title", "year", "video_type",
                "hasnicetitle", "label", "disctype", "manual_start"):
        logging.info(f"{key}: {str(getattr(job, key))}")
    logging.info("******************* End of ARM variables *******************")
    logging.info("******************* Logging config parameters *******************")
    for key in ("SKIP_TRANSCODE", "MAINFEATURE", "MAIN_TITLE_PICK", "MAIN_TITLE_ASK_SECONDS",
                "MINLENGTH", "MAXLENGTH",
                "VIDEOTYPE", "MANUAL_WAIT", "MANUAL_WAIT_TIME", "RIPMETHOD",
                "MKV_ARGS", "DELRAWFILES", "HB_PRESET_DVD", "HB_PRESET_BD",
                "HB_ARGS_DVD", "HB_ARGS_BD",                 "FFMPEG_CLI", "FFMPEG_LOCAL", "USE_FFMPEG",
                "FFMPEG_PRE_FILE_ARGS", "FFMPEG_POST_FILE_ARGS", "RAW_PATH", "TRANSCODE_PATH",
                "COMPLETED_PATH", "EXTRAS_SUB", "EMBY_REFRESH", "EMBY_SERVER",
                "EMBY_PORT", "NOTIFY_RIP", "NOTIFY_TRANSCODE",
                "MAX_CONCURRENT_TRANSCODES", "MAX_CONCURRENT_MAKEMKVINFO",
                "MKV_LANG", "MKV_VIDEO", "MKV_AUDIO", "MKV_INCLUDE_CORE",
                "MKV_EXCLUDE_COMMENTARY", "MKV_SUBTITLES"):
        logging.info(f"{key.lower()}: {str(cfg.arm_config.get(key, '<not given>'))}")
    logging.info("******************* End of config parameters *******************")


def check_fstab():
    """
    Check the fstab entries to see if ARM has been set up correctly
    :return: None

    # todo: remove this from the ripper and add into the ARM UI with a warning
    """
    logging.info("Checking for fstab entry.")
    try:
        with open('/etc/fstab', 'r') as fstab:
            lines = fstab.readlines()
    except OSError as error:
        logging.warning(f"Could not read /etc/fstab ({error}). Skipping fstab check.")
        return
    for line in lines:
        # Now grabs the real uncommented fstab entry
        if re.search("^" + re.escape(job.devpath), line):
            logging.info(f"fstab entry is: {line.rstrip()}")
            return
    logging.error("No fstab entry found.  ARM will likely fail.")


def _already_notified(error):
    """True when this failure (or one it wraps) already sent its own notification."""
    seen = set()
    while error is not None and id(error) not in seen:
        if getattr(error, "user_notified", False):
            return True
        seen.add(id(error))
        error = error.__cause__ or error.__context__
    return False


def main():
    """main disc processing function"""
    logging.info("Starting Disc identification")
    identify.identify(job)
    if job.disctype == "music" and music_brainz.needs_identification(job):
        # The first lookup (during log setup) failed or was busy: retry with
        # back-off before the manual wait so the UI shows the album.
        music_brainz.identify_with_retry(job)

    # Check db for entries matching the crc and successful
    have_dupes = utils.job_dupe_check(job)
    logging.debug(f"Value of have_dupes: {have_dupes}")

    utils.notify_entry(job)
    # Check if user has manual wait time enabled
    utils.check_for_wait(job)

    log_arm_params(job)
    check_fstab()

    # Ripper type assessment for the various media types
    # Type: dvd/bluray
    if job.disctype in ["dvd", "bluray"]:
        arm_ripper.rip_visual_media(have_dupes, job, log_file, job.has_track_99)

    # Type: Music
    elif job.disctype == "music":
        # A release picked during the manual wait replaces the automatic
        # identification (artist, album and track names).
        music_brainz.apply_manual_pick(job)
        if utils.rip_music(job, log_file):
            # abcde is done with the disc; free the tray before notify/Emby work.
            job.eject()
            utils.notify(job, constants.NOTIFY_RIP_COMPLETE,
                         f"{utils.notify_name(job)} is ready in your library.")
            utils.scan_emby()
            job.status = JobState.SUCCESS.value
            db.session.commit()
        else:
            logging.critical("Music rip failed.  See previous errors.  Exiting. ")
            job.status = JobState.FAILURE.value
            db.session.commit()
            job.eject()

    # Type: Data
    elif job.disctype == "data":
        logging.info("Disc identified as data")
        if utils.rip_data(job):
            job.eject()
            utils.notify(job, constants.NOTIFY_RIP_COMPLETE,
                         f"The data disc {utils.notify_name(job)} is copied."
                         if job.label else "The data disc is copied.")
            job.status = JobState.SUCCESS.value
            db.session.commit()
        else:
            logging.critical("Data rip failed.  See previous errors.  Exiting.")
            job.status = JobState.FAILURE.value
            if not job.errors:
                job.errors = "Data rip failed"
            db.session.commit()
            job.eject()

    # Type: undefined
    else:
        logging.critical("Couldn't identify the disc type. Exiting without any action.")
        job.status = JobState.FAILURE.value
        job.errors = "Couldn't identify the disc type"
        db.session.commit()
        job.eject()


def setup():
    global job
    global args
    global log_file

    def signal_handler(_signal, _frame_type):
        raise utils.RipperException("Received SIGTERM")

    # Handle SIGTERM so we can exit gracefully. Without this, no except: or finally: blocks are
    # run and the program exits immediately, potentially leaving the database in an invalid state.
    signal(SIGTERM, signal_handler)

    # Get arguments from arg parser
    args = entry()
    devpath = f"/dev/{args.devpath}"
    # Setup base logger - will log to <log directory>/arm.log, syslog & stdout
    # This will catch any permission errors
    arm_log = logger.create_early_logger(syslog=args.syslog)
    # Make sure all directories are fully setup
    utils.arm_setup(arm_log)
    drive = SystemDrives.query.filter_by(mount=devpath).one()  # unique mounts

    # With some drives and some disks, there is a race condition between creating the Job()
    # below and the drive being ready, so give it a chance to get ready (observed with LG SP80NB80)
    for num in range(1, 11):
        drive.tray_status()
        if drive.ready:
            break
        msg = f"[{num} of 10] Drive [{drive.mount}] appears to be empty or is not ready. Waiting 1s"
        logging.info(msg)
        time.sleep(1)
    else:  # no break
        # VMware passthrough and audio CDs often never report CDS_DISC_OK.
        # udev already decided there is a disc; aborting here leaves no job log.
        logging.warning(
            f"Drive [{drive.mount}] never reported ready "
            f"(ioctl tray status: {drive.tray}). Continuing anyway."
        )

    # ARM Job starts
    # Claim the drive before any slow identification so a second udev event cannot pass.
    utils.duplicate_run_check(devpath)
    job = Job(devpath)
    job.status = JobState.IDLE.value
    job.start_time = datetime.datetime.now()
    utils.database_adder(job)
    time.sleep(1)
    drive_utils.update_drive_job(job)

    # Capture and report the ARM Info
    arminfo = ARMInfo(cfg.arm_config["INSTALLPATH"], cfg.arm_config['DBFILE'])
    job.arm_version = arminfo.arm_version
    arminfo.get_values()

    # Config must exist before audio identification writes tracks (they read MINLENGTH).
    config = Config(cfg.arm_config, job_id=job.job_id)  # noqa: F811
    logging.debug(f"drive_mode: {drive.drive_mode}")
    job.manual_mode = drive.drive_mode == 'manual'
    db.session.commit()
    utils.database_adder(config)
    db.session.refresh(job)

    # Setup logging (audio CDs may query MusicBrainz here)
    log_file = logger.setup_job_log(job)
    db.session.commit()

    logging.info(f"************* Starting ARM processing at {datetime.datetime.now()} *************")

    try:
        # Delete old log files
        keep_logs = {
            row.logfile
            for row in Job.query.with_entities(Job.logfile).all()
            if row.logfile
        }
        if job.logfile:
            keep_logs.add(job.logfile)
        logger.clean_up_logs(
            cfg.arm_config["LOGPATH"],
            cfg.arm_config["LOGLIFE"],
            keep_names=keep_logs,
        )
    except Exception as error:
        logging.error(error, exc_info=True)

    logging.info(f"Job: {job.label}")  # This will sometimes be none
    # Check for zombie jobs and update status to 'failed'
    utils.clean_old_jobs()
    # Log all params/attribs from the drive
    log_udev_params(devpath)


if __name__ == "__main__":
    job = None
    final_status = None
    final_errors = None
    try:
        setup()
        main()
    except Exception as error:
        logging.critical("A fatal error has occurred and ARM is exiting.")
        print_stacktrace = (
            logging.getLogger().getEffectiveLevel() == logging.DEBUG
            or not isinstance(error, utils.RipperException)
        )
        logging.critical(error, exc_info=(error if print_stacktrace else None),)
        final_status = JobState.FAILURE.value
        final_errors = str(error)
        try:
            if _already_notified(error):
                logging.info("The user was already notified about this failure.")
            elif job:
                try:
                    name = utils.notify_name(job)
                except Exception:  # noqa: BLE001
                    name = "this disc"
                utils.notify(
                    job,
                    constants.NOTIFY_RIP_FAILED,
                    f"Something went wrong with {name}. See the log for details."
                )
            else:
                utils.notify(
                    None,
                    constants.NOTIFY_RIP_FAILED,
                    "Something went wrong while starting a job. See the log for details."
                )
        except Exception as notify_error:  # noqa: BLE001
            logging.error(f"Could not send the failure notification: {notify_error}")
        # Possibly add cleanup section here for failed job files
    else:
        if job:
            try:
                status = job.status
            except Exception:  # noqa: BLE001
                status = None
            final_status = status if job_has_terminal_status(status) else JobState.SUCCESS.value
    finally:
        if job:
            # Retries each step on its own and never raises: the job always
            # ends as success/fail and its drive is released.
            utils.finalize_job(job, final_status or JobState.FAILURE.value, errors=final_errors)
