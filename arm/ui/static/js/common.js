/*jshint multistr: true */
/*jshint esversion: 6 */
/*global $:false, jQuery:false */
/* jshint node: true */
/* jshint strict: false */

/* Job-card HTML and History helpers shared by Home and the job list. */
const MODEL_ID = "#exampleModal";
const DB_SUCCESS_BTN_ID = "#save-get-success";
const DB_FAIL_BTN_ID = "#save-get-failed";
const MSG_1_ID = "#message1 .alert-heading";
const SEARCH_BOX_ID = "#searchquery";
const MODAL_TITLE = ".modal-title";
const CARD_DECK = ".card-deck";
const SUCCESS_CLASS = "alert-success";
const MODAL_FOOTER = ".modal-footer";

function jobConfig(job) {
    if (job && job.config && typeof job.config === "object") {
        return job.config;
    }
    return {};
}

function getRipperName(job, idsplit) {
    let ripperName;
    if (job.ripper) {
        ripperName = job.ripper;
    } else {
        if (idsplit[0] === "0") {
            ripperName = "Local";
        } else {
            ripperName = "";
        }
    }
    return ripperName;
}

function addJobItem(job, authenticated) {
    // Local server or remote
    const idsplit = String(job.job_id).split("_");
    const jobHref = (idsplit[1] === undefined)
        ? `/jobdetail?job_id=${encodeURIComponent(job.job_id)}`
        : `${safeUrl(job.server_url, "")}/jobdetail?job_id=${encodeURIComponent(idsplit[1])}`;
    const cardId = escapeHtml(job.job_id);
    let x = `<div class="col-md-4" id="jobId${cardId}"><div class="card m-3 mx-auto">`;
    x += `<div class="card-header row no-gutters justify-content-center"><strong id="jobId${cardId}_header">${escapeHtml(titleManual(job))}</strong></div>`;
    x += `<div class="job-card-body">`;
    x += `<div class="job-card-poster"><a href="${escapeHtml(jobHref)}">${posterCheck(job)}</a></div>`;
    x += buildMiddleSection(job);
    x += buildRightSection(job, idsplit, authenticated);
    x += playlistPickerHtml(job, idsplit);
    x += jobErrorsHtml(job, jobHref);
    x += "</div></div></div>";
    return x;
}

