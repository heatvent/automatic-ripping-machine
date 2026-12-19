/*jshint multistr: true */
/*jshint esversion: 6 */
/*global $:false, jQuery:false */
/* jshint node: true */
/* jshint strict: false */


/* Home page: poll /json?mode=joblist and patch the active-job cards in place. */
let hrrref = "";
let activeJob = null;
let actionType = null;
var activeServers = [];
var activeJobs = [];
let homeLoaded = false;

function flashHomeMessage(id, text) {
    const box = $(id);
    box.find(".alert-heading").text(text);
    box.removeClass("d-none");
    setTimeout(function () {
        box.addClass("d-none");
    }, 5000);
}

/* Show "Couldn't Save Your Pick" in the picker of this job (kept for a few polls). */
function showPickError(jobId) {
    pickErrors[String(jobId)] = Date.now();
    const job = activeJobs.find(function (item) {
        const parts = String(item.job_id).split("_");
        return parts[0] === "0" && parts[1] === String(jobId);
    });
    const picker = job ? document.getElementById(`jobId${job.job_id}_playlist`) : null;
    if (picker) {
        picker.outerHTML = playlistPickerHtml(job, String(job.job_id).split("_"));
    }
}

$(document).ready(function () {
    pushChildServers();
    updateHomeEmptyState();
    refreshJobs();
    activeTab("home");

    $("#save-yes").bind("click", function () {
        if (hrrref !== "") {
            // Add the spinner to let them know we are loading
            $("#m-body").append("<div class=\"d-flex justify-content-center\"><div class=\"spinner-border\" role=\"status\">" +
                                "<span class=\"sr-only\">Loading...</span></div></div>");
            $.post(hrrref, function (data) {
                $(MODEL_ID).modal("hide");
                if (data.success && data.mode === "abandon") {
                    $("#jobId0_" + activeJob).remove();
                    updateHomeEmptyState();
                    flashHomeMessage("#message1", "Job Abandoned");
                } else {
                    flashHomeMessage("#message3", "Couldn't Abandon the Job. " + String(data.Error || data.error || "Try again."));
                }
            }, "json").fail(function () {
                $(MODEL_ID).modal("hide");
                flashHomeMessage("#message3", "Couldn't Abandon the Job. Try again.");
            });
        }
    });
    $("#save-no").bind("click", function () {
        $(MODEL_ID).modal("toggle");
    });
    $(MODEL_ID).on("show.bs.modal", function (event) {
        const button = $(event.relatedTarget); // Button that triggered the modal
        actionType = button.data("type"); // Extract info from data-* attributes
        hrrref = button.data("href");
        activeJob = button.data("jobid");
        const modal = $(this);
        updateModal(modal);
    });
    $(document).on("click", ".playlist-pick", function (event) {
        event.preventDefault();
        const button = $(this);
        button.prop("disabled", true);
        const jobId = button.data("job");
        const track = button.data("track");
        $.post("json?mode=select_playlist", {job: String(jobId), track: String(track)}, function (data) {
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
});

/**
 * Set one line of a card ("Label: value", or just the value), hiding it while empty.
 * @param {jQuery} item    Dom item to update
 * @param {String} label    Label shown in bold, or "" for none
 * @param text    value to show
 * @param {Boolean} multiline    keep line breaks in the value
 */
function setCardLine(item, label, text, multiline) {
    if (item[0] === undefined) {
        return false;
    }
    const shown = hasText(text) ? String(text) : "";
    const body = multiline ? escapeMultiline(shown) : escapeHtml(shown);
    const html = label ? `<strong>${escapeHtml(label)}: </strong>${body}` : body;
    if (item[0].innerHTML.replace(/\s+/g, " ").trim() !== html.replace(/\s+/g, " ").trim()) {
        item[0].innerHTML = html;
    }
    item[0].hidden = !shown;
    return true;
}

/**
 * Function to update the current progress
 * @param    {Class} job    current job
 * @param    {Class} oldJob    Copy of old job
 */
function updateProgress(job, oldJob) {
    const jid = job.job_id;
    const progressSection = $(`#jobId${jid}_progress_section`);
    if (!progressSection[0]) {
        return;
    }
    const progressBarDiv = $(`#jobId${jid}_progress`);
    const transcoding = job.status === "transcoding" || job.status === "waiting_transcode";
    const speedDiv = $(`#jobId${jid}_speed`);
    const wantsBar = checkTranscodeStatus(job);
    // Rebuild when the bar appears, goes away, or the speed line comes or goes.
    if (!wantsBar || !progressBarDiv.length || transcoding !== Boolean(speedDiv.length)) {
        const html = transcodingCheck(job);
        if (progressSection[0].innerHTML.replace(/\s+/g, " ").trim() !== html.replace(/\s+/g, " ").trim()) {
            progressSection[0].innerHTML = html;
        }
        return;
    }
    const pct = Number(job.progress_round) || 0;
    if (job.progress_round !== oldJob.progress_round || job.progress !== oldJob.progress) {
        const el = progressBarDiv[0].querySelector(".progress-bar");
        if (el) {
            el.style.width = `${pct}%`;
            el.setAttribute("aria-valuenow", pct);
            const small = el.querySelector("small");
            if (small) {
                small.innerText = `${job.progress}%`;
            }
        } else {
            progressSection[0].innerHTML = transcodingCheck(job);
            return;
        }
    }
    setCardLine($(`#jobId${jid}_stage`), "", job.stage, true);
    setCardLine($(`#jobId${jid}_eta`), "", job.eta, false);
    if (transcoding) {
        setCardLine(speedDiv, "Speed", fpsText(job), false);
    }
}

/**
 * Checks if current job needs a stage/progress bar (same rule as the card HTML).
 * @param job current job
 * @returns {boolean}
 */
function checkTranscodeStatus(job) {
    return progressBarShown(job);
}

/**
 * Function that goes through the whole job card and updates outdated values
 * @param {Class} oldJob    Old job used to compare against fresh job from api
 * @param {Class} job     Fresh job pulled from api
 */
function updateJobItem(oldJob, job) {
    if (oldJob.status !== job.status &&
        (oldJob.status === "waiting_playlist" || job.status === "waiting_playlist")) {
        const card = document.getElementById("jobId" + job.job_id);
        if (card) {
            $(card).replaceWith(addJobItem(job, true));
        }
        return;
    }
    const cardHeader = $(`#jobId${job.job_id}_header`);
    const posterUrl = $(`#jobId${job.job_id}_poster_url`);
    const status = $(`#jobId${job.job_id}_status`);
    const headerText = (typeof titleManual === "function") ? titleManual(job) : `${job.title} (${job.year})`;
    if (cardHeader[0].innerText !== headerText) {
        cardHeader[0].innerText = headerText;
    }
    const nextPoster = (typeof jobPosterSrc === "function") ? jobPosterSrc(job) : job.poster_url;
    if (posterUrl[0]) {
        try {
            const current = new URL(posterUrl[0].src, window.location.origin);
            const next = new URL(nextPoster, window.location.origin);
            if (current.href !== next.href) {
                posterUrl[0].src = nextPoster;
            }
        } catch (err) {
            if (posterUrl[0].src !== nextPoster) {
                posterUrl[0].src = nextPoster;
            }
        }
        const wrap = posterUrl[0].closest(".job-cover");
        if (wrap && typeof isMusicJob === "function") {
            wrap.classList.toggle("job-cover-music", isMusicJob(job));
        }
    }
    if (status[0]) {
        const rawStatus = status[0].dataset.status || "";
        const label = (typeof statusLabel === "function") ? statusLabel(job.status, job) : job.status;
        if (job.status !== rawStatus || status[0].textContent !== label) {
            status[0].className = (typeof statusClass === "function")
                ? statusClass(job.status)
                : ("status-badge status-" + String(job.status || "").replace(/\s+/g, "-"));
            status[0].title = label;
            status[0].textContent = label;
            status[0].dataset.status = job.status || "";
        }
    }
    // Go through and update job values as needed
    setCardLine($(`#jobId${job.job_id}_drive`), "Drive", job.drive_name, false);
    setCardLine($(`#jobId${job.job_id}_video_type`), "Type", jobTypeLabel(job), false);
    updateProgress(job, oldJob);
    const picker = document.getElementById(`jobId${job.job_id}_playlist`);
    const nextPicker = (typeof playlistPickerHtml === "function")
        ? playlistPickerHtml(job, String(job.job_id).split("_"))
        : "";
    if (picker && nextPicker) {
        picker.outerHTML = nextPicker;
    } else if (picker && !nextPicker) {
        picker.remove();
    }
    const errorBox = $(`#jobId${job.job_id}_errors`);
    const errorText = $(`#jobId${job.job_id}_errors_text`);
    if (errorBox[0] && errorText[0]) {
        const errors = jobErrorsText(job);
        if (errorText[0].textContent !== errors) {
            errorText[0].textContent = errors;
        }
        errorBox[0].hidden = !errors;
    }
}

/**
 * Removes a job from the card deck
 * @param {Class} job
 */
function removeJobItem(job) {
    $("#jobId" + job.job_id).remove();
}

/**
 * Function that runs after ajax request completes successfully
 * Will check for inactive jobs and then remove them
 * Then sorts the jobs in ascending order
 */
function refreshJobsComplete() {
    // Loop through all active jobs and remove any that have finished
    // Notes: This breaks when arm child servers are added
    for (let i = activeJobs.length - 1; i >= 0; i--) {
        const job = activeJobs[i];
        if (typeof job !== "undefined" && !job.active) {
            removeJobItem(job);
            activeJobs.splice(i, 1);
        }
    }

    $("#joblist .col-md-4").sort(function (a, b) {
        if (a.id === b.id) {
            return 0;
        }
        return (a.id < b.id ? -1 : 1);
    }).each(function () {
        const elem = $(this);
        elem.remove();
        $(elem).appendTo("#joblist");
    });
    updateHomeEmptyState();
}

function updateHomeEmptyState() {
    const joblist = document.getElementById("joblist");
    if (!joblist) {
        return;
    }
    const hasJobs = joblist.querySelectorAll(".col-md-4").length > 0;
    joblist.hidden = !hasJobs;
    const empty = document.getElementById("home-empty");
    if (empty) {
        // Only after the job list has loaded once, so it doesn't flash on page load.
        empty.hidden = hasJobs || !homeLoaded;
    }
}

/**
 * Function to check for active jobs from the return from api
 * *** This doesn't work as it should when arm has child links
 * @param data returned data from ajax
 * @param serverIndex current server index count (added to the front of job id's)
 */
function checkActiveJobs(data, serverIndex) {
    // Loop through each active job
    $.each(activeJobs, function (AJIndex) {
        // Turn off job active and re-enable it later if we find it
        activeJobs[AJIndex].active = false;
        // Loop through each result and search for our active job
        $.each(data.results, function (_index, job) {
            if (activeJobs[AJIndex].job_id === `${serverIndex}_${job.job_id}`) {
                activeJobs[AJIndex].active = true;
                return false;
            }
        });
    });
}

/**
 * Function that is run when data is received back from json api
 * @param data all data returned from the ajax request
 * @param serverIndex
 * @param serverUrl the url of the server the job is running on
 * @param serverCount
 * @returns {*}
 */
function refreshJobsSuccess(data, serverIndex, serverUrl, serverCount) {
    checkActiveJobs(data, serverIndex);
    $.each(data.results, function (_index, job) {
        job.job_id = `${serverIndex}_${job.job_id}`;
        job.ripper = (data.arm_name ? data.arm_name : "");
        job.server_url = serverUrl;
        job.active = true;
        if (activeJobs.some(e => e.job_id === job.job_id)) {
            var oldJob = activeJobs.find(e => e.job_id === job.job_id);
            activeJobs[activeJobs.indexOf(oldJob)] = job;
            updateJobItem(oldJob, job);
        } else {
            activeJobs.push(job);
            $("#joblist").append(addJobItem(job, data.authenticated));
        }
        serverCount--;
    });
    return serverCount;
}

/**
 * Function set as an interval to update all jobs from api
 */
function refreshJobs() {
    let serverCount = activeServers.length;
    $.each(activeServers, function (serverIndex, serverUrl) {
        $.ajax({
            url: serverUrl + "/json?mode=joblist",
            type: "get",
            timeout: 2000,
            error: function () {
                --serverCount;
            },
            success: function (data) {
                if (serverIndex === 0 && data && data.success !== undefined) {
                    homeLoaded = true;
                }
                serverCount = refreshJobsSuccess(data, serverIndex, serverUrl, serverCount);
            },
            complete: function () {
                refreshJobsComplete();
            }
        });
    });
}

/**
 * Function to push all child servers from arm.yaml config into links on the homepage
 */
function pushChildServers() {
    activeServers.push(location.origin);
    const childs = $("#children");
    const children = childs.text().trim();
    if (children) {
        const childLinks = [];
        const childrenArr = children.split(",");
        $.each(childrenArr, function (_index, value) {
            activeServers.push(value);
            const href = safeUrl(value.trim(), "#");
            childLinks.push(`<a target="_blank" rel="noopener" href="${escapeHtml(href)}">${escapeHtml(value)}</a>`);
        });
        childs.html(`<strong>Other ARM Servers</strong><br />${childLinks.join("<br />")}`);
    }
}
