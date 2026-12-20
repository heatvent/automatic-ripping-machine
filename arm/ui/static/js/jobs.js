/*jshint esversion: 6 */
/*global $:false */

/* History: delete a finished job (search, filters and pages are plain links). */
let hrrref = "";
let activeJob = null;
let actionType = null;

function flashHistoryMessage(id) {
    $(id).removeClass("d-none");
    setTimeout(function () {
        $(id).addClass("d-none");
    }, 5000);
}

$(document).ready(function () {
    $(MODEL_ID).on("show.bs.modal", function (event) {
        const button = $(event.relatedTarget);
        hrrref = button.data("href");
        activeJob = button.data("jobid");
        actionType = button.data("type");
        updateModal($(this));
    });
    $("#save-yes").on("click", function () {
        if (hrrref === "") {
            return;
        }
        /* delete changes data: POST (CSRF header added by ajaxSetup in head.html) */
        $.post(hrrref, function (data) {
            $(MODEL_ID).modal("hide");
            if (data && data.success) {
                $("#job-row-" + activeJob).remove();
                flashHistoryMessage("#message1");
            } else {
                flashHistoryMessage("#message3");
            }
        }, "json").fail(function () {
            $(MODEL_ID).modal("hide");
            flashHistoryMessage("#message3");
        });
    });
});
