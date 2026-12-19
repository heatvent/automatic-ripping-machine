#!/usr/bin/env python3
"""Collection of utility functions"""
import os
import logging
import subprocess
import shutil
import tempfile
import time
import datetime
import random
import shlex
from logging import Logger
from pathlib import Path, PurePath
from math import ceil

import bcrypt
import requests
import apprise
import psutil

from netifaces import interfaces, ifaddresses, AF_INET

import arm.config.config as cfg
from arm.ripper.ProcessHandler import arm_subprocess
from arm.ui import db  # needs to be imported before models
from arm.models.job import Job, JobState, job_holds_drive
from arm.models.track import Track
from arm.models.user import User
from arm.models.system_drives import SystemDrives
from arm.ripper import apprise_bulk
from arm.title_format import clean_for_filename

NOTIFY_TITLE = "ARM"
DTITLE_SEP = " / "

DISC_TYPE_NAMES = {
    "bluray": "Blu-ray",
    "dvd": "DVD",
    "music": "Audio CD",
    "data": "Data Disc",
}


class RipperException(Exception):
    pass


def notified_exception(message):
    """RipperException for a failure the user was already told about.

    main.py skips its generic "Rip Failed" notification for these, so the
    user gets one clear message instead of two.
    """
    error = RipperException(message)
    error.user_notified = True
    return error


def disc_type_name(disctype):
    """Plain disc type for notifications ("Blu-ray", "DVD", "Audio CD", "Data Disc")."""
    return DISC_TYPE_NAMES.get(str(disctype or "").lower(), "Disc")


def _valid_year(year):
    text = str(year or "").strip()
    return text if len(text) == 4 and text.isdigit() and text != "0000" else ""


def notify_name(job):
    """How a job is named in notifications: "Title (Year)", album name or disc label.

    Never shows "None" or a made-up placeholder.
    """
    if job is None:
        return "this disc"
    disctype = str(getattr(job, "disctype", "") or "").lower()
    title = " ".join(str(getattr(job, "title", None) or "").split())
    label = " ".join(str(getattr(job, "label", None) or "").split())
    if title.lower() == "none":
        title = ""
    if label.lower() == "none":
        label = ""
    if disctype == "music":
        placeholder = not title
        if title:
            try:
                from arm.ripper.music_brainz import is_placeholder_title
                placeholder = is_placeholder_title(title)
            except Exception:  # noqa: BLE001 - naming must never break a notification
                placeholder = title.lower() == "not identified"
        return "Unknown Album" if placeholder else title
    if disctype == "data":
        return label or "Data Disc"
    name = title or label
    if not name:
        return "Unknown Disc"
    year = _valid_year(getattr(job, "year", None))
    return f"{name} ({year})" if year else name


def format_job_errors(errors):
    """Turn job.errors into a single message.

    job.errors is a Text column, so joining it as a sequence splits the
    message into letters.
    """
    if not errors:
        return ""
    if isinstance(errors, str):
        return errors
    if isinstance(errors, (list, tuple, set)):
        return ", ".join(str(item) for item in errors)
    return str(errors)


def _manual_wait_seconds(job):
    try:
        return int(job.config.MANUAL_WAIT_TIME or 0)
    except (TypeError, ValueError, AttributeError):
        return 0


def should_wait_for_manual(job):
    """True when this job should pause for a UI title override.

    MANUAL_WAIT applies to every disc (movies, series and music CDs), in auto
    and manual drive mode alike. The only reason to skip it is that the user
    already picked a title for this job.
    """
    config = getattr(job, "config", None)
    if config is None or not getattr(config, "MANUAL_WAIT", False):
        return False
    if getattr(job, "title_manual", None):
        return False
    return _manual_wait_seconds(job) > 0


def notify(job, title: str, body: str):
    """Send outbound alerts (Apprise, IFTTT, Pushover, Pushbullet, bash, JSON).

    This does not write an in-app inbox. Home and History are the on-machine
    view of jobs; Settings → Notifications only configures these remote sends.
    Failures are logged and ripping continues.
    """

    # Prepend Site Name if configured
    if cfg.arm_config["ARM_NAME"] != "":
        title = f"[{cfg.arm_config['ARM_NAME']}] - {title}"

    # append Job ID if configured
    if cfg.arm_config["NOTIFY_JOBID"] and job is not None:
        title = f"{title} - {job.job_id}"

    logging.debug(f"apprise message, title: {title} body: {body}")

    bash_notify(cfg.arm_config, title, body)

    # Sent to remote sites
    # Create an Apprise instance
    apobj = apprise.Apprise()
    if cfg.arm_config["PB_KEY"] != "":
        apobj.add('pbul://' + str(cfg.arm_config["PB_KEY"]))
    if cfg.arm_config["IFTTT_KEY"] != "":
        apobj.add('ifttt://' + str(cfg.arm_config["IFTTT_KEY"]) + "@" + str(cfg.arm_config["IFTTT_EVENT"]))
    if cfg.arm_config["PO_USER_KEY"] != "":
        apobj.add('pover://' + str(cfg.arm_config["PO_USER_KEY"]) + "@" + str(cfg.arm_config["PO_APP_KEY"]))
    if cfg.arm_config["JSON_URL"] != "":
        apobj.add(str(cfg.arm_config["JSON_URL"]).replace("http://", "json://").replace("https://", "jsons://"))
    try:
        apobj.notify(body, title=title)
    except Exception as error:  # noqa: E722
        logging.error(f"Failed sending notifications. error:{error}. Continuing processing...")

    # Bulk send notifications, using the config set on the ripper config page
    if cfg.arm_config["APPRISE"] != "":
        try:
            apprise_bulk.apprise_notify(cfg.arm_config["APPRISE"], title, body)
            logging.debug(f"apprise-config: {cfg.arm_config['APPRISE']}")
        except Exception as error:  # noqa: E722
            logging.error(f"Failed sending apprise notifications. {error}")


def bash_notify(cfg, title, body):
    """Optional local script from Settings → Notifications (BASH_SCRIPT)."""
    if cfg['BASH_SCRIPT'] != "":
        arm_subprocess(["/usr/bin/env", "bash", cfg['BASH_SCRIPT'], title, body])


def notify_entry(job):
    """Outbound alert when a disc is identified, before ripping starts."""
    if job.disctype in ["dvd", "bluray"]:
        if cfg.arm_config["UI_BASE_URL"] == "":
            display_address = (f"http://{check_ip()}:{job.config.WEBSERVER_PORT}")
        else:
            display_address = str(cfg.arm_config["UI_BASE_URL"])
        display_address = display_address.rstrip("/")
        scope = "Main Movie Only" if getattr(job.config, "MAINFEATURE", False) else "All Titles"
        notify(job, "Disc Found",
               f"{notify_name(job)} · {disc_type_name(job.disctype)} · {scope}\n"
               f"Edit: {display_address}/jobdetail?job_id={job.job_id}")
    elif job.disctype == "music":
        notify(job, "Disc Found", f"{notify_name(job)} · Audio CD\nRipping all tracks.")
    elif job.disctype == "data":
        label = " ".join(str(job.label or "").split())
        heading = f"{label} · Data Disc" if label and label.lower() != "none" else "Data Disc"
        notify(job, "Disc Found", f"{heading}\nCopying the files.")
    else:
        raise RipperException("Could not determine disc type")


def sleep_check_process(process_str, max_processes, sleep=(20, 120, 10)):
    """
    New function to check for max_transcode from job.config and force obey limits\n
    :param str process_str: The process string from arm.yaml
    :param int max_processes: The user defined limit for maximum transcodes
    :param (tuple, int) sleep: tuple: (min sleep time, max sleep time, step) or sleep time as int.
    :return bool: when we have space in the transcode queue
    """
    if max_processes <= 0:
        return False  # sleep limit disabled
    if isinstance(sleep, int):
        sleep = (sleep, sleep + 1, 1)
    if not isinstance(sleep, tuple):
        raise TypeError(sleep)
    loop_count = max_processes + 1
    logging.info(f"Starting sleep check of {process_str}")
    while loop_count >= max_processes:
        # The process might disappear during loops, so we need to query the
        # name upfront.
        loop_count = sum(
            1 for proc in psutil.process_iter(['name'])
            if proc.info.get('name') == process_str
        )
        if max_processes > loop_count:
            break
        # Try to make each check at different times
        random_time = random.randrange(*sleep)
        logging.debug(f"{loop_count} processes running. Sleeping for {random_time}s.")
        time.sleep(random_time)
    logging.info(f"Exiting sleep check of {process_str}")
    return True


