"""Plain status words for Home and History.

Movie and TV discs: MakeMKV (lossless) then the library.
Audio CDs: MusicBrainz then abcde into the music folder.
"""

_STATUS_FALLBACK = {
    "success": "Completed",
    "fail": "Failed",
    "waiting_manual": "Waiting for Title",
    "waiting_playlist": "Pick Title",
    "active": "Starting",
    "ripping": "Ripping",
    "finishing": "Finishing",
    "waiting": "Waiting",
    "info": "Reading Disc",
    # Old jobs from before transcoding was removed
    "transcoding": "Transcoding",
    "waiting_transcode": "Waiting to Transcode",
}


def job_workflow_status(job):
    """Status label for Home/History, in plain words."""
    if job is None:
        return ""
    status = str(getattr(job, "status", "") or "").lower()
    disc = str(getattr(job, "disctype", "") or "").lower()
    video = str(getattr(job, "video_type", "") or "").lower()
    is_music = disc == "music" or video == "music"
    if is_music:
        if status in ("info", "active"):
            return "Identifying"
        if status == "ripping":
            return "Ripping"
    # Plain words on Home/History; the tool names (MakeMKV, abcde) are in the log.
    if status == "info":
        return "Identifying"
    if status == "ripping":
        return "Ripping"
    mapped = _STATUS_FALLBACK.get(status)
    if mapped:
        return mapped
    if not status:
        return ""
    return status.replace("_", " ").title()


# Every disc goes through the same five steps; Home shows which one a job is on.
STEPS = ("Reading Disc", "Pick Title", "Ripping", "Finishing", "Done")
MUSIC_STEPS = ("Reading Disc", "Pick Album", "Ripping", "Finishing", "Done")

_STATUS_STEP = {
    "active": 1,
    "info": 1,
    "waiting": 1,
    "waiting_manual": 2,
    "waiting_playlist": 2,
    "ripping": 3,
    "finishing": 4,
    # Old jobs from before transcoding was removed
    "transcoding": 4,
    "waiting_transcode": 4,
    "success": 5,
}


def job_steps(job):
    """Step names for this job (audio CDs pick an album, not a title)."""
    disc = str(getattr(job, "disctype", "") or "").lower()
    video = str(getattr(job, "video_type", "") or "").lower()
    return MUSIC_STEPS if "music" in (disc, video) else STEPS


def job_step(job):
    """Current step number 1-5, or 0 for a failed or unknown job."""
    if job is None:
        return 0
    status = str(getattr(job, "status", "") or "").lower()
    return _STATUS_STEP.get(status, 0)
