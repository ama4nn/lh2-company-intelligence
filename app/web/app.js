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
  const body = await response.json();
  if (!response.ok) throw new Error(body.detail || "Request failed");
  return body;
}

const percent = (n) => (n === null ? "–" : `${Math.round(n * 100)}%`);

async function loadCompanies() {
  const rows = await api("/companies");
  $("empty").hidden = rows.length > 0;
  $("companies").replaceChildren(...rows.map((c) => {
    const open = el("button", { type: "button", textContent: c.name });
    const row = el("tr", {},
      el("td", {}, open, el("small", { textContent: c.domain })),
      el("td", { className: `verdict ${c.verdict}`, textContent: words(c.verdict) }),
      el("td", { className: "wide", textContent: words(c.route) }),
      el("td", { className: "num", textContent: Math.round(c.score) }),
      el("td", { className: "num wide", textContent: percent(c.confidence) }));
    open.addEventListener("click", () => {
      document.querySelectorAll("tr.selected").forEach((r) => r.classList.remove("selected"));
      row.classList.add("selected");
      show(c.domain);
    });
    return row;
  }));
}

function criterion(c) {
  const quotes = c.citations.map((q) => el("blockquote", {}, `“${q.quote}” `, link(q.url)));
  return el("div", { className: "criterion" },
    el("div", { textContent: CRITERIA[c.name] }),
    el("div", { className: "dots", title: `${c.score} out of 3`, ariaLabel: `${c.score} out of 3`,
      role: "img", textContent: "●".repeat(c.score) + "○".repeat(3 - c.score) }),
    el("div", {}, c.reason, ...quotes));
}

async function show(domain) {
  const detail = $("detail");
  detail.replaceChildren(el("p", { className: "quiet", textContent: "Loading…" }));
  let c;
  try {
    c = await api(`/companies/${encodeURIComponent(domain)}`);
  } catch (error) {
    detail.replaceChildren(el("p", { textContent: error.message }));
    return;
  }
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
    el("li", { textContent: `${s.kind}: ${s.status}, ${s.snippets} snippets${s.error ? ` (${s.error})` : ""}` }))));
  if (trust) {
    parts.push(el("h3", { textContent: "How confidence was calculated" }),
      el("ul", {}, ...Object.entries(trust.parts).map(([k, v]) =>
        el("li", { textContent: `${k}: ${percent(v)}` })),
      ...trust.limits.map((t) => el("li", { textContent: `Limited because ${t}` }))));
  }
  detail.replaceChildren(...parts.filter(Boolean));
  if (matchMedia("(max-width: 860px)").matches) detail.scrollIntoView({ behavior: "smooth" });
}

// Polls only while a run is active, so an open tab does not keep the database awake.
async function follow(id) {
  const button = $("run");
  button.disabled = true;
  try {
    for (;;) {
      const run = await api(`/runs/${id}`);
      if (run.status === "completed" || run.status === "failed") {
        const s = run.summary;
        $("run-status").textContent = run.status === "failed" ? `Run ${id} failed`
          : `Run ${id}: ${s.done} done, ${s.pending} waiting, ${s.failed} failed`
            + (s.needs_website ? `, ${s.needs_website} need a website` : "");
        await loadCompanies();
        return;
      }
      $("run-status").textContent = `Run ${id} is ${run.status}. About a minute per company`;
      await new Promise((done) => setTimeout(done, 4000));
    }
  } catch (error) {
    $("run-status").textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

$("run").addEventListener("click", async () => {
  try {
    follow((await api("/runs", { method: "POST" })).run_id);
  } catch (error) {
    $("run-status").textContent = error.message;
  }
});

loadCompanies().catch((error) => { $("empty").hidden = false; $("empty").textContent = error.message; });