def convert_job_type(video_type):
    """
    Converts the job_type to the correct sub-folder
    :param video_type: job.video_type
    :return: string of the correct folder
    """
    if video_type == "movie":
        type_sub_folder = "movies"
    elif video_type == "series":
        type_sub_folder = "tv"
    else:
        type_sub_folder = "unidentified"
    return type_sub_folder


# Files that don't make a folder "used" (Windows/macOS/Plex leave these behind).
_IGNORABLE_DIR_ENTRIES = {".ds_store", "thumbs.db", "desktop.ini", ".plexignore"}
INCOMING_DIR = ".arm-incoming"
_NETWORK_FS = {"cifs", "smb3", "smbfs", "nfs", "nfs4", "fuse.vmhgfs-fuse", "fuse.sshfs", "9p", "virtiofs"}


def dir_is_empty(path):
    """True if ``path`` is a folder with nothing in it worth keeping."""
    try:
        entries = os.listdir(path)
    except OSError:
        return False
    return all(entry.lower() in _IGNORABLE_DIR_ENTRIES for entry in entries)


def _mount_fstype(path):
    """File system type of the mount that holds ``path`` (longest mount point), or None."""
    target = os.path.normpath(str(path))
    best, found = -1, None
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as handle:
            for line in handle:
                fields = line.split()
                if " - " not in line or len(fields) < 5:
                    continue
                mount_point = os.path.normpath(fields[4].replace("\\040", " "))
                inside = target == mount_point or target.startswith(mount_point.rstrip("/") + "/")
                if inside and len(mount_point) >= best:
                    best = len(mount_point)
                    found = line.split(" - ", 1)[1].split()[0]
    except OSError:
        return None
    return found


def movies_path():
    """MOVIES_PATH when it is set and its network share is mounted, else None.

    MOVIES_PATH is the movie library folder on a network share (for example
    the Plex PC's Movies share). If the share is not mounted, ARM falls back
    to COMPLETED_PATH/movies so nothing lands on the VM's own disk.
    """
    path = str(cfg.arm_config.get("MOVIES_PATH") or "").strip()
    if not path:
        return None
    try:
        os.listdir(path)  # wakes an automount
    except OSError as error:
        logging.warning(f"MOVIES_PATH {path} is not reachable ({error}); using COMPLETED_PATH/movies.")
        return None
    fstype = _mount_fstype(path)
    if fstype not in _NETWORK_FS:
        logging.warning(f"MOVIES_PATH {path} is not on a mounted share ({fstype or 'not mounted'}); "
                        "using COMPLETED_PATH/movies.")
        return None
    return path


def completed_dir(config, video_type):
    """Final library folder for this kind of disc (movies may go to MOVIES_PATH)."""
    if video_type == "movie":
        direct = movies_path()
        if direct:
            return direct
    return os.path.join(config.COMPLETED_PATH, convert_job_type(video_type))


def direct_raw_base(job):
    """Where MakeMKV should write a lossless movie rip, or None for RAW_PATH.

    A lossless movie (no transcode, MKV rip method) is ripped straight onto the
    movie share into a hidden ``.arm-incoming`` folder; moving it into the
    library afterwards is then a rename on the same share, not a copy.
    """
    if job.video_type != "movie" or not job.config.SKIP_TRANSCODE:
        return None
    if str(job.config.RIPMETHOD).lower() != "mkv":
        return None
    base = movies_path()
    if not base:
        return None
    incoming = os.path.join(base, INCOMING_DIR)
    try:
        os.makedirs(incoming, exist_ok=True)
        ignore = os.path.join(incoming, ".plexignore")
        if not os.path.exists(ignore):
            # Keep Plex from scanning half-written rips.
            with open(ignore, "w", encoding="utf-8") as handle:
                handle.write("*\n")
    except OSError as error:
        logging.warning(f"Can't use {incoming} ({error}); ripping to RAW_PATH instead.")
        return None
    return incoming


def fix_job_title(job):
    """
    Validate the job title remove/add job year as needed\n
    :param job:
    :return: corrected job.title
    """
    base = job.title_manual or job.title or ""
    if job.year and job.year != "0000" and job.year != "":
        job_title = f"{base} ({job.year})"
    else:
        job_title = str(base)
    return clean_for_filename(job_title)


#  ############## Start of post processing functions
def move_files(base_path, filename, job, is_main_feature=False):
    """
    Run extra checks then move files from RAW_PATH or TRANSCODE_PATH to final media directory\n
    :param str base_path: Path to source directory\n
    :param str filename: name of file to be moved\n
    :param job: instance of Job class\n
    :param bool is_main_feature: if current is main feature move to main dir
    :return str: Full movie path
    """
    video_title = fix_job_title(job)
    logging.debug(f"Arguments: {base_path} : {filename} : "
                  f"{job.hasnicetitle} : {video_title} : {is_main_feature}")
    # If filename is blank skip and return
    if filename == "":
        logging.info(f"{filename} is empty... Skipping")
        return None

    movie_path = job.path
    logging.info(f"Moving {job.video_type} {filename} to {movie_path}")
    # For series there are no extras so always use the base path
    extras_path = os.path.join(movie_path, job.config.EXTRAS_SUB) if job.video_type != "series" else movie_path
    make_dir(movie_path)

    if is_main_feature:
        movie_file = os.path.join(movie_path, video_title + "." + job.config.DEST_EXT)
        logging.info(f"Track is the Main Title.  Moving '{os.path.join(base_path, filename)}' to {movie_file}")
        target = movie_file
        moved = move_files_main(os.path.join(base_path, filename), movie_file, movie_path)
    else:
        # Don't make the extra's path unless we need it
        make_dir(extras_path)
        logging.info(f"Moving '{os.path.join(base_path, filename)}' to {extras_path}")
        # This also handles series - But it doesn't use the extras folder
        target = os.path.join(extras_path, filename)
        moved = move_files_main(os.path.join(base_path, filename), target, extras_path)
    if not moved:
        record_move_problem(job, f"{filename} was not moved to {target}")
    return movie_path


def record_move_problem(job, message):
    """Remember that a file stayed behind, so its raw/transcode copy is kept.

    Adds the message to job.errors as well.
    """
    if job is None:
        return
    problems = getattr(job, "_arm_move_problems", None)
    if problems is None:
        problems = []
        try:
            job._arm_move_problems = problems
        except AttributeError:
            return
    problems.append(str(message))
    logging.error(f"File move problem: {message}. Raw and transcoded files will be kept.")
    existing = format_job_errors(getattr(job, "errors", None))
    combined = f"{existing}; {message}" if existing else str(message)
    try:
        database_updater({"errors": combined}, job)
    except Exception as error:  # noqa: BLE001
        logging.error(f"Could not save the move problem to the job: {error}")


def job_has_move_problems(job):
    """True when a file of this job could not be moved to its final folder."""
    return bool(getattr(job, "_arm_move_problems", None))


def path_exists_ci(path):
    """True if ``path`` exists, ignoring case.

    The completed folder can be a case-insensitive Windows share, where
    "Movie" and "movie" are the same folder.
    """
    if not path:
        return False
    if os.path.lexists(path):
        return True
    parent, name = os.path.split(os.path.normpath(str(path)))
    try:
        entries = os.listdir(parent or ".")
    except OSError:
        return False
    wanted = name.casefold()
    return any(entry.casefold() == wanted for entry in entries)


def unique_output_dir(path, job):
    """Create and return ``path``, or ``path_<stage>`` (and a counter) if it already exists."""
    candidate = path
    if path_exists_ci(candidate) and os.path.isdir(candidate) and dir_is_empty(candidate):
        logging.info(f"Output directory \"{path}\" exists but is empty; using it.")
        return candidate
    if path_exists_ci(candidate):
        stage = getattr(job, "stage", None) or str(round(time.time() * 100))
        candidate = f"{path}_{stage}"
        counter = 2
        while path_exists_ci(candidate):
            candidate = f"{path}_{stage}_{counter}"
            counter += 1
        logging.info(f"Output directory \"{path}\" already exists; using \"{candidate}\".")
    make_dir(candidate)
    return candidate


