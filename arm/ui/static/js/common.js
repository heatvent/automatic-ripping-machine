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
    x += jobErrorsHtml(job);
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

function jobErrorsHtml(job) {
    const errors = job && job.errors && job.errors !== "None" ? String(job.errors) : "";
    const hidden = errors ? "" : " hidden";
    return `<div class="job-card-warning alert alert-warning mb-0"${hidden} id="jobId${job.job_id}_errors" role="status">${escapeHtml(errors)}</div>`;
}

function transcodingCheck(job) {
    let x = "";
    const rippingBar = job.status === "ripping" && job.stage && job.progress;
    const transcodeBar = (job.status === "transcoding" || job.status === "waiting_transcode") && job.stage && job.progress;
    const musicBar = job.disctype === "music" && job.stage;
    if (rippingBar || transcodeBar || musicBar) {
        const jid = escapeHtml(job.job_id);
        const pct = Number(job.progress_round) || 0;
        x += `<div id="jobId${jid}_stage"><strong>Stage: </strong>${escapeMultiline(job.stage)}</div>`;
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
        x += `<div id="jobId${jid}_eta"><strong>ETA: </strong>${escapeHtml(job.eta)}</div>`;
        if (transcodeBar) {
            x += `<div id="jobId${jid}_cur_fps"><strong>CUR FPS: </strong>${escapeHtml(job.cur_fps)}</div>`;
            x += `<div id="jobId${jid}_avg_fps"><strong>AVG FPS: </strong>${escapeHtml(job.avg_fps)}</div>`;
        }
    }
    // Use ARM Date Format from Settings when the API sends it.
    if (job.start_display) {
        x += `<strong>Started:</strong> ${escapeHtml(job.start_display)}<br>`;
    } else {
        const d = new Date(Date.parse(job.start_time));
        const datestring = `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;
        x += `<strong>Start Date:</strong> ${escapeHtml(datestring)}<br>`;
        x += `<strong>Start Time:</strong> ${d.getHours().toString().padStart(2, '0')}:${d.getMinutes().toString().padStart(2, '0')}<br>`;
    }
    x += `<strong>Job Time:</strong> ${job.job_length === undefined ? "Ongoing" : escapeHtml(job.job_length)}<br>`;
    return x;
}

function isMusicJob(job) {
    return job.disctype === "music" || job.video_type === "Music";
}

function jobTypeLabel(job) {
    if (isMusicJob(job)) {
        return "Music";
    }
    return job.video_type;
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
             <a href="changeparams?config_id=${jid}" class="btn btn-sm btn-primary">Edit Settings</a>`;
    }
    return x;
}

function posterCheck(job) {
    return jobCoverHtml(job, "job-cover-lg", {id: `jobId${job.job_id}_poster_url`});
}

const STATUS_LABELS = {
    success: "Success",
    fail: "Failed",
    waiting_manual: "Waiting for Title",
    waiting_playlist: "Pick Title",
    active: "Active",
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
    const title = (raw && raw !== "None" && raw !== "null") ? raw : "Title unknown";
    const year = (job.year && job.year !== "None") ? job.year : "";
    return year ? `${title} (${year})` : `${title}`;
}