function escapeHtml(text) {
    return String(text == null ? "" : text)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

/* Escape text, keeping line breaks (stage text uses "\n"; older rows used <br>). */
function escapeMultiline(text) {
    return escapeHtml(text)
        .replace(/&lt;br\s*\/?&gt;/gi, "<br>")
        .replace(/\r?\n/g, "<br>");
}

/* Only http(s) URLs and same-site paths; anything else becomes the fallback. */
function safeUrl(url, fallback) {
    const text = String(url == null ? "" : url).trim();
    if (/^https?:\/\//i.test(text) || (text.charAt(0) === "/" && text.charAt(1) !== "/")) {
        return text;
    }
    return fallback;
}

function jobErrorsText(job) {
    return job && job.errors && job.errors !== "None" ? String(job.errors) : "";
}

/* Warning box on a Home card: at most two lines, then a link to the full text. */
function jobErrorsHtml(job, jobHref) {
    const errors = jobErrorsText(job);
    const hidden = errors ? "" : " hidden";
    const jid = escapeHtml(job.job_id);
    const link = jobHref
        ? `<a class="d-block small mt-1" href="${escapeHtml(jobHref)}">See Job Details</a>` : "";
    return `<div class="job-card-warning alert alert-warning mb-0"${hidden} id="jobId${jid}_errors" role="status">` +
        `<span id="jobId${jid}_errors_text" style="display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;">${escapeHtml(errors)}</span>${link}</div>`;
}

/* Line under the card's progress bar: "Speed: 85 fps (Average 92 fps)". */
function fpsText(job) {
    const cur = Number(job.cur_fps);
    const avg = Number(job.avg_fps);
    if (!(cur > 0)) {
        return "";
    }
    const average = avg > 0 ? ` (Average ${Math.round(avg)} fps)` : "";
    return `${Math.round(cur)} fps${average}`;
}

function hasText(value) {
    return value !== undefined && value !== null && String(value).trim() !== "" &&
        !["none", "null", "unknown"].includes(String(value).trim().toLowerCase());
}

/* True when the card shows a progress bar (ripping, transcoding, or an audio CD in progress). */
function progressBarShown(job) {
    const rippingBar = job.status === "ripping" && hasText(job.progress);
    const transcodeBar = (job.status === "transcoding" || job.status === "waiting_transcode") && hasText(job.progress);
    const musicBar = job.disctype === "music" && hasText(job.stage);
    return Boolean(rippingBar || transcodeBar || musicBar);
}

function transcodingCheck(job) {
    let x = "";
    const transcodeBar = job.status === "transcoding" || job.status === "waiting_transcode";
    if (progressBarShown(job)) {
        const jid = escapeHtml(job.job_id);
        const pct = Number(job.progress_round) || 0;
        const stage = hasText(job.stage) ? escapeMultiline(job.stage) : "";
        x += `<div id="jobId${jid}_stage"${stage ? "" : " hidden"}>${stage}</div>`;
        x += `<div id="jobId${jid}_progress" >`;
        x += `<div class="progress">
                <div class="progress-bar progress-bar-striped progress-bar-animated" role="progressbar"
                aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"
                style="width: ${pct}%;">
                    <small class="justify-content-center d-flex position-absolute w-100">
                        ${escapeHtml(job.progress)}%
                    </small>
                </div>
              </div></div>`;
        const eta = hasText(job.eta) ? escapeHtml(job.eta) : "";
        x += `<div id="jobId${jid}_eta"${eta ? "" : " hidden"}>${eta}</div>`;
        if (transcodeBar) {
            const speed = fpsText(job);
            x += `<div id="jobId${jid}_speed"${speed ? "" : " hidden"}><strong>Speed: </strong>${escapeHtml(speed)}</div>`;
        }
    }
    // Date and time follow Settings (Date Format and Clock Format); the server formats them.
    if (job.start_display) {
        x += `<div><strong>Started: </strong>${escapeHtml(job.start_display)}</div>`;
    }
    if (hasText(job.job_length)) {
        x += `<div><strong>Duration: </strong>${escapeHtml(job.job_length)}</div>`;
    }
    return x;
}

function isMusicJob(job) {
    return job.disctype === "music" || job.video_type === "Music";
}

const DISC_LABELS = {
    dvd: "DVD",
    bluray: "Blu-ray",
    bluray4k: "4K Blu-ray",
    music: "Audio CD",
    data: "Data Disc",
};
const VIDEO_TYPE_LABELS = {movie: "Movie", series: "Series"};

/* "Movie", "Series", "Audio CD"; the disc type when the video type isn't known yet. */
function jobTypeLabel(job) {
    if (isMusicJob(job)) {
        return "Audio CD";
    }
    const video = VIDEO_TYPE_LABELS[String(job.video_type || "").toLowerCase()];
    if (video) {
        return video;
    }
    return DISC_LABELS[String(job.disctype || "").toLowerCase()] || "";
}

function hasPosterUrl(job) {
    return Boolean(job.poster_url) &&
        job.poster_url !== "None" &&
        job.poster_url !== "N/A" &&
        job.poster_url !== "null";
}

function albumCoverFallback(job) {
    const crc = String((job && job.crc_id) || "");
    if (isMusicJob(job) && (crc.match(/-/g) || []).length === 4) {
        return `https://coverartarchive.org/release/${encodeURIComponent(crc)}/front-500`;
    }
    return "";
}

function jobPosterSrc(job) {
    if (hasPosterUrl(job) && safeUrl(job.poster_url, "")) {
        return safeUrl(job.poster_url, "");
    }
    const cover = albumCoverFallback(job);
    if (cover) {
        return cover;
    }
    if (isMusicJob(job)) {
        return "/static/img/music.png";
    }
    return "/static/img/none.png";
}

function jobCoverClass(job, extraClass) {
    const classes = ["job-cover"];
    if (extraClass) {
        classes.push(extraClass);
    }
    if (isMusicJob(job)) {
        classes.push("job-cover-music");
    }
    return classes.join(" ");
}

function jobCoverHtml(job, extraClass, imgAttrs) {
    const id = imgAttrs && imgAttrs.id ? ` id="${escapeHtml(imgAttrs.id)}"` : "";
    const placeholder = isMusicJob(job) ? "/static/img/music.png" : "/static/img/none.png";
    const onerror = ` onerror="this.onerror=null;this.src='${placeholder}'"`;
    return `<span class="${escapeHtml(jobCoverClass(job, extraClass))}"><img${id} src="${escapeHtml(jobPosterSrc(job))}" alt="" loading="lazy"${onerror}></span>`;
}

function musicCheck(job, idsplit) {
    let x = "";
    if (!isMusicJob(job)) {
        const jid = encodeURIComponent(idsplit[1]);
        x = `<a href="titlesearch?job_id=${jid}" class="btn btn-sm btn-primary">Title Search</a>
             <a href="customTitle?job_id=${jid}" class="btn btn-sm btn-primary">Custom Title</a>
             <a href="changeparams?config_id=${jid}" class="btn btn-sm btn-primary">Edit Rip Settings</a>`;
    }
    return x;
}

function posterCheck(job) {
    return jobCoverHtml(job, "job-cover-lg", {id: `jobId${job.job_id}_poster_url`});
}

const STATUS_LABELS = {
    success: "Completed",
    fail: "Failed",
    waiting_manual: "Waiting for Title",
    waiting_playlist: "Pick Title",
    active: "Starting",
    ripping: "Ripping",
    waiting: "Waiting",
    info: "Reading Disc",
    transcoding: "Transcoding",
    waiting_transcode: "Waiting to Transcode",
    yes: "Yes",
    no: "No",
};

function statusLabel(status, job) {
    if (job && job.tool_status) {
        return job.tool_status;
    }
    const raw = String(status == null ? "" : status);
    const key = raw.toLowerCase();
    const disc = String((job && (job.disctype || job.video_type)) || "").toLowerCase();
    const isMusic = disc === "music";
    if (isMusic && (key === "info" || key === "active")) {
        return "Identifying";
    }
    if (isMusic && key === "ripping") {
        return "Ripping";
    }
    if (key === "info") {
        return "Identifying";
    }
    if (key === "ripping") {
        return "Ripping";
    }
    if (key === "transcoding") {
        return "Transcoding";
    }
    if (key === "waiting_transcode") {
        return "Waiting to Transcode";
    }
    const mapped = STATUS_LABELS[key];
    if (mapped) {
        return mapped;
    }
    return raw.replace(/_/g, " ").replace(/\b\w/g, function (ch) {
        return ch.toUpperCase();
    });
}

function statusClass(status) {
    return "status-badge status-" + String(status || "").toLowerCase().replace(/\s+/g, "-");
}

function statusBadgeHtml(id, status, job) {
    const label = statusLabel(status, job);
    const raw = String(status == null ? "" : status);
    return `<span id="${escapeHtml(id)}" class="${escapeHtml(statusClass(status))}" title="${escapeHtml(label)}" data-status="${escapeHtml(raw)}">${escapeHtml(label)}</span>`;
}

function titleManual(job) {
    const raw = (job.title_manual && job.title_manual !== "None") ? job.title_manual : job.title;
    const title = (raw && raw !== "None" && raw !== "null") ? raw : "Unknown Title";
    const year = (job.year && job.year !== "None" && job.year !== "0000") ? job.year : "";
    return year ? `${title} (${year})` : `${title}`;
}

/* Same as the job page: GB with one decimal from 1 GB, else whole MB or KB. */
function formatBytes(n) {
    const value = Number(n) || 0;
    if (value <= 0) {
        return "";
    }
    if (value >= Math.pow(1024, 3)) {
        return `${(value / Math.pow(1024, 3)).toLocaleString("en-US", {minimumFractionDigits: 1, maximumFractionDigits: 1})} GB`;
    }
    if (value >= Math.pow(1024, 2)) {
        return `${Math.round(value / Math.pow(1024, 2)).toLocaleString("en-US")} MB`;
    }
    return `${Math.max(1, Math.round(value / 1024)).toLocaleString("en-US")} KB`;
}

/* Runtime in minutes as h:mm:ss, like the title lengths. */
function minutesToHms(minutes) {
    const total = Math.round(Number(minutes) || 0);
    return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}:00`;
}

/* Title picks that couldn't be saved: job id -> time of the failure. */
const pickErrors = {};

function pickCountdownText(deadline, title) {
    const left = Math.max(0, Math.round(deadline - Date.now() / 1000));
    const minutes = Math.floor(left / 60);
    const seconds = String(left % 60).padStart(2, "0");
    const what = title ? `Title ${title}` : "the suggested title";
    return left > 0 ? `Ripping ${what} in ${minutes}:${seconds} unless you pick another.`
        : `Ripping ${what} now…`;
}

setInterval(function () {
    document.querySelectorAll(".playlist-countdown").forEach(function (el) {
        el.textContent = pickCountdownText(Number(el.dataset.deadline) || 0, el.dataset.title || "");
    });
}, 1000);

function playlistPickerHtml(job, idsplit) {
    if (job.status !== "waiting_playlist") {
        return "";
    }
    const picks = Array.isArray(job.playlist_picks) ? job.playlist_picks : [];
    const jobId = escapeHtml(idsplit[1]);
    let rows = picks.map(function (pick) {
        const notes = [];
        if (pick.suggested) {
            notes.push("Suggested");
        }
        if (pick.runtime_match) {
            notes.push("Matches Official Runtime");
        }
        const noteLine = notes.length
            ? `<span class="playlist-suggested d-block">${escapeHtml(notes.join(" · "))}</span>` : "";
        const track = escapeHtml(pick.track_number);
        const chapters = Number(pick.chapters) || 0;
        const parts = [`Title ${track}`];
        if (pick.length_hms) {
            parts.push(escapeHtml(pick.length_hms));
        }
        if (chapters > 0) {
            parts.push(`${chapters.toLocaleString("en-US")} ${chapters === 1 ? "Chapter" : "Chapters"}`);
        }
        const size = formatBytes(pick.filesize);
        if (size) {
            parts.push(escapeHtml(size));
        }
        return `<button type="button" class="btn btn-sm btn-primary playlist-pick" data-job="${jobId}" data-track="${track}">
            <span class="d-block">${parts.join(" · ")}</span>${noteLine}
        </button>`;
    }).join("");
    if (!rows) {
        rows = `<button type="button" class="btn btn-sm btn-primary playlist-pick" data-job="${jobId}" data-track="suggested">Use Suggested Title</button>`;
    }
    const versions = job.playlist_reason === "versions";
    const runtimeNote = (versions && Number(job.official_runtime) > 0)
        ? `<div class="playlist-runtime">Official Runtime: ${escapeHtml(minutesToHms(job.official_runtime))}</div>` : "";
    const label = versions
        ? "This disc has more than one version of the movie (for example theatrical and extended). Pick a title, or the suggested title is ripped when the timer runs out."
        : "This disc repeats the movie playlist. Pick a title, or the suggested title is ripped when the timer runs out.";
    const failedAt = pickErrors[String(idsplit[1])] || 0;
    const pickError = (failedAt && Date.now() - failedAt < 15000)
        ? `<div class="playlist-pick-error text-danger small" role="alert">Couldn't Save Your Pick. Try Again.</div>` : "";
    const allLabel = versions ? "Rip All of These Titles" : "Rip All Similar Titles";
    const suggestedPick = picks.find(function (pick) { return pick.suggested; });
    const deadline = Number(job.pick_deadline) || 0;
    const countdown = deadline > 0
        ? `<div class="playlist-countdown" data-deadline="${deadline}" data-title="${escapeHtml(suggestedPick ? suggestedPick.track_number : "")}">${escapeHtml(pickCountdownText(deadline, suggestedPick ? suggestedPick.track_number : ""))}</div>`
        : "";
    return `<div class="playlist-picker" id="jobId${escapeHtml(job.job_id)}_playlist">
        <div class="playlist-picker-label">${escapeHtml(label)}</div>
        ${runtimeNote}
        ${countdown}
        ${pickError}
        <div class="btn-group-vertical job-actions playlist-picks">${rows}
            <button type="button" class="btn btn-sm btn-secondary playlist-pick" data-job="${jobId}" data-track="all">${allLabel}</button>
        </div>
    </div>`;
}