def relocate_dir_contents(old_dir, new_dir):
    """Move what is already in ``old_dir`` (e.g. poster.png) to ``new_dir``.

    ``old_dir`` is removed only when it ends up empty; nothing is deleted.
    """
    if not old_dir or not os.path.isdir(old_dir) or os.path.normpath(old_dir) == os.path.normpath(new_dir):
        return
    make_dir(new_dir)
    for name in os.listdir(old_dir):
        src = os.path.join(old_dir, name)
        dst = os.path.join(new_dir, name)
        if path_exists_ci(dst):
            logging.info(f"Leaving {src}: {dst} already exists.")
            continue
        try:
            shutil.move(src, dst)
        except (OSError, shutil.Error) as error:
            logging.warning(f"Could not move {src} to {new_dir}: {error}")
    try:
        os.rmdir(old_dir)
        logging.info(f"Removed empty folder {old_dir}")
    except OSError:
        logging.info(f"Kept {old_dir} (not empty)")


def _calculate_filename_similarity(expected_base, actual_base):
    """
    Calculate similarity score between two filenames.

    :param str expected_base: Expected filename without extension
    :param str actual_base: Actual filename without extension
    :return int: Similarity score
    """
    score = 0
    min_len = min(len(expected_base), len(actual_base))

    # Count matching characters from the start
    for i in range(min_len):
        if expected_base[i] == actual_base[i]:
            score += 1
        else:
            break

    # Count matching characters from the end
    for i in range(1, min_len + 1):
        if expected_base[-i] == actual_base[-i]:
            score += 1
        else:
            break

    # Bonus for similar length
    length_diff = abs(len(expected_base) - len(actual_base))
    if length_diff <= 2:  # Within 2 characters difference
        score += (3 - length_diff) * 2

    return score


def find_matching_file(expected_file):
    """
    Find a file that matches the expected filename, handling minor naming discrepancies.
    This is particularly useful for MKV files transcoded by HandBrake where the output
    filename may differ slightly from what's stored in the database.

    :param str expected_file: The full path to the expected file
    :return str: The actual file path if found, or the original expected_file if no match
    """
    if os.path.isfile(expected_file):
        return expected_file

    directory = os.path.dirname(expected_file)
    expected_filename = os.path.basename(expected_file)

    if not os.path.isdir(directory):
        return expected_file

    expected_base, expected_ext = os.path.splitext(expected_filename)

    # Get candidate files with same extension
    try:
        files_in_dir = [f for f in os.listdir(directory) if os.path.isfile(os.path.join(directory, f))]
    except OSError:
        return expected_file

    candidate_files = []
    for file in files_in_dir:
        base, ext = os.path.splitext(file)
        if ext.lower() == expected_ext.lower():
            candidate_files.append((file, base))

    if not candidate_files:
        return expected_file

    # Find best match
    best_match = None
    best_score = 0

    for file, base in candidate_files:
        score = _calculate_filename_similarity(expected_base, base)
        if score > best_score:
            best_score = score
            best_match = file

    # Use match if similar enough (at least 80% of expected length matched)
    min_score = len(expected_base) * 0.8
    if best_match and best_score >= min_score:
        actual_file = os.path.join(directory, best_match)
        if actual_file != expected_file:
            logging.info(f"Found similar file '{best_match}' for expected '{expected_filename}' (score: {best_score})")
        return actual_file

    return expected_file


def move_files_main(old_file, new_file, base_path):
    """
    The base function for moving files with logging\n
    :param str old_file: The file to be moved - must include full path
    :param str new_file: Final destination of file - must include full path
    :param str base_path: The base path of the new file - used for logging
    :return bool: True only if the file was moved
    """
    if path_exists_ci(new_file):
        logging.warning(f"File: {new_file} already exists (names are compared without case).  Not moving.")
        return False
    # Try to find the file, handling minor naming discrepancies
    actual_old_file = find_matching_file(old_file)
    if not os.path.isfile(actual_old_file):
        logging.error(f"Unable to move '{actual_old_file}' to '{base_path}' - source file not found")
        return False
    try:
        shutil.move(actual_old_file, new_file)
    except Exception as error:
        logging.error(f"Unable to move '{actual_old_file}' to '{base_path}' - Error: {error}")
        return False
    return True


def move_movie_poster(final_directory, hb_out_path):
    """move movie poster\n
    ---------\n
    DEPRECIATED - Arm already builds the final path so moving is no longer needed"""
    src_poster = os.path.join(hb_out_path, "poster.png")
    dst_poster = os.path.join(final_directory, "poster.png")
    if os.path.isfile(src_poster):
        if not os.path.isfile(dst_poster):
            try:
                shutil.move(src_poster, dst_poster)
            except Exception as poster_error:
                logging.error(f"Unable to move poster.png to '{final_directory}' - Error: {poster_error}")
        else:
            logging.info("File: poster.png already exists.  Not moving.")


def scan_emby():
    """Trigger a media scan on Emby"""

    if cfg.arm_config["EMBY_REFRESH"]:
        logging.info("Sending Emby library scan request")
        url = f"http://{cfg.arm_config['EMBY_SERVER']}:{cfg.arm_config['EMBY_PORT']}/Library/Refresh?api_key={cfg.arm_config['EMBY_API_KEY']}"  # noqa: E501
        try:
            req = requests.post(url)
            if req.status_code > 299:
                req.raise_for_status()
            logging.info("Emby Library Scan request successful")
        except requests.exceptions.HTTPError:
            logging.error(f"Emby Library Scan request failed with status code: {req.status_code}")
    else:
        logging.info("EMBY_REFRESH config parameter is false.  Skipping emby scan.")


def delete_raw_files(dir_list, job=None):
    """
    Delete the raw folders from arm after job has finished
    :param list dir_list: Python list containing strings of the folders to be deleted
    :param job: when given and a file of this job could not be moved, nothing is
        deleted (DELRAWFILES is overridden for this job)
    """
    if not cfg.arm_config["DELRAWFILES"]:
        return
    if job is not None and job_has_move_problems(job):
        logging.warning(
            "Not deleting raw/transcode folders: some files were not moved to the "
            f"completed folder ({'; '.join(job._arm_move_problems)})."
        )
        return
    for raw_folder in dir_list:
        if not raw_folder or not os.path.isdir(str(raw_folder)):
            continue
        try:
            logging.info(f"Removing raw path - {raw_folder}")
            shutil.rmtree(raw_folder)
        except UnboundLocalError as error:
            logging.debug(f"No raw files found to delete in {raw_folder}- {error}")
        except OSError as error:
            logging.debug(f"No raw files found to delete in {raw_folder} - {error}")
        except TypeError as error:
            logging.debug(f"No raw files found to delete in {raw_folder} - {error}")


#  ############## End of post processing functions


def make_dir(path: str, exist_ok: bool = True) -> bool:
    """
    Make a directory\n
    :param path: Path to directory
    :param exist_ok: If ``True``, simply returns ``False`` in case the
        directory exists. If ``False``, raises a ``RipperException`` in that case.
    :return: ``True`` if the directory was created, ``False`` if it already existed
    :raises: ``RipperException``
    """
    try:
        os.makedirs(path)
        logging.debug(f"Created directory: {path}")
        return True
    except FileExistsError as err:
        if exist_ok:
            return False
        else:
            raise RipperException(f"Folder exists: {path}") from err
    except OSError as err:
        raise RipperException(f"Could not create folder: {path}") from err


def find_file(filename, search_path):
    """
    Check to see if file exists by searching a directory recursively\n
    :param filename: filename to look for
    :param search_path: path to search recursively
    :return bool:
    """
    for dirpath, dirnames, filenames in os.walk(search_path):
        if filename in filenames:
            return True
    return False


def find_largest_file(files, mkv_out_path):
    """
    Step through given dir and return the largest file name\n
    :param files: dir in os.listdir() format
    :param mkv_out_path: RAW_PATH
    :return: largest file name
    """
    largest_file_name = ""
    for file in files:
        # initialize largest_file_name
        if largest_file_name == "":
            largest_file_name = file
        temp_path_f = os.path.join(mkv_out_path, file)
        temp_path_largest = os.path.join(mkv_out_path, largest_file_name)
        if os.stat(temp_path_f).st_size > os.stat(temp_path_largest).st_size:
            largest_file_name = file
    return largest_file_name


def _abcde_conf_values():
    try:
        from arm.ui.settings.abcde_utils import parse_abcde_values
        values, _ = parse_abcde_values(getattr(cfg, "abcde_config", "") or "")
        return values or {}
    except Exception as error:  # noqa: BLE001
        logging.debug(f"Could not read abcde.conf values: {error}")
        return {}


def abcde_output_dir():
    """Folder abcde writes ripped CDs into, from abcde.conf."""
    path = (_abcde_conf_values().get("OUTPUTDIR") or "").strip()
    return os.path.expanduser(path) if path else ""


