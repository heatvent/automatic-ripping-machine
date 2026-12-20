""" Rip a DVD or Blu-ray: MakeMKV (lossless) -> subtitle trim -> library folder.

ARM keeps the lossless MKV as the final file; there is no transcode step.
"""
import sys
import os
import logging
from importlib.util import find_spec
from pathlib import Path

# If the arm module can't be found, add the folder this file is in to PYTHONPATH
# This is a bad workaround for non-existent packaging
if find_spec("arm") is None:
    sys.path.append(str(Path(__file__).parents[2]))

import arm.config.config as cfg  # noqa E402
from arm.ripper import utils, makemkv, mkv_trim  # noqa E402
from arm.ui import db, constants  # noqa E402
from arm.models.job import JobState  # noqa E402


def rip_visual_media(have_dupes, job, logfile, protection):
    """
    Rip a DVD or Blu-ray (movie or series) with MakeMKV and file it in the library.
    \n
    :param have_dupes: Does this disc already exist in the database
    :param job: Current job
    :param logfile: Current logfile (unused; kept for the caller)
    :param protection: Does the disc have 99 track protection (unused; MakeMKV handles it)
    :return: None
    """
    # Fix the sub-folder type - (movie|tv|unknown)
    type_sub_folder = utils.convert_job_type(job.video_type)
    # Fix the job title - Title (Year) | Title
    job_title = utils.fix_job_title(job)
    final_directory = os.path.join(utils.completed_dir(job.config, job.video_type), job_title)
    # If duplicate rips are disabled this might stop the run
    final_directory = utils.check_for_dupe_folder(have_dupes, final_directory, job)
    utils.database_updater({'path': final_directory}, job)

    logging.info("************* Ripping disc with MakeMKV *************")
    job.status = JobState.VIDEO_RIPPING.value
    db.session.commit()
    try:
        rip_path = makemkv.makemkv(job)
    except Exception as mkv_error:  # noqa: E722
        raise utils.RipperException("Error while running MakeMKV") from mkv_error

    if job.config.NOTIFY_RIP:
        utils.notify(job, constants.NOTIFY_DISC_RIPPED, f"{utils.notify_name(job)} is ripped. Finishing up.")
    logging.info("************* Ripping with MakeMKV completed *************")
    # The disc is on disk now; free the tray before the trim and the move.
    logging.info("MakeMKV finished; ejecting disc so the drive can accept the next job.")
    job.eject()
    utils.database_updater({"status": JobState.FINISHING.value}, job)
    # Keep only the wanted subtitles (MakeMKV keeps every one in the language)
    mkv_trim.trim_folder(rip_path, cfg.arm_config)

    # A title fixed in the UI while the disc was ripping applies now
    try:
        db.session.refresh(job)
    except Exception as error:  # noqa: BLE001
        logging.debug(f"Could not refresh the job before filing it: {error}")
    logging.debug(f"Job title status: [{job.title_manual}]")
    if job.title_manual:
        new_type_folder = utils.convert_job_type(job.video_type)
        new_title = utils.fix_job_title(job)
        if (new_type_folder, new_title) == (type_sub_folder, job_title):
            logging.info("Manual title gives the same folder name; keeping the output folder.")
        else:
            # Never delete the old folder: move what is in it and remove it
            # only when empty. The new name gets the same duplicate check.
            new_directory = utils.unique_output_dir(
                os.path.join(utils.completed_dir(job.config, job.video_type), new_title), job
            )
            utils.relocate_dir_contents(final_directory, new_directory)
            final_directory = new_directory
            utils.database_updater({'path': final_directory}, job)

    # Move to final folder
    move_files_post(rip_path, job)
    # Remove the rip folder (kept when any file could not be moved)
    utils.delete_raw_files([rip_path], job=job)
    # report errors if any
    notify_exit(job)
    logging.info("************* ARM processing complete *************")


def notify_exit(job):
    """
    Notify that ARM finished\n
    Includes any errors
    :param job: current job
    :return: None
    """
    if job.config.NOTIFY_TRANSCODE:
        from arm.config.makemkv_select import real_job_errors
        problems = real_job_errors(utils.format_job_errors(job.errors))
        if problems:
            errlist = problems
            utils.notify(job, constants.NOTIFY_RIP_ERRORS,
                         f"{utils.notify_name(job)} finished with problems. "
                         "Check the job on the Home page.")
            logging.info(f"Finished with errors: {errlist}")
        else:
            utils.notify(job, constants.NOTIFY_RIP_COMPLETE,
                         f"{utils.notify_name(job)} is ready in your library.")


def move_files_post(rip_path, job):
    """
    Move the ripped files into the library\n
    if series move all to 1 folder\n
    a movie with several files: the biggest is the main title (file_movie_tracks)\n
    :param rip_path: folder MakeMKV ripped to
    :param job: current job
    :return: None
    """
    tracks = job.tracks.filter_by(ripped=True)  # .order_by(job.tracks.length.desc())
    if job.video_type == "series":
        for track in tracks:
            utils.move_files(rip_path, track.filename, job, False)
    else:
        for track in tracks:
            if tracks.count() == 1:
                utils.move_files(rip_path, track.filename, job, True)
            else:
                # MakeMKV names do not say which is the main title: the biggest file is
                file_movie_tracks(os.listdir(rip_path), job, rip_path)
                break


def file_movie_tracks(files, job, raw_path):
    """
    Only ran if job is a movie - find the largest file use it as mainfeature\n
    Move everything else to extras folder\n
    If mainfeature is enabled skip moving everything but the main file\n
    :param files: os.listdir(RAW_PATH)
    :param job: Current job
    :param raw_path: RAW_PATH of ripped mkv files (mkvoutpath)
    :return: None
    """
    logging.debug(f"Videotype: {job.video_type}")
    # if video_type is movie, then move the biggest title to media_dir
    # move the rest of the files to the extras' folder
    # find largest filesize
    logging.debug("Finding largest file")
    largest_file_name = utils.find_largest_file(files, raw_path)
    # largest_file_name should be the largest file
    logging.debug(f"Largest file is: {largest_file_name}")
    temp_path = os.path.join(raw_path, largest_file_name)
    if os.stat(temp_path).st_size <= 1:  # sanity check for filesize
        logging.info(f"{raw_path} is empty or very small size. - Folder size: {os.stat(temp_path).st_size}")
    for file in files:
        # move main into main folder
        # move others into extras folder
        if file == largest_file_name:
            # largest movie
            utils.move_files(raw_path, file, job, True)
        else:
            # If mainfeature is enabled - skip to the next file
            if job.config.MAINFEATURE:
                logging.info(f"MAINFEATURE IS {job.config.MAINFEATURE} - Skipping move of {file}")
                continue
            # Other/extras
            if str(job.config.EXTRAS_SUB).lower() != "none":
                utils.move_files(raw_path, file, job, False)
            else:
                logging.info(f"Not moving extra: \"{file}\" - Sub folder is not set or named incorrectly")
