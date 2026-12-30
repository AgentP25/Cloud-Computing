// The admin page: a login form, then the data status dashboard.
const message = byId("message");
const form = byId("login");
const dashboard = byId("dashboard");

const count = (number) => (number === null || number === undefined ? "–" : number.toLocaleString("en-MY"));

// "2026-12-28T18:40:37+08:00" -> "28 Dec 2026, 18:40" (Malaysia time)
function time(stamp) {
  if (!stamp) return "–";
  return new Date(stamp).toLocaleString("en-MY", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kuala_Lumpur" });
}

function showLogin() {
  dashboard.hidden = true;
  form.hidden = false;
}

function badge(text, kind) {
  return make("span", text, "badge " + (kind || ""));
}

// Rows of "name: value" in a small table.
function fill(id, pairs) {
  byId(id).replaceChildren(...pairs.map(([name, value]) => {
    const row = make("tr");
    row.append(make("th", name), make("td", value));
    return row;
  }));
}

function monthRow(month, entry, stored) {
  const status = make("td");
  if (entry.status) status.append(badge(entry.status, entry.status));
  if (entry.status && entry.status !== "waiting") status.append(badge(entry.raw_deleted ? "raw deleted" : "raw kept"));
  const row = make("tr");
  row.append(make("td", month), status, make("td", count(entry.rows)), make("td", count(stored)),
    make("td", entry.max_date ? day(entry.max_date) : "–"),
    make("td", time(entry.downloaded_at)), make("td", time(entry.processed_at)));
  return row;
}

function showDashboard(data) {
  byId("summary").textContent = "Prices last updated " + (data.last_updated ? day(data.last_updated) : "never") +
    " · this server: " + data.instance;
  if (!data.manifest_readable) message.textContent = "The collector's record could not be read.";

  // Months the collector knows about, and any that are only in the database.
  const months = [...new Set([...Object.keys(data.months), ...Object.keys(data.database_rows)])].sort();
  byId("months").replaceChildren(
    ...months.map((month) => monthRow(month, data.months[month] || {}, data.database_rows[month])));

  const collector = data.last_collector_run;
  fill("collector", collector ? [
    ["Time", time(collector.at)],
    ["Downloaded", count(collector.downloaded)],
    ["Unchanged or skipped", count(collector.skipped)],
    ["Not yet published", count(collector.not_available)],
    ["Failed", count(collector.failed)],
  ] : [["Time", "No run recorded"]]);

  const pipeline = data.last_pipeline_run;
  const kept = pipeline ? Object.entries(pipeline.kept).map(([name, why]) => name + " (" + why + ")") : [];
  fill("pipeline", pipeline ? [
    ["Time", time(pipeline.at)],
    ["Months cleaned", pipeline.months_cleaned.join(", ") || "none (no new raw files)"],
    ["Rows loaded", count(pipeline.rows_loaded)],
    ["Outliers dropped", count(pipeline.outliers_dropped)],
    ["Raw files deleted", pipeline.raw_deleted.join(", ") || "none"],
    ["Raw files kept", kept.join("; ") || "none"],
  ] : [["Time", "No run recorded"]]);

  showIngest(data.ingest);
  form.hidden = true;
  dashboard.hidden = false;
}

// Says where the last requested ingest has got to, and checks again while it is under way.
function showIngest(state) {
  const busy = Boolean(state.requested_at) && !state.finished_at;
  let text = "No ingest has been requested.";
  if (state.finished_at) text = (state.ok ? "Finished " : "Failed ") + time(state.finished_at) + ".";
  else if (state.started_at) text = "Running since " + time(state.started_at) + " ...";
  else if (busy) text = "Requested " + time(state.requested_at) + ". Waiting for the worker ...";
  byId("ingest-status").textContent = text;
  byId("ingest").disabled = busy;
  clearTimeout(waiting);
  if (busy) waiting = setTimeout(() => load().catch(report), 5000);
}
let waiting;

async function load() {
  message.textContent = "";
  if (!(await ask("/api/me")).logged_in) return showLogin();
  showDashboard(await ask("/api/admin/status"));
}

// Sends a POST with JSON and returns the answer, like ask() does for questions.
async function send(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  const answer = await response.json();
  if (!response.ok) throw new Error(answer.error || "Something went wrong.");
  return answer;
}

const report = (error) => { message.textContent = error.message; };

form.addEventListener("submit", (event) => {
  event.preventDefault();
  message.textContent = "";
  send("/api/login", { username: byId("username").value, password: byId("password").value })
    .then(() => {
      form.reset();
      return load();
    })
    .catch(report);
});

byId("ingest").addEventListener("click", () => {
  send("/api/admin/ingest").then(showIngest).catch(report);
});

byId("logout").addEventListener("click", () => {
  clearTimeout(waiting);
  send("/api/logout").then(load).catch(report);
});

load().catch(report);