def _is_abcde_workdir(path):
    """True for abcde session folders like abcde.a00a3c0a (CDDB disc id)."""
    name = Path(path).name
    if not name.startswith("abcde."):
        return False
    suffix = name[6:]
    return bool(suffix) and all(char in "0123456789abcdefABCDEF" for char in suffix)


def abcde_work_roots():
    """Folders abcde may create its abcde.<discid> session folder in.

    abcde uses WAVOUTPUTDIR, which defaults to the working directory of the
    process that started it (OUTPUTDIR is only read later from abcde.conf).
    """
    roots = []
    values = _abcde_conf_values()
    candidates = [
        values.get("WAVOUTPUTDIR"),
        values.get("OUTPUTDIR"),
        os.getcwd(),
        str(Path.home()),
        os.environ.get("TMPDIR") or "/tmp",
    ]
    for item in candidates:
        if not item:
            continue
        try:
            path = Path(os.path.expanduser(str(item).strip().strip('"').strip("'")))
        except (TypeError, ValueError, RuntimeError):
            continue
        if path not in roots:
            roots.append(path)
    return roots


def abcde_work_dirs(base=None):
    """Temporary abcde session folders in the abcde work roots (or ``base``)."""
    roots = [Path(base)] if base is not None else abcde_work_roots()
    found = []
    for root in roots:
        try:
            entries = list(root.iterdir())
        except OSError:
            continue
        for path in entries:
            try:
                if path.is_dir() and _is_abcde_workdir(path):
                    found.append(path)
            except OSError:
                continue
    return found


def _normal_disc_id(value):
    text = str(value or "").strip().lower()
    if len(text) == 8 and all(char in "0123456789abcdef" for char in text):
        return text
    return None


def abcde_disc_ids(devpath):
    """CDDB (freedb) disc ids abcde may compute for the disc in ``devpath``.

    abcde names its session folder and looks up local CDDB files by this id.
    libdiscid and cd-discid normally agree; both are returned (deduplicated)
    so a mixed-mode disc where they differ is still covered.
    """
    ids = []
    if not devpath:
        return ids
    try:
        from discid import read as read_disc
        disc = read_disc(devpath)
        disc_id = _normal_disc_id(getattr(disc, "freedb_id", None))
        if disc_id:
            ids.append(disc_id)
    except Exception as error:  # noqa: BLE001
        logging.debug(f"libdiscid could not read {devpath}: {error}")
    try:
        result = subprocess.run(
            ["cd-discid", str(devpath)],
            capture_output=True, text=True, timeout=60, check=False,
        )
        if result.returncode == 0 and result.stdout:
            disc_id = _normal_disc_id(result.stdout.split()[0])
            if disc_id and disc_id not in ids:
                ids.append(disc_id)
    except (OSError, subprocess.SubprocessError, IndexError) as error:
        logging.debug(f"cd-discid could not read {devpath}: {error}")
    return ids


def _path_in_process_cmd(path, cmdline):
    text = " ".join(cmdline or [])
    return str(path) in text


def abcde_workdir_in_use(path):
    """True when a running process still has this abcde session folder open."""
    target = str(path)
    for proc in psutil.process_iter(["cmdline"]):
        try:
            if _path_in_process_cmd(target, proc.info.get("cmdline")):
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return False


def stop_stray_abcde(devpath):
    """Kill abcde/cdparanoia left on this drive after an abandoned job."""
    if not devpath:
        return 0
    markers = (str(devpath), os.path.basename(str(devpath)))
    killed = 0
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (proc.info.get("name") or "").lower()
            cmd = " ".join(proc.info.get("cmdline") or [])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if name not in ("abcde", "cdparanoia") and "abcde" not in cmd and "cdparanoia" not in cmd:
            continue
        if not any(marker and marker in cmd for marker in markers):
            continue
        try:
            proc.kill()
            killed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if killed:
        logging.info("Stopped %s leftover abcde/cdparanoia process(es) on %s", killed, devpath)
    return killed


def clear_abcde_work_dirs(base=None, disc_ids=None, job=None):
    """Delete the leftover abcde.<discid> session folder(s) for one disc.

    abcde resumes an existing abcde.<discid> folder and skips the tracks it
    already has, so a folder left by an abandoned rip of the same disc makes
    the next rip start at track N. Only the folder(s) of this disc are
    removed: other discs' sessions (possibly another drive's live rip) are
    left alone. Without a disc id nothing is removed.

    :param base: only look in this folder (tests); default: abcde work roots
    :param disc_ids: CDDB disc ids of the disc
    :param job: read the disc ids from ``job.devpath`` when disc_ids is None
    :return: list of removed folders
    """
    if disc_ids is None and job is not None:
        disc_ids = abcde_disc_ids(getattr(job, "devpath", None))
    wanted = {f"abcde.{disc_id}" for disc_id in (_normal_disc_id(d) for d in (disc_ids or [])) if disc_id}
    if not wanted:
        logging.debug("No disc id known; leaving abcde session folders alone.")
        return []
    removed = []
    for path in abcde_work_dirs(base):
        if path.name.lower() not in wanted:
            continue
        if abcde_workdir_in_use(path):
            logging.info("Leaving in-use abcde session %s", path)
            continue
        try:
            shutil.rmtree(path)
            removed.append(str(path))
        except OSError as error:
            logging.warning("Could not remove abcde session %s: %s", path, error)
    if removed:
        logging.info("Removed leftover abcde session(s): %s", ", ".join(removed))
    return removed


def clear_job_abcde_work_dirs(job):
    """Stop a stray abcde for ``job``'s drive and delete this disc's abcde session.

    Meant for the UI's abandon action (the disc should still be in the drive
    so its disc id can be read). Never raises.
    """
    if job is None:
        return []
    try:
        stop_stray_abcde(getattr(job, "devpath", None))
        return clear_abcde_work_dirs(job=job)
    except Exception as error:  # noqa: BLE001
        logging.warning(f"Could not clean abcde session for job {getattr(job, 'job_id', '?')}: {error}")
        return []


def promote_album_cover(output_dir, max_age_seconds=7200):
    """Copy a freshly ripped abcde cover.jpg next to the tracks.

    abcde leaves cover art in albumart_backup/ after embedalbumart. Media
    servers look for cover.jpg beside the files.
    """
    if not output_dir or not os.path.isdir(output_dir):
        return 0
    copied = 0
    cutoff = time.time() - max_age_seconds
    output_dir = os.path.abspath(output_dir)
    for dirpath, dirnames, filenames in os.walk(output_dir):
        rel = os.path.relpath(dirpath, output_dir)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        if depth > 4:
            dirnames[:] = []
            continue
        if os.path.basename(dirpath) != "albumart_backup":
            continue
        cover_name = next(
            (name for name in ("cover.jpg", "cover.jpeg", "cover.png") if name in filenames),
            None,
        )
        if not cover_name:
            continue
        src = os.path.join(dirpath, cover_name)
        try:
            if os.path.getmtime(src) < cutoff:
                continue
        except OSError:
            continue
        dest = os.path.join(os.path.dirname(dirpath), cover_name)
        if os.path.isfile(dest):
            continue
        try:
            shutil.copy2(src, dest)
        except OSError as error:
            logging.debug(f"Could not copy album cover to {dest}: {error}")
            continue
        logging.info(f"Copied album cover to {dest}")
        copied += 1
    return copied


def album_dtitle(artist, album):
    """Display title and parseable ``Artist / Album`` string for abcde."""
    artist_clean = clean_for_filename(artist) or "Unknown Artist"
    album_clean = clean_for_filename(album) or "Unknown Album"
    display = clean_for_filename(f"{artist} {album}".strip()) or album_clean
    return display, f"{artist_clean}{DTITLE_SEP}{album_clean}"


def split_dtitle(value):
    """Split an ``Artist / Album`` string. Empty artist if the separator is missing."""
    text = str(value or "").strip()
    if DTITLE_SEP not in text:
        return "", text
    artist, album = text.split(DTITLE_SEP, 1)
    return artist.strip(), album.strip()


def _is_placeholder_name(value):
    from arm.ripper.music_brainz import is_placeholder_title
    return is_placeholder_title(value)


def _release_artist_album(job, mbid):
    try:
        from arm.ripper.music_brainz import is_release_mbid, release_details_for_ui
        if not is_release_mbid(mbid):
            return None
        details = release_details_for_ui(
            mbid, getattr(job, "arm_version", None) or "unknown"
        ) or {}
    except Exception as error:  # noqa: BLE001
        logging.debug("Could not split album names from MusicBrainz release: %s", error)
        return None
    artist = clean_for_filename(details.get("artist") or "", fallback="")
    album = clean_for_filename(details.get("album") or "", fallback="")
    if artist and album:
        return artist, album
    return None


