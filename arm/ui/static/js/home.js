/*jshint esversion: 6 */
/*global $:false */

/* Home: one card per disc showing which of the five steps it is on, plus the drives.
   Polls /json?mode=joblist and only rewrites the parts of a card that changed. */
let hrrref = "";
let activeJob = null;
let actionType = null;
let homeLoaded = false;
let shownJobs = new Set();

const STEP_HELP = {
    1: "Reading the disc and looking up the title.",
    2: "",
    3: "",
    4: "Trimming subtitles and moving the files into your library. The tray is free for the next disc.",
    5: "Done.",
};

function flashHomeMessage(id, text) {
    const box = $(id);
    box.find(".alert-heading").text(text);
    box.removeClass("d-none");
    setTimeout(function () {
        box.addClass("d-none");
    }, 5000);
}

/* "Movie · Blu-ray · 4K Blu-ray Drive · Started 1:32 AM" */
function cardMetaText(job) {
    const parts = [];
    const type = jobTypeLabel(job);
    if (type) {
        parts.push(type);
    }
    const disc = DISC_LABELS[String(job.disctype || "").toLowerCase()];
    if (disc && disc !== type) {
        parts.push(disc);
    }
    if (hasText(job.drive_name)) {
        const drive = String(job.drive_name);
        parts.push(/drive/i.test(drive) ? drive : `${drive} Drive`);
    }
    if (hasText(job.start_clock)) {
        parts.push(`Started ${job.start_clock}`);
    }
    return parts.join(" · ");
}

function stepTrackHtml(job) {
    const steps = Array.isArray(job.steps) && job.steps.length ? job.steps
        : ["Reading Disc", "Pick Title", "Ripping", "Finishing", "Done"];
    const current = Number(job.step) || 0;
    const items = steps.map(function (name, index) {
        const number = index + 1;
        let cls = "";
        let mark = String(number);
        if (number < current) {
            cls = "is-done";
            mark = "&#10003;";
        } else if (number === current) {
            cls = "is-current";
        }
        const aria = number === current ? ' aria-current="step"' : "";
        return `<li class="${cls}"${aria}><span class="step-dot">${mark}</span><span class="step-name">${escapeHtml(name)}</span></li>`;
    }).join("");
    return `<ol class="step-track" aria-label="Steps">${items}</ol>`;
}

function progressHtml(job) {
    const pct = Math.max(0, Math.min(100, Number(job.progress_round) || 0));
    const shown = hasText(job.progress) ? `${escapeHtml(job.progress)}%` : "";
    const eta = hasText(job.eta) ? escapeHtml(job.eta) : "";
    return `<div class="home-progress">
        <div class="progress"><div class="progress-bar" role="progressbar" aria-valuenow="${pct}"
            aria-valuemin="0" aria-valuemax="100" style="width: ${pct}%;"></div></div>
        <div class="home-progress-text"><span>${shown}</span><span>${eta}</span></div>
    </div>`;
}

/* The part of the card that changes while the job runs. */
function liveHtml(job) {
    const step = Number(job.step) || 0;
    const jid = escapeHtml(job.job_id);
    let x = "";
    if (job.status === "waiting_playlist") {
        x += playlistPickerHtml(job, ["0", String(job.job_id)]);
    } else if (job.status === "waiting_manual") {
        x += `<p class="home-step-text">MusicBrainz couldn't name this CD. Use Fix Title to pick the album, or it rips as an unknown album in a minute.</p>`;
    } else if (step === 3 && (hasText(job.progress) || hasText(job.stage))) {
        if (hasText(job.progress)) {
            x += progressHtml(job);
        }
        if (hasText(job.stage)) {
            x += `<p class="home-step-text">${escapeMultiline(job.stage)}</p>`;
        }
    } else {
        const text = hasText(job.stage) && step !== 4 ? escapeMultiline(job.stage) : escapeHtml(STEP_HELP[step] || "");
        if (text) {
            x += `<p class="home-step-text">${text}</p>`;
        }
        if (step === 1 || step === 4) {
            x += `<div class="progress home-progress-wait"><div class="progress-bar progress-bar-striped progress-bar-animated" style="width: 100%"></div></div>`;
        }
    }
    const errors = jobErrorsText(job);
    if (errors) {
        x += `<div class="home-card-warning" role="status"><span>${escapeHtml(errors)}</span>
            <a href="jobdetail?job_id=${encodeURIComponent(job.job_id)}">See Job Details</a></div>`;
    }
    return x;
}