function buildMiddleSection(job) {
    let x;
    x = "<div class=\"job-card-details\"><div class=\"card-body px-1 py-1\">";
    const jid = escapeHtml(job.job_id);
    x += `<div id="jobId${jid}_video_type"><strong>Type: </strong>${escapeHtml(jobTypeLabel(job))}</div>`;
    const drive = hasText(job.drive_name) ? escapeHtml(job.drive_name) : "";
    x += `<div id="jobId${jid}_drive"${drive ? "" : " hidden"}><strong>Drive: </strong>${drive}</div>`;
    x += `<div><strong>Status: </strong>${statusBadgeHtml("jobId" + job.job_id + "_status", job.status, job)}</div>`;
    x += `<div id="jobId${jid}_progress_section">${transcodingCheck(job)}</div></div></div>`;
    return x;
}

function onHomeJobList() {
    return Boolean(document.getElementById("joblist"));
}

function buildRightSection(job, idsplit, authenticated) {
    let x;
    if (idsplit[1] === undefined) {
        idsplit[0] = "0";
        idsplit[1] = job.job_id;
    }
    x = "<div class=\"job-card-side\">";
    x += `<div class="card-body px-2 py-1">`;
    const onHome = onHomeJobList();
    const showActions = onHome ? authenticated === true : true;
    if (showActions) {
        const hideRemote = onHome && idsplit[0] !== "0" ? "style=\"display: none;\"" : "";
        const jidAttr = escapeHtml(idsplit[1]);
        const jidUrl = encodeURIComponent(idsplit[1]);
        const logUrl = `logs?logfile=${encodeURIComponent(job.logfile || "")}&mode=full`;
        x += `<div class="btn-group-vertical job-actions" role="group" aria-label="buttons" ${hideRemote}>`;
        if (onHome) {
            x += `<button type="button" class="btn btn-sm btn-primary" data-toggle="modal" data-target="#exampleModal" data-type="abandon" data-jobid="${jidAttr}"
              data-href="json?job=${jidUrl}&amp;mode=abandon">Abandon Job</button>
              <a href="${logUrl}" class="btn btn-sm btn-primary">View Log</a>`;
            if (typeof isMusicJob === "function" && isMusicJob(job)) {
                x += `<a href="titlesearch?job_id=${jidUrl}" class="btn btn-sm btn-primary">Title Search</a>
              <a href="customTitle?job_id=${jidUrl}" class="btn btn-sm btn-primary">Custom Title</a>`;
            }
        } else {
            x += `<button type="button" class="btn btn-sm btn-primary" data-toggle="modal" data-target="#exampleModal" data-type="delete" data-jobid="${jidAttr}"
              data-href="json?job=${jidUrl}&amp;mode=delete">Delete Job</button>
              <a href="${logUrl}" class="btn btn-sm btn-primary">View Log</a>`;
        }
        x += `</div>`;
    }
    x += `</div></div>`;
    return x;
}