def _music_pair(job):
    """(artist, album) ARM knows for this CD, manual pick first, or None."""
    title_auto = getattr(job, "title_auto", None)
    manual = getattr(job, "title_manual", None)
    if manual:
        artist, album = split_dtitle(manual)
        if artist and album:
            return artist, album
        # The UI stores the pick as "Artist Album"; title_auto holds the split
        # form when the pick was applied with apply_release.
        artist, album = split_dtitle(title_auto)
        if artist and album and clean_for_filename(f"{artist} {album}") == clean_for_filename(manual):
            return artist, album
        pair = _release_artist_album(job, getattr(job, "crc_id", None))
        if pair:
            return pair
        logging.warning("Manual music title %r could not be split into artist and album.", manual)
        return None
    for raw in (title_auto, getattr(job, "title", None)):
        artist, album = split_dtitle(raw)
        if artist and album:
            return artist, album
    return _release_artist_album(job, getattr(job, "crc_id", None))


def music_identity(job):
    """(artist, album) only when ARM really identified the CD (or the user picked it).

    Returns None for "not identified", "Unknown Artist" and other placeholders,
    so abcde does its own lookup instead of being handed made-up names.
    """
    if job is None:
        return None
    if not (getattr(job, "hasnicetitle", False) or getattr(job, "title_manual", None)):
        return None
    pair = _music_pair(job)
    if not pair:
        return None
    artist, album = pair
    if _is_placeholder_name(artist) or _is_placeholder_name(album):
        return None
    return artist, album


def music_artist_album(job):
    """Artist and album abcde should write, matching the Home card when we have them.

    A manual pick (title_manual / a manually applied release) wins over the
    automatic identification.
    """
    pair = _music_pair(job)
    if pair:
        return pair
    title = str(getattr(job, "title_manual", None) or getattr(job, "title", None) or "").strip()
    return "Unknown Artist", title or "Unknown Album"


def _job_audio_tracks(job):
    tracks = getattr(job, "tracks", None)
    if tracks is None:
        return []
    if callable(getattr(tracks, "all", None)):
        tracks = tracks.all()
    try:
        items = list(tracks)
    except TypeError:
        return []

    def _num(track):
        try:
            return int(str(getattr(track, "track_number", "") or 0))
        except (TypeError, ValueError):
            return 0

    return sorted(items, key=_num)


def _tracks_by_number(tracks):
    """Track number -> track; a later row for the same number wins."""
    by_number = {}
    for position, track in enumerate(tracks, start=1):
        try:
            number = int(str(getattr(track, "track_number", "") or 0))
        except (TypeError, ValueError):
            number = 0
        by_number[number or position] = track
    return by_number


def _cddb_text(value):
    text = str(value or "").replace("\r", " ").replace("\n", " ").replace("\x00", "")
    # abcde splits DTITLE/TTITLE on " / " (artist / title); keep names whole.
    return text.replace(DTITLE_SEP, " - ").strip()


def build_abcde_cddb(job, freedb_id, track_count=None, identity=None):
    """xmcd file abcde can use instead of a second MusicBrainz query."""
    artist, album = identity or music_artist_album(job)
    tracks = _job_audio_tracks(job)
    by_number = _tracks_by_number(tracks)
    try:
        count = int(track_count or job.no_of_titles or len(by_number) or 1)
    except (TypeError, ValueError):
        count = max(len(by_number), 1)
    lines = [
        "# xmcd",
        "#",
        f"DISCID={freedb_id}",
        f"DTITLE={_cddb_text(artist)}{DTITLE_SEP}{_cddb_text(album)}",
        f"DYEAR={_cddb_text(getattr(job, 'year', None) or '')}",
        "DGENRE=",
    ]
    for index in range(count):
        title = f"Track {index + 1}"
        track = by_number.get(index + 1)
        if track is not None:
            title = getattr(track, "filename", None) or getattr(track, "orig_filename", None) or title
        lines.append(f"TTITLE{index}={_cddb_text(title) or f'Track {index + 1}'}")
    lines.extend(["EXTD=", "PLAYORDER="])
    return "\n".join(lines) + "\n"


def prepare_abcde_names(job, abcfile, disc_ids=None):
    """Point abcde at ARM's album names so a busy MusicBrainz lookup cannot rename the rip.

    Only done when ARM really identified the CD (or the user picked a
    release). Otherwise abcde runs with the user's abcde.conf and does its own
    lookup. The local CDDB file is named after the CDDB disc id abcde
    computes (cd-discid / libdiscid freedb id).
    :return: (abcde config to use, temporary folder to delete afterwards or None)
    """
    identity = music_identity(job)
    if not identity:
        logging.info("ARM has no confirmed album for this CD; abcde will look it up itself.")
        return abcfile, None
    if disc_ids is None:
        disc_ids = abcde_disc_ids(getattr(job, "devpath", None))
    disc_ids = [d for d in (_normal_disc_id(item) for item in (disc_ids or [])) if d]
    if not disc_ids:
        logging.warning("Could not read the CD's disc id; abcde will look the album up itself.")
        return abcfile, None
    track_count = None
    try:
        from discid import read as read_disc
        track_count = getattr(read_disc(job.devpath), "last_track_num", None)
    except Exception as error:  # noqa: BLE001
        logging.debug("Could not read the track count for abcde file names: %s", error)
    work = tempfile.mkdtemp(prefix="arm-abcde-cddb-")
    for disc_id in dict.fromkeys(disc_ids):
        with open(os.path.join(work, disc_id), "w", encoding="utf-8") as handle:
            handle.write(build_abcde_cddb(job, disc_id, track_count, identity=identity))
    conf_path = os.path.join(work, "abcde.conf")
    with open(conf_path, "w", encoding="utf-8") as handle:
        if abcfile and os.path.isfile(abcfile):
            handle.write(f". {shlex.quote(abcfile)}\n")
        handle.write("CDDBUSELOCAL=y\nCDDBLOCALRECURSIVE=y\n")
        handle.write(f"CDDBLOCALDIR={shlex.quote(work)}\n")
    artist, album = identity
    logging.info("abcde will use ARM album names: %s / %s (disc id %s)", artist, album, ", ".join(disc_ids))
    return conf_path, work


def abcde_rip_command(devpath, abcfile=None):
    """Build the unattended abcde command (argument list, no shell).

    ``-N`` never waits for a prompt.
    """
    cmd = ["abcde", "-N", "-d", str(devpath)]
    if abcfile and os.path.isfile(abcfile):
        cmd += ["-c", str(abcfile)]
    return cmd


def rip_music(job, logfile):
    """
    Rip music CD using abcde config\n
    :param job: job object
    :param logfile: location of logfile\n
    :return: Bool on success or fail
    """

    abcfile = cfg.arm_config["ABCDE_CONFIG_FILE"]
    cddb_dir = None
    if job.disctype == "music":
        logging.info("Disc identified as music")
        # Abandoned rips leave abcde.<discid>; abcde resumes that session and
        # skips tracks it already grabbed. Stop any stray abcde on this drive
        # and remove this disc's session folder so the rip starts at track 1.
        stop_stray_abcde(job.devpath)
        disc_ids = abcde_disc_ids(job.devpath)
        clear_abcde_work_dirs(disc_ids=disc_ids)
        abcfile, cddb_dir = prepare_abcde_names(
            job, abcfile if abcfile and os.path.isfile(abcfile) else None, disc_ids=disc_ids
        )
        cmd = abcde_rip_command(job.devpath, abcfile)
        log_target = os.path.join(job.config.LOGPATH, os.path.basename(str(logfile)))

        logging.debug(f"Sending command: {cmd}")
        args = {"status": JobState.AUDIO_RIPPING.value}
        database_updater(args, job)

        try:
            # TODO check output and confirm all tracks ripped; find "Finished\.$"
            with open(log_target, "a", encoding="utf-8") as log_handle:
                subprocess.run(cmd, stdout=log_handle, stderr=subprocess.STDOUT, check=True)
            logging.info("abcde call successful")
            promote_album_cover(abcde_output_dir())
            return True
        except (subprocess.CalledProcessError, OSError) as ab_error:
            code = getattr(ab_error, "returncode", None)
            err = f"Call to abcde failed with code: {code} ({ab_error})"
            args = {"status": JobState.FAILURE.value, "errors": err}
            database_updater(args, job)
            logging.error(err)
        finally:
            if cddb_dir:
                shutil.rmtree(cddb_dir, ignore_errors=True)
    return False


