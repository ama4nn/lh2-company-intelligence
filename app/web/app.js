// Everything from the API is added as text, never as HTML, because some of it was scraped.
const $ = (id) => document.getElementById(id);
const words = (s) => s.replaceAll("_", " ");
const CRITERIA = {
  private_data: "Private data", vertical_match: "Matches LH2's areas", depth: "Scale and history",
  licensability: "Can license it", timing: "Timing", builds_ai: "Builds AI",
  vertical_need: "AI in LH2's areas", ai_scale: "Size of AI effort",
  buys_outside: "Buys data or experts",
};

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

function link(url) {
  if (!/^https?:\/\//.test(url)) return url;
  const host = new URL(url).hostname.replace(/^www\./, "");
  return el("a", { href: url, target: "_blank", rel: "noopener noreferrer", textContent: host });
}

async function api(path, options) {
  const response = await fetch(path, options);
  const body = await response.json().catch(() => ({}));  // a proxy may answer with a web page
  if (!response.ok) {
    throw Object.assign(new Error(body.detail || "The app did not answer properly. Please try again"),
      { retryAfter: Number(response.headers.get("Retry-After")) });
  }
  return body;
}

const percent = (n) => (n === null ? "–" : `${Math.round(n * 100)}%`);

// ---- The list ----
const STEPS = {
  finding_website: "Finding the website", reading_website: "Reading the website",
  checking_sources: "Checking jobs, news and GitHub", judging: "Judging the evidence",
  saving: "Saving to the Sheet",
};
const STATES = {
  new: "New", queued: "Queued", in_progress: "In progress", waiting: "Waiting for the next run",
  pending: "Not finished yet", failed: "Failed", needs_website: "Needs a website",
};
const SIGNAL_STATUS = {
  ok: "read", empty: "nothing found", blocked: "blocked by the site", error: "unavailable",
};
const isActive = (run) => Boolean(run) && ["queued", "running"].includes(run.status);

let selected = null;  // { key, name } of the open company
let shownList = "";   // what is on screen, so an unchanged list is not redrawn
let shownDetail = "";
let startingSoon = false; // a run was asked for within a minute of the last one
let loaded = {};        // the last verdict that was fetched

// Counts up between updates. The start always comes from the server.
function clock(seconds) {
  const node = el("span", { className: "clock" });
  node.dataset.start = performance.now() - seconds * 1000;
  tick(node);
  return node;
}
function tick(node) {
  const s = Math.max(0, Math.floor((performance.now() - node.dataset.start) / 1000));
  node.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
setInterval(() => document.querySelectorAll(".clock").forEach(tick), 1000);

function progressCell(c) {
  const cell = el("td", { colSpan: 4, className: "progress" },
    el("span", { className: `state ${c.state}`, textContent: STATES[c.state] }));
  if (c.state === "in_progress") {
    cell.append(" ", clock(c.elapsed_seconds || 0), el("small", { textContent: STEPS[c.step] }));
  } else if (c.note) {
    cell.append(el("small", { textContent: c.note }));
  }
  return cell;
}

function companyRow(c) {
  const open = el("button", { type: "button", textContent: c.name });
  open.dataset.key = c.key;
  open.addEventListener("click", () => {
    selected = { key: c.key, name: c.name };
    markSelected();
    showSelected(c, true);
  });
  const known = !c.key.startsWith("name:");
  const cells = c.state === "done" ? [
    el("td", { className: `verdict ${c.verdict}` }, words(c.verdict),
      c.sheet_verdict === null ? null
        : el("small", { textContent: `Sheet says: ${words(c.sheet_verdict)}` })),
    el("td", { className: "wide", textContent: words(c.route) }),
    el("td", { className: "num", textContent: Math.round(c.score) }),
    el("td", { className: "num wide", textContent: percent(c.confidence) }),
  ] : [progressCell(c)];
  return el("tr", {}, el("td", {}, open, known ? el("small", { textContent: c.key }) : null), ...cells);
}

function markSelected() {
  document.querySelectorAll("#companies tr").forEach((row) => row.classList.toggle(
    "selected", row.querySelector("button").dataset.key === selected?.key));
}

function render({ run, companies, sheet_problem: problem }) {
  $("problem").hidden = !problem;
  setText("problem", problem ? `${problem}. Until this is fixed, the list may be out of date.` : "");
  if (isActive(run)) startingSoon = false;
  if (!startingSoon) setText("run-status", runText(run, companies));
  $("run").disabled = isActive(run) || startingSoon;
  $("empty").hidden = companies.length > 0;

  const list = JSON.stringify(companies.map((c) => ({ ...c, elapsed_seconds: null })));
  if (list !== shownList) {
    const focused = document.activeElement?.dataset?.key;
    $("companies").replaceChildren(...companies.map(companyRow));
    shownList = list;
    if (focused) document.querySelector(`#companies [data-key="${CSS.escape(focused)}"]`)?.focus();
  }
  if (selected) {
    // A row with only a name gets its domain as key once the website is found.
    const c = companies.find((x) => x.key === selected.key)
      || companies.find((x) => x.name === selected.name);
    if (c) {
      selected = { key: c.key, name: c.name };
      showSelected(c, false);
    } else if (shownDetail !== "removed") {
      shownDetail = "removed";
      $("detail").replaceChildren(el("h2", { textContent: selected.name }), el("p", { textContent:
        "This company is no longer in the Sheet. Its saved research is reused if you add it again." }));
    }
  }
  markSelected();
}

function runText(run, companies) {
  if (isActive(run)) {
    const busy = companies.find((c) => c.state === "in_progress");
    const queued = companies.filter((c) => c.state === "queued").length;
    const now = busy ? `Working on ${busy.name}`
      : run.status === "queued" ? "Starting the worker" : "Checking the Sheet";
    return `${now}${queued ? `, ${queued} queued` : ""}. A company usually takes 1–2 minutes, `
      + "and results appear here by themselves.";
  }
  const fresh = companies.filter((c) => c.state === "new").length;
  if (run?.status === "failed") {
    return `The last run stopped early, ${ago(run.finished_at)}: ${run.error}. `
      + "Nothing that was saved is lost. Press Run now to continue.";
  }
  if (fresh) {
    return `${fresh} new ${fresh === 1 ? "company" : "companies"} in the Sheet. Press Run now to start.`;
  }
  if (!run) return "Add a company to the Sheet, then press Run now.";
  const s = run.summary;
  const counts = [
    [s.done, "finished"], [(s.pending || 0) + (s.failed || 0), "not finished"],
    [s.needs_website, s.needs_website === 1 ? "needs a website" : "need a website"],
    [s.removed, "removed from the Sheet"],
  ];
  const parts = counts.filter(([n]) => n).map(([n, label]) => `${n} ${label}`);
  return `Last run, ${ago(run.finished_at)}: ${parts.join(", ") || "no new companies in the Sheet"}.`;
}

function ago(time) {
  const minutes = Math.floor((Date.now() - new Date(time)) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  return minutes < 1440 ? `${Math.floor(minutes / 60)} h ago` : `${Math.floor(minutes / 1440)} d ago`;
}

function setText(id, text) {  // unchanged text is left alone, so screen readers stay quiet
  if ($(id).textContent !== text) $(id).textContent = text;
}

// ---- The open company ----
function progressPanel(c) {
  const parts = [el("h2", { textContent: c.name })];
  if (c.state === "in_progress") {
    const names = Object.keys(STEPS).filter((s) => s !== "finding_website" || c.step === s);
    const now = names.indexOf(c.step);
    parts.push(el("p", {}, el("span", { className: "state in_progress", textContent: "In progress" }),
      " for ", clock(c.elapsed_seconds || 0), ". This usually takes 1–2 minutes."));
    parts.push(el("ol", { className: "steps" }, ...names.map((s, i) => el("li", {
      className: i === now ? "now" : i < now ? "past" : "", textContent: STEPS[s] }))));
  } else {
    parts.push(el("p", { className: `state ${c.state}`, textContent: STATES[c.state] }));
    parts.push(el("p", { textContent: c.note || "It is in line and starts by itself. "
      + "A company usually takes 1–2 minutes." }));
  }
  return parts;
}

async function showSelected(c, clicked) {
  const version = JSON.stringify([c.key, c.state, c.step, c.note, c.updated_at]);
  if (version === shownDetail && !clicked) return;
  shownDetail = version;
  const detail = $("detail");
  const verdictId = `${c.key} ${c.updated_at}`;

  // Draw what is known at once, so this panel always agrees with the list. The verdict is only
  // loaded when it is a different one.
  const draw = () => {
    const progress = c.state === "done" ? [] : progressPanel(c);
    if (!c.verdict) return detail.replaceChildren(...progress);
    const verdict = loaded.id === verdictId ? verdictParts(loaded.verdict)
      : [el("h2", { textContent: c.name }), el("p", { className: "quiet", textContent: "Loading the result…" })];
    if (!progress.length) return detail.replaceChildren(...verdict);
    return detail.replaceChildren(...progress, el("p", { className: "note",
      textContent: "Below is the earlier result, until the new one is ready." }), ...verdict.slice(1));
  };
  draw();
  if (clicked && matchMedia("(max-width: 860px)").matches) {
    detail.scrollIntoView({ behavior: "smooth" });
  }
  if (!c.verdict || loaded.id === verdictId) return;
  try {
    const verdict = await api(`/companies/${encodeURIComponent(c.key)}`);
    loaded = { id: verdictId, verdict };
    if (version !== shownDetail) return;  // another company was opened, or this one moved on
    draw();
  } catch (error) {
    if (version !== shownDetail) return;
    detail.append(el("p", { textContent: `${error.message}. Click the company to try again.` }));
  }
}

function criterion(c) {
  const quotes = c.citations.map((q) => el("blockquote", {}, `“${q.quote}” `, link(q.url)));
  return el("div", { className: "criterion" },
    el("div", { textContent: CRITERIA[c.name] }),
    el("div", { className: "dots", title: `${c.score} out of 3`, ariaLabel: `${c.score} out of 3`,
      role: "img", textContent: "●".repeat(c.score) + "○".repeat(3 - c.score) }),
    el("div", {}, c.reason, ...quotes));
}

function verdictParts(c) {
  const trust = c.confidence_details;
  const parts = [
    el("h2", { textContent: c.name }),
    el("p", { className: "facts" },
      el("span", { className: `verdict ${c.verdict}`, textContent: words(c.verdict) }),
      ` · route: ${words(c.route)} · score ${Math.round(c.score)} · confidence ${percent(c.confidence)}`),
    el("p", { textContent: c.reasoning }),
    c.cap_reason && el("p", { className: "note", textContent: c.cap_reason }),
    c.website_source && el("p", { className: "note",
      textContent: `Website found automatically: ${c.website_source}` }),
    el("h3", { textContent: "Ask them next" }),
    el("p", { textContent: c.follow_up_question }),
  ];
  for (const [side, data] of Object.entries(c.sides)) {
    parts.push(el("h3", {
      textContent: `As a ${words(side)}: ${words(data.level)}, ${Math.round(data.total)} of 100` }));
    parts.push(...data.criteria.map(criterion));
  }
  parts.push(el("h3", { textContent: "Signals" }), el("ul", {}, ...c.signals.map((s) =>
    el("li", { textContent: `${s.kind}: ${SIGNAL_STATUS[s.status]}, ${s.snippets} snippets${s.error ? ` (${s.error})` : ""}` }))));
  if (trust) {
    parts.push(el("h3", { textContent: "How confidence was calculated" }),
      el("ul", {}, ...Object.entries(trust.parts).map(([k, v]) =>
        el("li", { textContent: `${k}: ${percent(v)}` })),
      ...trust.limits.map((t) => el("li", { textContent: `Limited because ${t}` }))));
  }
  return parts.filter(Boolean);
}

// ---- Keeping up to date ----
// Often during a run, now and then otherwise, and not at all when nobody is looking. An open but
// forgotten tab must not keep the free database awake.
const ACTIVE_MS = 3000, IDLE_MS = 20000, IDLE_LIMIT_MS = 10 * 60 * 1000;
let timer = null, lastUse = Date.now(), refreshing = false, again = false, paused = false,
  seenRun = null;

async function refresh() {
  if (refreshing) {
    again = true;
    return;
  }
  refreshing = true;
  clearTimeout(timer);
  let wait = IDLE_MS;
  try {
    const status = await api("/status");
    render(status);
    if (isActive(status.run)) wait = ACTIVE_MS;
    // A run that ends while we watch counts as activity.
    if (isActive(status.run) || status.run?.id !== seenRun) lastUse = Date.now();
    seenRun = status.run?.id;
  } catch {
    setText("run-status", "Could not get an update. Trying again; a run is not affected by this.");
    wait = 8000;
  }
  refreshing = false;
  if (again) {
    again = false;
    refresh();
    return;
  }
  if (document.hidden) return;
  if (Date.now() - lastUse > IDLE_LIMIT_MS) {
    paused = true;
    setText("run-status", "Live updates are paused. Click anywhere to resume.");
    return;
  }
  timer = setTimeout(refresh, wait);
}

function used() {
  lastUse = Date.now();
  if (!paused) return;
  paused = false;
  refresh();
}
for (const event of ["pointerdown", "keydown"]) addEventListener(event, used);
document.addEventListener("visibilitychange", () => {
  clearTimeout(timer);
  if (document.hidden) return;
  paused = false;
  lastUse = Date.now();
  refresh();
});

async function startRun() {
  $("run").disabled = true;
  startingSoon = true;
  setText("run-status", "Checking the Sheet for new rows…");
  try {
    await api("/runs", { method: "POST" });
    startingSoon = false;
  } catch (error) {
    if (error.retryAfter > 0) {
      setText("run-status", "Runs can start once a minute. This one starts by itself in "
        + `${error.retryAfter} seconds.`);
      setTimeout(() => startingSoon && startRun(), (error.retryAfter + 1) * 1000);
      return;
    }
    startingSoon = false;
    $("run").disabled = false;
    setText("run-status", `${error.message}.`);
    return;  // the next regular update replaces this message
  }
  refresh();
}
$("run").addEventListener("click", startRun);

refresh();