function actionsHtml(job, authenticated) {
    if (authenticated !== true) {
        return "";
    }
    const jidAttr = escapeHtml(job.job_id);
    const jidUrl = encodeURIComponent(job.job_id);
    const logUrl = `logs?logfile=${encodeURIComponent(job.logfile || "")}&mode=full`;
    const step = Number(job.step) || 0;
    const fix = step > 0 && step < 4
        ? `<a href="titlesearch?job_id=${jidUrl}" class="btn btn-sm btn-secondary">Fix Title</a>` : "";
    return `${fix}
        <a href="${logUrl}" class="btn btn-sm btn-secondary">View Log</a>
        <button type="button" class="btn btn-sm btn-outline-danger" data-toggle="modal" data-target="#exampleModal"
            data-type="abandon" data-jobid="${jidAttr}" data-href="json?job=${jidUrl}&amp;mode=abandon">Abandon</button>`;
}

function headHtml(job) {
    const href = `jobdetail?job_id=${encodeURIComponent(job.job_id)}`;
    return `<a class="home-card-poster" href="${escapeHtml(href)}">${jobCoverHtml(job, "job-cover-home")}</a>
        <div class="home-card-head">
            <h2 class="home-card-title"><a href="${escapeHtml(href)}">${escapeHtml(titleManual(job))}</a></h2>
            <div class="home-card-meta">${escapeHtml(cardMetaText(job))}</div>
            ${stepTrackHtml(job)}
        </div>`;
}

/* Compare without the countdown text, which ticks every second on its own. */
function htmlSignature(html) {
    return html.replace(/(<div class="playlist-countdown"[^>]*>)[^<]*(<\/div>)/g, "$1$2");
}

function setPart(el, html) {
    if (!el) {
        return;
    }
    const sig = htmlSignature(html);
    if (el.dataset.sig !== sig) {
        el.innerHTML = html;
        el.dataset.sig = sig;
    }
}

function renderJob(job, authenticated) {
    const id = `homeJob${job.job_id}`;
    let card = document.getElementById(id);
    if (!card) {
        card = document.createElement("article");
        card.id = id;
        card.className = "home-card";
        card.innerHTML = `<div class="home-card-top"></div><div class="home-card-live"></div><div class="home-card-actions"></div>`;
        document.getElementById("joblist").appendChild(card);
    }
    setPart(card.querySelector(".home-card-top"), headHtml(job));
    setPart(card.querySelector(".home-card-live"), liveHtml(job));
    setPart(card.querySelector(".home-card-actions"), actionsHtml(job, authenticated));
}

function drivesHtml(drives, authenticated) {
    return drives.map(function (drive) {
        const busy = hasText(drive.job) ? `<span class="home-drive-job">${escapeHtml(drive.job)}</span>` : "";
        const buttons = (authenticated === true && drive.tray)
            ? `<button type="button" class="btn btn-sm btn-secondary home-tray" data-action="open" data-drive="${escapeHtml(drive.id)}">Open</button>
               <button type="button" class="btn btn-sm btn-secondary home-tray" data-action="close" data-drive="${escapeHtml(drive.id)}">Close</button>`
            : "";
        return `<div class="home-drive">
            <div class="home-drive-text"><strong>${escapeHtml(drive.name)}</strong>
                <span class="home-drive-state">${escapeHtml(drive.state)}</span>${busy}</div>
            <div class="home-drive-buttons">${buttons}</div>
        </div>`;
    }).join("");
}