def data_rip_command(devpath, out_file, extra_parameters=""):
    """dd argument list for a data disc; DATA_RIP_PARAMETERS is split like a shell would."""
    cmd = ["dd", f"if={devpath}", f"of={out_file}"]
    try:
        cmd += shlex.split(str(extra_parameters or ""))
    except ValueError as error:
        logging.warning(f"Ignoring unparsable DATA_RIP_PARAMETERS ({error})")
    return cmd


def rip_data(job):
    """
    Rip data disc using dd\n
    :param job: Current job
    :return: True/False for success/fail
    """
    success = False
    if job.label == "" or job.label is None:
        job.label = "data-disc"
    # get filesystem in order
    # Same names as before; only path separators are neutralised.
    safe_label = str(job.label).replace("/", "-").replace("\x00", "") or "data-disc"
    raw_path = os.path.join(job.config.RAW_PATH, safe_label)
    final_path = os.path.join(job.config.COMPLETED_PATH, convert_job_type(job.video_type))
    final_file_name = safe_label

    if (make_dir(raw_path)) is False:
        random_time = str(round(time.time() * 100))
        raw_path = os.path.join(job.config.RAW_PATH, safe_label + "_" + random_time)
        final_file_name = f"{safe_label}_{random_time}"
        make_dir(raw_path, False)

    final_path = os.path.join(final_path, final_file_name)
    incomplete_filename = os.path.join(raw_path, safe_label + ".part")
    make_dir(final_path)
    logging.info(f"Ripping data disc to: {incomplete_filename}")
    # Added from pull 366
    cmd = data_rip_command(job.devpath, incomplete_filename, cfg.arm_config["DATA_RIP_PARAMETERS"])
    log_target = os.path.join(job.config.LOGPATH, os.path.basename(str(job.logfile)))
    logging.debug(f"Sending command: {cmd}")
    moved = False
    try:
        with open(log_target, "a", encoding="utf-8") as log_handle:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=log_handle, check=True)
        full_final_file = os.path.join(final_path, f"{safe_label}.iso")
        logging.info(f"Moving data-disc from '{incomplete_filename}' to '{full_final_file}'")
        moved = move_files_main(incomplete_filename, full_final_file, final_path)
        if moved:
            logging.info("Data rip call successful")
            success = True
        else:
            err = f"Data rip finished but the image could not be moved to {full_final_file}; kept {incomplete_filename}"
            logging.error(err)
            database_updater({"errors": err}, job)
    except (subprocess.CalledProcessError, OSError) as dd_error:
        err = f"Data rip failed with code: {getattr(dd_error, 'returncode', None)}({dd_error})"
        logging.error(err)
        try:
            os.unlink(incomplete_filename)
        except OSError:
            pass
        args = {"status": JobState.FAILURE.value, "errors": err}
        database_updater(args, job)
        moved = True  # nothing worth keeping in raw_path
    if moved:
        try:
            logging.info(f"Trying to remove raw_path: '{raw_path}'")
            shutil.rmtree(raw_path)
        except OSError as error:
            logging.error(f"Error: {error.filename} - {error.strerror}.")
    return success


def set_permissions(directory_to_traverse):
    """

    :param directory_to_traverse: directory to fix permissions
    :return: False if fails
    """
    if not cfg.arm_config['SET_MEDIA_PERMISSIONS']:
        return False
    try:
        corrected_chmod_value = int(str(cfg.arm_config["CHMOD_VALUE"]), 8)
        logging.info(f"Setting permissions to: {cfg.arm_config['CHMOD_VALUE']} on: {directory_to_traverse}")
        os.chmod(directory_to_traverse, corrected_chmod_value)

        for dirpath, l_directories, l_files in os.walk(directory_to_traverse):
            for cur_dir in l_directories:
                logging.debug(f"Setting path: {cur_dir} to permissions value: {cfg.arm_config['CHMOD_VALUE']}")
                os.chmod(os.path.join(dirpath, cur_dir), corrected_chmod_value)

            for cur_file in l_files:
                logging.debug(f"Setting file: {cur_file} to permissions value: {cfg.arm_config['CHMOD_VALUE']}")
                os.chmod(os.path.join(dirpath, cur_file), corrected_chmod_value)

        logging.info("Permissions set successfully: True")
    except Exception as error:
        logging.error(f"Permissions setting failed as: {error}")
    return True


def try_add_default_user():
    """
    Added to fix missmatch from the armui and armripper\n
    This will try to add a default user for the armui
    with the details\n
    Username: admin\n
    Password: password\n
    :return: None
    """
    try:
        username = "admin"
        pass1 = "password".encode('utf-8')
        hashed = bcrypt.gensalt(12)
        database_adder(User(email=username, password=bcrypt.hashpw(pass1, hashed), hashed=hashed))
        logging.warning("Created default admin user (admin/password). Change this password immediately.")
        perm_file = Path(PurePath(cfg.arm_config['INSTALLPATH'], "installed"))
        write_permission_file = open(perm_file, "w")
        write_permission_file.write("boop!")
        write_permission_file.close()
    except Exception as error:
        #  notify("", str(error), str(error))
        logging.error(error)


def put_track(job, t_no, seconds, aspect, fps, mainfeature, source, filename="",
              chapters=0, filesize=0):
    """
    Put data into a track instance.\n
    Having this here saves importing the models file everywhere\n

    :param job: instance of job class
    :param str t_no: track number
    :param int seconds: length of track in seconds
    :param str aspect: aspect ratio (ie '16:9')
    :param str fps: frames per second:str (-not a float-)
    :param bool mainfeature: If the file is identified as the mainfeature
    :param str source: Source of information (HandBrake, MakeMKV, abcde)
    :param str filename: filename of track
    :param int chapters: number of chapters in track
    :param int filesize: size of track in bytes
    """

    logging.debug(
        f"Track #{int(t_no):02} Length: {seconds: >4} fps: {float(fps):2.3f} "
        f"aspect: {aspect: >4} Mainfeature: {mainfeature} Source: {source} "
        f"Chapters: {chapters} Filesize: {filesize}")

    job_track = Track(
        job_id=job.job_id,
        track_number=t_no,
        length=seconds,
        aspect_ratio=aspect,
        fps=fps,
        main_feature=mainfeature,
        source=source,
        basename=job.title,
        filename=filename,
        chapters=chapters,
        filesize=filesize
    )
    job_track.ripped = track_meets_minlength(job, seconds, source)
    database_adder(job_track)


def track_meets_minlength(job, seconds, source=""):
    """True if this track is long enough to keep, or is a music-CD track."""
    if str(source).upper() == "ABCDE":
        return True
    raw = None
    try:
        if getattr(job, "config", None) is not None:
            raw = job.config.MINLENGTH
    except AttributeError:
        raw = None
    if raw is None:
        raw = cfg.arm_config.get("MINLENGTH", 0)
    try:
        minlength = int(raw)
    except (TypeError, ValueError):
        minlength = 0
    return seconds > minlength


def arm_setup(arm_log: Logger) -> None:
    """
    Setup arm - Create all the directories we need for arm to run
    check that folders are writeable, and the db file is writeable
    """
    arm_directories = (
        cfg.arm_config['RAW_PATH'],
        cfg.arm_config['TRANSCODE_PATH'],
        cfg.arm_config['COMPLETED_PATH'],
        cfg.arm_config['LOGPATH'],
        os.path.join(cfg.arm_config['LOGPATH'], "progress"),
    )
    # Check if DB file is writeable
    if not os.access(cfg.arm_config['DBFILE'], os.W_OK):
        arm_log.critical(f"Can't write to database file: {cfg.arm_config['DBFILE']}")
    from arm.config.path_health import ensure_writable_dir

    # Check directories for read/write permission -> create if they don't exist
    for folder in arm_directories:
        try:
            ensure_writable_dir(folder, arm_log)
        except OSError as err:
            arm_log.critical(f"Can't use folder: {folder} ({err})")
            raise
        if not os.access(folder, os.R_OK):
            arm_log.error(f"Can't read from folder: {folder}")
        if not os.access(folder, os.W_OK):
            arm_log.critical(f"Can't write to folder: {folder}")


