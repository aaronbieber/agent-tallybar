// Draws whatever the service describes. Press Back to quit.
// Settings are edited in the Bar's web interface and read when the app starts.
var APP = "app.local.agent_tallybar";
var DRAW = "http://localhost/api/display/draw";

var settings = null;
var shownRev = null;
var busy = false;
var shownIds = "";
var quitting = false;
var timer = null;
var lastReply = Date.now();

function ids(draw) {
    return draw.elements.map(function (e) { return e.id; }).join(",");
}

function show(draw) {
    // Elements with the same id update in place. Clear only when the set of
    // elements changes, so that nothing lingers from the last layout.
    var post = function () {
        return fetch(DRAW, { method: "POST", body: JSON.stringify(draw) });
    };
    var next = ids(draw);
    var clear = next !== shownIds;
    shownIds = next;
    if (!clear) { return post(); }
    return fetch(DRAW + "?application_name=" + draw.application_name, { method: "DELETE" })
        .then(post);
}

function message(text) {
    return {
        application_name: APP,
        elements: [{ id: "msg", type: "text", text: text, font: "small",
                     x: 36, y: 8, align: "center", color: "#FF8000FF" }]
    };
}

// Everything the service needs to draw; the address and token stay here.
function view() {
    var copy = {};
    for (var key in settings) {
        if (key !== "server") { copy[key] = settings[key]; }
    }
    return copy;
}

function poll() {
    if (busy) { return; }
    busy = true;
    fetch(settings.server.url.replace(/\/+$/, "") + "/app/state", {
        method: "POST",
        headers: { "X-Token": settings.server.token },
        body: JSON.stringify({ settings: view() })
    })
        .then(function (res) {
            if (!res.ok) { throw new Error("status " + res.status); }
            return res.json();
        })
        .then(function (state) {
            lastReply = Date.now();
            if (quitting || state.rev === shownRev) { return null; }
            return show(state.draw).then(function (res) {
                if (res.ok) { shownRev = state.rev; }
            });
        })
        .catch(function () {
            var grace = (settings.grace_seconds || 10) * 1000;
            if (quitting || shownRev === -1 || Date.now() - lastReply < grace) { return null; }
            shownRev = -1;
            return show(message("no server"));
        })
        .then(function () { busy = false; }, function () { busy = false; });
}

function start(document) {
    if (quitting) { return null; }
    settings = document.values;
    if (!settings.server.url || !settings.server.token) {
        return show(message("needs setup"));
    }
    lastReply = Date.now();
    return show(message("connecting...")).then(function () {
        if (quitting) { return; }
        timer = setInterval(poll, 1000);
        poll();
    });
}

// There is no exit call: the app closes once it has no timer or listener left.
var unbind = listen("input", function (event) {
    if (event.key === "back" && event.action === "short") {
        quitting = true;
        if (timer !== null) { clearInterval(timer); }
        setTimeout(unbind, 0);
    }
});
fetch("http://localhost/api/apps/settings?app_id=" + APP)
    .then(function (res) {
        if (!res.ok) { throw new Error("status " + res.status); }
        return res.json();
    })
    .then(start)
    .catch(function () { return show(message("no settings")); });
