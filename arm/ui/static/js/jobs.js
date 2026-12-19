/*jshint esversion: 6 */
/*global $:false */

/* History page: search/filter, delete/abandon, and tablesorter. */
let hrrref = "";
let activeJob = null;
let actionType = null;

function hideModal() {
    $(MODEL_ID).modal("hide");
}

function switchDelete() {
    $("#job-row-" + activeJob).remove();
    $(MSG_1_ID).html("Job was successfully deleted");
    hideModal();
    $("#message1").removeClass("d-none");
    setTimeout(function () {
        $("#message1").addClass("d-none");
    }, 5000);
}

function processFailedReturn(data) {
    $("#errorMessage").remove();
    $("#message3").removeClass("d-none").append(`<div id="errorMessage"><hr>Error: ${escapeHtml(data.Error || data.error)}</div>`);
    $(MODEL_ID).modal("hide");
    setTimeout(function () {
        $("#message3").addClass("d-none");
    }, 5000);
}

function jobRowHtml(job) {
    const title = (job.title_manual && job.title_manual !== "None") ? job.title_manual : (job.title || "Title unknown");
    const cover = (typeof jobCoverHtml === "function")
        ? jobCoverHtml(job)
        : "";
    const logfile = encodeURIComponent(job.logfile || "");
    const logs = logfile
        ? `<span class="log-action-links"><a href="logs?logfile=${logfile}&amp;mode=full">Full</a>
           <a href="logs?logfile=${logfile}&amp;mode=armcat">ARM</a>
           <a href="logs?logfile=${logfile}&amp;mode=tail">Live</a>
           <a href="logreader?logfile=${logfile}&amp;mode=download">Download</a></span>`
        : "—";
    const badge = (typeof statusBadgeHtml === "function")
        ? statusBadgeHtml("status" + job.job_id, job.status, job)
        : escapeHtml(job.status || "");
    const jid = escapeHtml(job.job_id);
    const jidUrl = encodeURIComponent(job.job_id);
    return `<tr id="job-row-${jid}">
        <th scope="row" class="job-history-title"><a href="jobdetail?job_id=${jidUrl}">${cover}<span>${escapeHtml(title)}</span></a></th>
        <td data-label="Started">${escapeHtml(job.start_time || "")}</td>
        <td data-label="Duration">${escapeHtml(job.job_length || "")}</td>
        <td data-label="Status">${badge}</td>
        <td class="log-actions" data-label="Log">${logs}</td>
        <td class="job-row-actions" data-label="Actions"><button type="button" class="btn btn-sm btn-primary job-actions" data-toggle="modal"
            data-target="#exampleModal" data-type="delete" data-jobid="${jid}"
            data-href="json?job=${jidUrl}&amp;mode=delete">Delete</button></td>
    </tr>`;
}

function fillJobsTable(results, emptyMessage) {
    const tbody = $(".jobs-tbody");
    tbody.html("");
    const values = results ? Object.keys(results).map(function (key) { return results[key]; }) : [];
    if (values.length === 0) {
        $(MSG_1_ID).html(emptyMessage);
        $("#message1").removeClass("d-none");
        return;
    }
    values.forEach(function (job) {
        tbody.append(jobRowHtml(job));
    });
        $(MSG_1_ID).html("Matching rips");
    $("#message1").removeClass("d-none");
    setTimeout(function () {
        $("#message1").addClass("d-none");
    }, 4000);
}

function proccessReturn(data) {
    if (data.success) {
        if (data.mode === "delete") {
            switchDelete();
        } else if (data.mode === "search" || data.mode === "success" || data.mode === "fail") {
            fillJobsTable(data.results, "No rips match");
            hideModal();
        } else {
            hideModal();
        }
    } else {
        processFailedReturn(data);
    }
}

function runJobsQuery(href) {
    $.get(href, function (data) {
        proccessReturn(data);
    }, "json");
}

$(document).ready(function () {
    $("#save-get-success").on("click", function () {
        runJobsQuery("json?mode=getsuccessful");
    });
    $("#save-get-failed").on("click", function () {
        runJobsQuery("json?mode=getfailed");
    });
    $("#save-get-all").on("click", function () {
        window.location.href = "jobs";
    });
    $("#searchquery").on("keydown", function (event) {
        if (event.which === 13) {
            event.preventDefault();
            const q = $(SEARCH_BOX_ID).val() || "";
            if (q.length < 2) {
                $(SEARCH_BOX_ID).addClass("is-invalid");
                return;
            }
            $(SEARCH_BOX_ID).removeClass("is-invalid");
            runJobsQuery("json?mode=search&q=" + encodeURIComponent(q));
        }
    });
    $(MODEL_ID).on("show.bs.modal", function (event) {
        const button = $(event.relatedTarget);
        hrrref = button.data("href");
        activeJob = button.data("jobid");
        actionType = button.data("type");
        updateModal($(this));
    });
    $("#save-yes").on("click", function () {
        if (hrrref !== "") {
            /* delete changes data: POST (CSRF header added by ajaxSetup in head.html) */
            $.post(hrrref, function (data) {
                proccessReturn(data);
            }, "json").fail(function (xhr) {
                processFailedReturn(xhr.responseJSON || {error: "Request failed"});
            });
        }
    });
});