function refreshJobsSuccess(data) {
    homeLoaded = true;
    const results = data && data.results ? Object.keys(data.results).map(function (k) { return data.results[k]; }) : [];
    results.sort(function (a, b) { return Number(a.job_id) - Number(b.job_id); });
    const seen = new Set();
    results.forEach(function (job) {
        seen.add(String(job.job_id));
        renderJob(job, data.authenticated);
    });
    let finished = false;
    shownJobs.forEach(function (jobId) {
        if (!seen.has(jobId)) {
            $(`#homeJob${jobId}`).remove();
            finished = true;
        }
    });
    shownJobs = seen;
    if (finished) {
        // A job just ended: reload so Recent shows it.
        setTimeout(function () { window.location.reload(); }, 1500);
    }
    const drives = document.getElementById("home-drives");
    if (drives && Array.isArray(data.drives)) {
        setPart(drives, drivesHtml(data.drives, data.authenticated));
        drives.hidden = data.drives.length === 0;
    }
    updateHomeEmptyState();
}

function updateHomeEmptyState() {
    const joblist = document.getElementById("joblist");
    if (!joblist) {
        return;
    }
    const hasJobs = joblist.children.length > 0;
    joblist.hidden = !hasJobs;
    const empty = document.getElementById("home-empty");
    if (empty) {
        // Only after the first poll, so it doesn't flash on page load.
        empty.hidden = hasJobs || !homeLoaded;
    }
}

function refreshJobs() {
    $.ajax({
        url: "json?mode=joblist",
        type: "get",
        timeout: 4000,
        success: refreshJobsSuccess,
    });
}

/* Show "Couldn't Save Your Pick" in this job's picker for a few polls. */
function showPickError(jobId) {
    pickErrors[String(jobId)] = Date.now();
    const live = document.querySelector(`#homeJob${jobId} .home-card-live`);
    if (live) {
        live.dataset.sig = "";
    }
    refreshJobs();
}

$(document).ready(function () {
    refreshJobs();
    activeTab("home");

    $("#save-yes").on("click", function () {
        if (hrrref === "") {
            return;
        }
        $("#m-body").append("<div class=\"d-flex justify-content-center\"><div class=\"spinner-border\" role=\"status\">" +
                            "<span class=\"sr-only\">Loading...</span></div></div>");
        $.post(hrrref, function (data) {
            $(MODEL_ID).modal("hide");
            if (data.success && data.mode === "abandon") {
                $(`#homeJob${activeJob}`).remove();
                shownJobs.delete(String(activeJob));
                updateHomeEmptyState();
                flashHomeMessage("#message1", "Job Abandoned");
            } else {
                flashHomeMessage("#message3", "Couldn't Abandon the Job. " + String(data.Error || data.error || "Try again."));
            }
        }, "json").fail(function () {
            $(MODEL_ID).modal("hide");
            flashHomeMessage("#message3", "Couldn't Abandon the Job. Try again.");
        });
    });
    $(MODEL_ID).on("show.bs.modal", function (event) {
        const button = $(event.relatedTarget);
        actionType = button.data("type");
        hrrref = button.data("href");
        activeJob = button.data("jobid");
        updateModal($(this));
    });
    $(document).on("click", ".playlist-pick", function (event) {
        event.preventDefault();
        const button = $(this);
        button.prop("disabled", true);
        const jobId = button.data("job");
        $.post("json?mode=select_playlist", {job: String(jobId), track: String(button.data("track"))}, function (data) {
            if (data && data.success) {
                delete pickErrors[String(jobId)];
                refreshJobs();
            } else {
                showPickError(jobId);
            }
        }, "json").fail(function () {
            showPickError(jobId);
        });
    });
    $(document).on("click", ".home-tray", function () {
        const button = $(this);
        button.prop("disabled", true);
        const action = button.data("action") === "close" ? "close" : "open";
        $.post(`/drive/${action}/${encodeURIComponent(button.data("drive"))}`, {next: "/"})
            .always(function () {
                const drives = document.getElementById("home-drives");
                if (drives) {
                    drives.dataset.sig = "";  // redraw the buttons enabled
                }
                setTimeout(refreshJobs, 1500);
            });
    });
});
