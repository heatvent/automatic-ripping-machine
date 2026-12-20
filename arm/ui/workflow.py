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