def database_updater(args, job, wait_time=90):
    """
    Try to update our db for x seconds and handle it nicely if we can't
    If args isn't a dict assume we are wanting a rollback\n

    :param args: This needs to be a Dict with the key being the job.method
    you want to change and the value being
    the new value.
    :param job: This is the job object
    :param int wait_time: Number of times to try(1 sec sleep between try)
    :return: True if the commit succeeded
    :raises RipperException: if SQLite stays locked for wait_time seconds
    :raises RuntimeError: for non-lock database errors
    """
    if not isinstance(args, dict):
        db.session.rollback()
        return False
    # Loop through our args and try to set any of our job variables
    for (key, value) in args.items():
        setattr(job, key, value)
        logging.debug(f"ID:{job.job_id} {key}={value}:{type(value)}")

    for i in range(wait_time):  # give up after the users wait period in seconds
        try:
            db.session.commit()
            logging.debug("successfully written to the database")
            return True
        except Exception as error:
            if "locked" in str(error):
                time.sleep(1)
                logging.debug(f"database is locked - try {i}/{wait_time}")
            else:
                logging.debug(f"Error: {error}")
                db.session.rollback()
                raise RuntimeError(str(error)) from error
    logging.error(f"database is locked after {wait_time}s; update was not committed")
    db.session.rollback()
    raise RipperException(f"database is locked after {wait_time}s; update was not committed")


def delete_job_tracks(job):
    """Remove every track row of ``job`` (before storing a different release's tracks)."""
    for i in range(90):
        try:
            Track.query.filter_by(job_id=job.job_id).delete(synchronize_session=False)
            db.session.commit()
            return True
        except Exception as error:  # noqa: BLE001
            db.session.rollback()
            if "locked" in str(error):
                time.sleep(1)
                logging.debug(f"database is locked - try {i}/90")
                continue
            raise RuntimeError(str(error)) from error
    raise RipperException("database is locked after 90s; tracks were not removed")


def database_adder(obj_class):
    """
    Adds model item to db\n
    Used to stop database locked error\n
    :param obj_class: Job/Config/Track/ etc
    :return: True if success
    :raises RipperException: if SQLite stays locked for 90 seconds
    :raises RuntimeError: for non-lock database errors
    """
    for i in range(90):  # give up after the users wait period in seconds
        try:
            logging.debug(f"Trying to add {type(obj_class).__name__}")
            db.session.add(obj_class)
            db.session.commit()
            logging.debug(f"successfully written {type(obj_class).__name__} to the database")
            return True
        except Exception as error:
            if "locked" in str(error):
                time.sleep(1)
                logging.debug(f"database is locked - try {i}/90")
            else:
                logging.error(f"Error: {error}")
                db.session.rollback()
                raise RuntimeError(str(error)) from error
    logging.error(f"database is locked after 90s; {type(obj_class).__name__} was not added")
    db.session.rollback()
    raise RipperException(f"database is locked after 90s; {type(obj_class).__name__} was not added")


def job_process_alive(job):
    """True when the ripper process that owns ``job`` is still running.

    A PID alone is not enough: after a crash or container restart the PID can
    belong to an unrelated process. The process must have been created no
    later than the job started (or match the stored psutil hash).
    """
    pid = getattr(job, "pid", None)
    if not pid:
        return False
    try:
        proc = psutil.Process(int(pid))
        if proc.status() == psutil.STATUS_ZOMBIE:
            return False
        create_time = proc.create_time()
    except (psutil.NoSuchProcess, ValueError, TypeError):
        return False
    except psutil.AccessDenied:
        # Exists but we cannot inspect it; assume it is the job.
        return True
    stored_hash = getattr(job, "pid_hash", None)
    if stored_hash is not None:
        try:
            if hash(proc) == stored_hash:
                return True
        except Exception:  # noqa: BLE001
            pass
    start_time = getattr(job, "start_time", None)
    if start_time is None:
        # No start time to compare: trust the hash when there is one.
        return stored_hash is None
    try:
        started = start_time.timestamp()
    except (AttributeError, OverflowError, OSError, ValueError):
        return stored_hash is None
    # The ripper creates the job a few seconds after it starts; a process
    # created after the job started is a different process that reused the PID.
    return create_time <= started + 5


def _commit_or_rollback():
    try:
        db.session.commit()
        return True
    except Exception as error:  # noqa: BLE001
        logging.error(f"Database commit failed: {error}")
        try:
            db.session.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False


def release_job_drive(job):
    """Detach ``job`` from any drive that still lists it as current. Never raises."""
    if job is None or getattr(job, "job_id", None) is None:
        return False
    for attempt in range(1, 6):
        try:
            drives = SystemDrives.query.filter_by(job_id_current=job.job_id).all()
            if not drives:
                return True
            for drive in drives:
                drive.release_current_job()
            db.session.commit()
            return True
        except Exception as error:  # noqa: BLE001
            logging.error(f"Could not release drive for job {job.job_id} (try {attempt}/5): {error}")
            try:
                db.session.rollback()
            except Exception:  # noqa: BLE001
                pass
            time.sleep(min(attempt, 3))
    try:
        from sqlalchemy import text
        with db.engine.begin() as conn:
            conn.execute(
                text("UPDATE system_drives SET job_id_previous = job_id_current, job_id_current = NULL "
                     "WHERE job_id_current = :job_id"),
                {"job_id": job.job_id},
            )
        return True
    except Exception as error:  # noqa: BLE001
        logging.critical(f"Drive for job {job.job_id} could not be released: {error}")
        return False


def fail_dead_job(job, reason="The ARM process for this job is no longer running"):
    """Mark a job whose process died as failed and free its drive. Never raises."""
    logging.warning(f"Job #{job.job_id} (PID {job.pid}) is not running any more: marking it failed.")
    finalize_job(job, JobState.FAILURE.value, errors=reason, eject=False)


def clean_old_jobs():
    """
    Check for running jobs - Update failed jobs that are no longer running\n
    :return: None
    """
    active_jobs = db.session.query(Job).filter(Job.status.notin_(['fail', 'success'])).all()
    # Clean up abandoned jobs
    for job in active_jobs:
        if job_process_alive(job):
            logging.info(f"Job #{job.job_id} with PID {job.pid} is currently running.")
            continue
        logging.info(f"Job #{job.job_id} with PID {job.pid} has been abandoned."
                     f"Updating job status to fail.")
        fail_dead_job(job, "ARM process ended unexpectedly (abandoned job)")


def finalize_job(job, status, errors=None, eject=True):
    """Give ``job`` its final status, stop time and length, and release its drive.

    Each part is retried on its own and failures are logged instead of
    raised, so a job never stays "active" and its drive is always released.
    Falls back to a direct SQL update if the ORM session cannot commit.
    """
    if job is None:
        return False
    job_id = getattr(job, "job_id", None)
    if eject:
        try:
            job.eject()
        except Exception as error:  # noqa: BLE001
            logging.error(f"Eject failed while finishing job {job_id}: {error}")
    stop_time = datetime.datetime.now()
    start_time = None
    try:
        start_time = job.start_time
    except Exception:  # noqa: BLE001
        pass
    if start_time:
        job_length = stop_time - start_time
        minutes, seconds = divmod(job_length.seconds + job_length.days * 86400, 60)
        hours, minutes = divmod(minutes, 60)
        length = f'{hours:d}:{minutes:02d}:{seconds:02d}'
    else:
        length = "0:00:00"
    values = {"status": status, "stop_time": stop_time, "job_length": length}
    if errors:
        values["errors"] = format_job_errors(errors)
    saved = False
    for attempt in range(1, 6):
        try:
            for key, value in values.items():
                setattr(job, key, value)
            db.session.commit()
            saved = True
            break
        except Exception as error:  # noqa: BLE001
            logging.error(f"Could not save final status of job {job_id} (try {attempt}/5): {error}")
            try:
                db.session.rollback()
            except Exception:  # noqa: BLE001
                pass
            time.sleep(min(attempt, 3))
    if not saved and job_id is not None:
        try:
            from sqlalchemy import text
            sets = ", ".join(f"{key} = :{key}" for key in values)
            with db.engine.begin() as conn:
                conn.execute(text(f"UPDATE job SET {sets} WHERE job_id = :job_id"),
                             {**values, "job_id": job_id})
            saved = True
            logging.warning(f"Saved final status of job {job_id} with a direct update.")
        except Exception as error:  # noqa: BLE001
            logging.critical(f"Final status of job {job_id} could not be saved: {error}")
    release_job_drive(job)
    return saved


def check_ip():
    """
        Check if user has set an ip in the config file
        if not gets the most likely ip
        arguments:
        none
        return: the ip of the host or 127.0.0.1
    """
    if cfg.arm_config['WEBSERVER_IP'] != 'x.x.x.x':
        return cfg.arm_config['WEBSERVER_IP']
    # autodetect host IP address
    ip_list = []
    for interface in interfaces():
        inet_links = ifaddresses(interface).get(AF_INET, [])
        for link in inet_links:
            ip_address = link['addr']
            if ip_address != '127.0.0.1' and not ip_address.startswith('172'):
                ip_list.append(ip_address)
    if len(ip_list) > 0:
        return ip_list[0]
    return '127.0.0.1'