const ABANDON_TEXT = "The rip stops and the disc is ejected. This can't be undone.";

function updateModal(modal, modalTitle = "", modalBody = "") {
    switch (actionType) {
        case "abandon":
            modalTitle = "Abandon This Job?";
            modalBody = ABANDON_TEXT;
            break;
        case "delete":
            modalTitle = "Delete This Job Forever?";
            modalBody = "The job is removed from History. This can't be undone.";
            break;
        case "fixperms":
            modalTitle = "Fix This Job's Folder Permissions?";
            modalBody = "Sets the file permissions from Settings. This may not work on every file system.";
            break;
        case "search":
            modalTitle = "Search the Database";
            modalBody = `<div class="input-group mb-3"><div class="input-group-prepend"><span class="input-group-text" id="searchlabel">Search </span></div>
                       <input type="text" class="form-control" id="searchquery" aria-label="searchquery" name="searchquery" placeholder="Search…"
                       value="" aria-describedby="searchlabel"><div id="validationServer03Feedback" class="invalid-feedback">Type at least 2 characters.</div></div>`;
            break;
        default:
            modalTitle = "Do You Want to Leave This Page?";
            modalBody = "To view the log you need to leave this page. Do you want to leave?";
    }
    modal.find(".modal-title").text(modalTitle);
    if (actionType === "search") {
        modal.find(".modal-body").html(modalBody);
    } else {
        modal.find(".modal-body").html(`<p id="m-body">${escapeHtml(modalBody)}</p>`);
    }
}


function hideModal() {
    $('#exampleModal').modal('hide');
    $('#message1').removeClass('d-none');
    $('#message2').addClass('d-none');
    $('#message3').addClass('d-none');
}