function formatBytes(n) {
    let value = Number(n) || 0;
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    while (value >= 1024 && i < units.length - 1) {
        value /= 1024;
        i += 1;
    }
    const shown = i === 0 ? String(Math.round(value)) : value.toFixed(1);
    return `${shown} ${units[i]}`;
}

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
        if (pick.runtime_match) {
            notes.push("Matches Official Runtime");
        }
        if (pick.suggested) {
            notes.push("Suggested");
        }
        const noteLine = notes.length
            ? `<span class="playlist-suggested d-block">${escapeHtml(notes.join(" · "))}</span>` : "";
        const track = escapeHtml(pick.track_number);
        return `<button type="button" class="btn btn-sm btn-primary playlist-pick" data-job="${jobId}" data-track="${track}">
            <span class="d-block">Title ${track} · ${escapeHtml(pick.length_hms || "")} · ${Number(pick.chapters) || 0} ch · ${formatBytes(pick.filesize)}</span>${noteLine}
        </button>`;
    }).join("");
    if (!rows) {
        rows = `<button type="button" class="btn btn-sm btn-primary playlist-pick" data-job="${jobId}" data-track="suggested">Use Suggested Title</button>`;
    }
    const versions = job.playlist_reason === "versions";
    const runtimeNote = (versions && Number(job.official_runtime) > 0)
        ? ` Official runtime: ${Number(job.official_runtime)} min.` : "";
    const label = versions
        ? `This disc has more than one version of the movie (for example theatrical and extended).${runtimeNote} Pick a title, or ARM will rip the suggested one when the wait ends.`
        : "This disc repeats the movie playlist. Pick a title, or ARM will use the suggested one in five minutes.";
    const allLabel = versions ? "Rip All of These Titles" : "Rip All Similar Titles";
    const suggestedPick = picks.find(function (pick) { return pick.suggested; });
    const deadline = Number(job.pick_deadline) || 0;
    const countdown = deadline > 0
        ? `<div class="playlist-countdown" data-deadline="${deadline}" data-title="${escapeHtml(suggestedPick ? suggestedPick.track_number : "")}">${escapeHtml(pickCountdownText(deadline, suggestedPick ? suggestedPick.track_number : ""))}</div>`
        : "";
    return `<div class="playlist-picker" id="jobId${escapeHtml(job.job_id)}_playlist">
        <div class="playlist-picker-label">${escapeHtml(label)}</div>
        ${countdown}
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
    x += `<div id="jobId${jid}_devpath"><strong>Device: </strong>${escapeHtml(job.devpath)}</div>`;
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
              <a href="${logUrl}" class="btn btn-sm btn-primary">View Logfile</a>`;
            if (typeof isMusicJob === "function" && isMusicJob(job)) {
                x += `<a href="titlesearch?job_id=${jidUrl}" class="btn btn-sm btn-primary">Title Search</a>
              <a href="customTitle?job_id=${jidUrl}" class="btn btn-sm btn-primary">Custom Title</a>`;
            }
        } else {
            x += `<button type="button" class="btn btn-sm btn-primary" data-toggle="modal" data-target="#exampleModal" data-type="delete" data-jobid="${jidAttr}"
              data-href="json?job=${jidUrl}&amp;mode=delete">Delete Job</button>
              <a href="${logUrl}" class="btn btn-sm btn-primary">View Logfile</a>`;
        }
        x += `</div>`;
    }
    x += `</div></div>`;
    return x;
}


function updateModal(modal, modalTitle = "", modalBody = "") {
    switch (actionType) {
        case "abandon":
            modalTitle = "Abandon This Job?";
            modalBody = "This item will be set to abandoned. You cannot set it back to active! Are you sure?";
            break;
        case "delete":
            modalTitle = "Delete This Job Forever?";
            modalBody = "This item will be permanently deleted and cannot be recovered. Are you sure?";
            break;
        case "fixperms":
            modalTitle = "Fix This Job's Folder Permissions?";
            modalBody = "This will try to set the chmod values from your arm.yaml. It wont always work, you may need to do this manually";
            break;
        case "search":
            modalTitle = "Search the Database";
            modalBody = `<div class="input-group mb-3"><div class="input-group-prepend"><span class="input-group-text" id="searchlabel">Search </span></div>
                       <input type="text" class="form-control" id="searchquery" aria-label="searchquery" name="searchquery" placeholder="Search...."
                       value="" aria-describedby="searchlabel"><div id="validationServer03Feedback" class="invalid-feedback">Search string too short.</div></div>`;
            break;
        default:
            modalTitle = "Do You Want to Leave This Page?";
            modalBody = "To view the log file you need to leave this page. Would you like to leave ?";
    }
    modal.find(".modal-title").text(modalTitle);
    modal.find(".modal-body").html(modalBody);
}


function hideModal() {
    $('#exampleModal').modal('hide');
    $('#message1').removeClass('d-none');
    $('#message2').addClass('d-none');
    $('#message3').addClass('d-none');
}