def duplicate_run_check(dev_path):
    """
    Kills this run if another run was triggered recently on the same device\n
    Some drives will trigger the udev twice causing 1 disc insert to add 2 jobs\n
    this stops that issue.

    A job that has already ejected and is only transcoding does not hold the
    drive, so a new disc may start. A job whose process is gone (crash,
    container restart) is marked failed and its drive released instead of
    blocking the drive forever.
    :return: None
    """
    # Log running jobs by job status
    running_jobs = (
        db.session.query(Job)
        .filter(
            ~Job.finished,
            Job.devpath == dev_path,
        )
        .all()
    )
    for job in running_jobs:
        logging.info(f"Device {dev_path}: Job ({job.job_id}) status '{job.status}'")
        # Catch a second udev fire before the first job is associated with the drive.
        if job_holds_drive(job) and job.start_time and job.run_time < 180:
            if not job_process_alive(job):
                fail_dead_job(job)
                continue
            logging.critical(f"Job ({job.job_id}) still holds {dev_path}.")
            raise RipperException(f"Job already running on {dev_path}")
    # check for running jobs by associated drive.
    drive = SystemDrives.query.filter_by(mount=dev_path).first()
    if drive is None or not drive.processing:
        return  # unknown or idle drive is safe to start another run.
    job = drive.job_current
    if not job_holds_drive(job):
        logging.info(
            f"Drive {dev_path} has job ({job.job_id}) in '{job.status}', "
            "but ripping is finished; allowing a new job."
        )
        return
    if not job_process_alive(job):
        fail_dead_job(job)
        return
    logging.critical(f'Drive {dev_path} has an active Job ({job.job_id}): {job.status}.')
    if job.start_time:
        job_time = ceil(job.run_time // 60)
        logging.info(f"Job was started {job_time}min ago.")
    raise RipperException(f"Job already running on {dev_path}")


def save_disc_poster(final_directory, job):
    """
     Use FFMPeg to convert Large Poster if enabled in config
    :param final_directory: folder to put the poster in
    :param job: Current Job
    :return: None
    """
    if job.disctype == "dvd" and cfg.arm_config["RIP_POSTER"]:
        arm_subprocess(["mount", str(job.devpath)])
        poster = os.path.join(str(final_directory), "poster.png")
        for name, kind in (("J00___5L.MP2", "NTSC"), ("J00___6L.MP2", "PAL")):
            source = os.path.join(str(job.mountpoint), "JACKET_P", name)
            if os.path.isfile(source):
                logging.info(f"Converting {kind} Poster Image")
                arm_subprocess(["ffmpeg", "-i", source, poster])
                break
        arm_subprocess(["umount", str(job.devpath)])


def check_for_dupe_folder(have_dupes, hb_out_path, job):
    """
    Check if the folder already exists
     if it exists lets make a new one using random numbers
    :param have_dupes: is this title in the local arm database
    :param hb_out_path: path to HandBrake out
    :param job: Current job
    :return: Final media directory path
    """
    if path_exists_ci(hb_out_path) and os.path.isdir(hb_out_path) and dir_is_empty(hb_out_path):
        logging.info(f"Output directory \"{hb_out_path}\" exists but is empty (left by an earlier "
                     "job); using it.")
        return hb_out_path
    if path_exists_ci(hb_out_path) or make_dir(hb_out_path) is False:
        logging.info(f"Output directory \"{hb_out_path}\" already exists.")
        # Only begin ripping if we are allowed to make duplicates
        # Or the successful rip of the disc is not found in our database
        logging.debug(f"Value of ALLOW_DUPLICATES: {cfg.arm_config['ALLOW_DUPLICATES']}")
        logging.debug(f"Value of have_dupes: {have_dupes}")
        if cfg.arm_config["ALLOW_DUPLICATES"] or not have_dupes:
            hb_out_path = unique_output_dir(hb_out_path, job)
        else:
            # We aren't allowed to rip dupes, notify and exit
            logging.info("Duplicate rips are disabled.")
            notify(job, "Already Ripped",
                   f"{notify_name(job)} was ripped before. "
                   "Turn on Allow Duplicate Rips in Settings to rip it again.")
            raise notified_exception("Duplicate rips are disabled")
    logging.info(f"Final Output directory \"{hb_out_path}\"")
    return hb_out_path


def job_dupe_check(job):
    """
    function for checking the database to look for jobs that have completed
    successfully with the same label
    :param job: The job obj, so we can use the crc/title etc.
    :return: True/False, dict/None
    """
    logging.debug(f"Trying to find jobs with matching Label={job.label}")
    if job.label is None:
        logging.info("Disc title 'None' not searched in database")
        return False
    if job.disctype == "music" and _is_placeholder_name(job.label):
        logging.info(f"Disc label '{job.label}' is a placeholder; not copying metadata from another rip")
        return False
    if job.disctype in (None, "unknown"):
        logging.info("Disc type is unknown; skipping previous-rip metadata copy")
        return False
    else:
        # Same label can exist on a CD and a Blu-ray; only reuse metadata
        # from a successful job of the same disc type.
        previous_rips = Job.query.filter_by(
            label=job.label,
            status=JobState.SUCCESS.value,
            disctype=job.disctype,
        )
        results = {}
        i = 0
        for j in previous_rips:
            # logging.debug(f"job obj= {j.get_d()}")
            job_dict = j.get_d().items()
            results[i] = {}
            for key, value in iter(job_dict):
                results[i][str(key)] = str(value)
            i += 1

    # logging.debug(f"previous rips = {results}")
    if results:
        logging.debug(f"we have {len(results)} jobs")
        # Check if results too large (over 1), skip if too many
        if len(results) == 1:
            # This might need some tweaks to because of title/year manual
            title = results[0]['title'] if results[0]['title'] else job.label
            year = results[0]['year'] if results[0]['year'] != "" else ""
            poster_url = results[0]['poster_url'] if results[0]['poster_url'] != "" else None
            hasnicetitle = (str(results[0]['hasnicetitle']).lower() == 'true')
            video_type = results[0]['video_type'] if results[0]['hasnicetitle'] != "" else "unknown"
            active_rip = {
                "title": title, "year": year, "poster_url": poster_url, "hasnicetitle": hasnicetitle,
                "video_type": video_type}
            database_updater(active_rip, job)
            return True
        else:
            logging.debug(f"Skipping - There are too many results [{len(results)}]")
            return False
    else:
        logging.info("We have no previous rips/jobs matching this label")
        return False


def check_for_wait(job):
    """
    Wait for a manual title pick before anything is ripped.\n\n
    With MANUAL_WAIT on, every job (video and music) pauses here for
    MANUAL_WAIT_TIME seconds unless a title was already picked. Nothing
    creates output folders or starts MakeMKV/HandBrake/abcde before this
    returns.
    :param job: Current Job
    :return: None
    """
    if not should_wait_for_manual(job):
        if getattr(job.config, "MANUAL_WAIT", False) and getattr(job, "title_manual", None):
            logging.info("Title was already picked manually; skipping manual wait.")
        return
    wait_time = _manual_wait_seconds(job)
    logging.info(f"Waiting {wait_time} seconds for manual override.")
    database_updater({"status": JobState.MANUAL_WAIT_STARTED.value}, job)
    sleep_time = 0
    while sleep_time < wait_time:
        time.sleep(5)
        sleep_time += 5
        try:
            db.session.refresh(job)
        except Exception as error:  # noqa: BLE001
            logging.debug(f"Could not refresh job during manual wait: {error}")
            continue
        if job.title_manual:
            logging.info("Manual override found.  Overriding auto identification values.")
            job.updated = True
            job.hasnicetitle = True
            database_updater({"hasnicetitle": True, "updated": True}, job)
            break
    database_updater({"status": JobState.IDLE.value}, job)


def get_drive_mode(devpath: str) -> str:
    """
    Retrieve the drive mode for a specified device path.

    This function queries the database for a drive associated with the provided
    device path (`devpath`). If a drive is found, it returns the drive's mode;
    otherwise, it defaults to 'auto'.

    Parameters:
        devpath (str): The device path used to identify the drive in the database.

    Returns:
        str: The drive mode associated with the specified device path if found;
             otherwise, returns 'auto'.
    """
    drive = SystemDrives.query.filter_by(mount=devpath).first()
    if drive:
        mode = drive.drive_mode
    else:
        mode = 'auto'
    return mode
