/*jshint multistr: true */
/*jshint esversion: 6 */
/*global $:false, jQuery:false */
/* jshint node: true */
/* jshint strict: false */

/* Helpers shared by Home and History: labels, covers, the title picker and the confirm box. */
const MODEL_ID = "#exampleModal";
const MSG_1_ID = "#message1 .alert-heading";
const SEARCH_BOX_ID = "#searchquery";
const MODAL_TITLE = ".modal-title";
const SUCCESS_CLASS = "alert-success";
const MODAL_FOOTER = ".modal-footer";

function jobConfig(job) {
    if (job && job.config && typeof job.config === "object") {
        return job.config;
    }
    return {};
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

function hasText(value) {
    return value !== undefined && value !== null && String(value).trim() !== "" &&
        !["none", "null", "unknown"].includes(String(value).trim().toLowerCase());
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

const STATUS_LABELS = {
    success: "Completed",
    fail: "Failed",
    waiting_manual: "Waiting for Title",
    waiting_playlist: "Pick Title",
    active: "Starting",
    ripping: "Ripping",
    finishing: "Finishing",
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

const ABANDON_TEXT = "The rip stops and the disc is ejected. This can't be undone.";

function updateModal(modal, modalTitle = "", modalBody = "") {
    switch (actionType) {
        case "abandon":
            modalTitle = "Abandon This Job?";
            modalBody = ABANDON_TEXT;
            break;
        case "delete":
            modalTitle = "Delete This Job Forever?";
            modalBody = "The job is removed from History. Files in your library are not touched.";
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
