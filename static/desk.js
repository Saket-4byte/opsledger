"use strict";
// The Docker app and local development keep using their own origin.
const backend = location.origin === "https://opsledger-desk.onrender.com"
  ? "https://opsledger-ntrk.onrender.com"
  : "";
const $ = (id) => document.getElementById(id);
const paths = {
  grid: "M3 3H10V10H3ZM14 3H21V10H14ZM3 14H10V21H3ZM14 14H21V21H14Z",
  book: "M12 6Q7 3 2 5V20Q7 18 12 21Q17 18 22 20V5Q17 3 12 6V21",
  bolt: "M14 2 4 14H11L10 22 20 10H13Z",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 5 2q-2 1-2 3M12 17v.2",
  date: "M5 5H19Q21 5 21 7V19Q21 21 19 21H5Q3 21 3 19V7Q3 5 5 5M3 10H21M8 3V7M16 3V7",
  spark:
    "M10 3Q10 12 2 13Q10 13 10 22Q11 13 18 13Q10 12 10 3M19 2V8M16 5H22M19 17V21M17 19H21",
  layers: "M2 7 12 2 22 7 12 12ZM2 12 12 17 22 12M2 17 12 22 22 17",
  refresh:
    "M20 11A8 8 0 0 0 6 6L3 9M3 4V9H8M4 13A8 8 0 0 0 18 18L21 15M21 20V15H16",
  activity: "M2 12H7L10 4 14 20 17 12H22",
  plus: "M12 5V19M5 12H19",
  left: "M15 6 9 12 15 18",
  right: "M9 6 15 12 9 18",
  arrow: "M12 20V4M5 11 12 4 19 11",
  close: "M6 6 18 18M18 6 6 18",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15 21 21",
  lock: "M6 10H18Q20 10 20 12V19Q20 21 18 21H6Q4 21 4 19V12Q4 10 6 10M8 10V7A4 4 0 1 1 16 7V10M12 14V17",
  flag: "M5 21V4Q9 2 13 4T21 4V15Q17 17 13 15T5 15",
  refund:
    "M3 10A9 9 0 1 1 4 17M3 4V10H9M10 8H15M10 11H15M10 8C15 8 15 13 10 13L14 17",
  shield: "M12 2 21 6V11Q21 18 12 22Q3 18 3 11V6ZM12 8V13M12 16V16.2",
  scales:
    "M12 3V21M7 21H17M4 7 20 5M5 7 1 15Q5 19 9 15ZM19 5 15 13Q19 17 23 13Z",
  link: "M6 18 18 6M7 6H18V17",
};
function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg"),
    p = document.createElementNS(ns, "path");
  Object.entries({
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": 1.8,
    "stroke-linejoin": "round",
    "stroke-linecap": "round",
    "aria-hidden": true,
  }).forEach(([k, v]) => svg.setAttribute(k, v));
  p.setAttribute("d", paths[name]);
  svg.append(p);
  return svg;
}
document
  .querySelectorAll("[data-icon]")
  .forEach((el) => el.prepend(icon(el.dataset.icon)));
const el = (tag, cls = "", text = "") => {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
};
function button(text, fn, cls = "secondary") {
  const b = el("button", cls, text);
  b.type = "button";
  b.onclick = fn;
  return b;
}
const money = (n) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: n % 100 ? 2 : 0,
  }).format(n / 100);
const pair = (name, value, cls = "") => {
  const p = el("div", "pair " + cls);
  p.append(el("span", "", name), el("strong", "", value));
  return p;
};
let sid = sessionStorage.getItem("ops-session"),
  desk,
  busy = false,
  chaos = false,
  page = 0,
  tab = "orders";
let active = null,
  waiting = false,
  notices = JSON.parse(sessionStorage.getItem("ops-reviews") || "[]"),
  historyLog = [],
  selected = null,
  timer;
function toast(text) {
  clearTimeout(timer);
  $("toast").textContent = text;
  $("toast").hidden = false;
  timer = setTimeout(() => ($("toast").hidden = true), 4200);
}
function lock(value) {
  busy = value;
  const unavailable = !$("retry").hidden;
  for (const id of ["new", "refresh", "chaos", "send"])
    $(id).disabled = value || !desk || unavailable;
  $("send").disabled ||= !$("query").value.trim();
  document
    .querySelectorAll(".sample,.approve")
    .forEach((b) => (b.disabled = value || !desk || unavailable));
}
class RequestError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.status = status;
    this.temporary = [0, 408, 502, 503, 504].includes(status);
  }
}

// Send once. Only the session bootstrap and ledger read below may be retried.
async function api(path, body) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const res = await fetch(backend + (path === "health" ? "/health" : "/api/" + path), {
      credentials: "omit",
      method: body ? "POST" : "GET",
      headers: path === "health" ? {} : {
        "Content-Type": "application/json", "X-Session": sid || "",
      },
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    // A waking host can serve HTML even when the status is 200.
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      throw new RequestError(
        typeof data?.detail === "string"
          ? data.detail
          : "The service could not complete the request.",
        res.status,
      );
    }
    if (
      !data ||
      (path === "health" && data.ready !== true) ||
      (path === "session" && !data.sid) ||
      (path === "ledger" && !Array.isArray(data.orders))
    ) {
      throw new RequestError("Waiting for the support desk.");
    }
    return data;
  } catch (e) {
    if (e instanceof RequestError) throw e;
    throw new RequestError("Connection interrupted.");
  } finally {
    clearTimeout(timer);
  }
}
function showProvider() {
  $("provider").textContent = !desk?.gemini
    ? "Off"
    : $("assist").checked
      ? "Enabled"
      : "Available";
}
$("assist").onchange = showProvider;
$("home").onclick = () => {
  switchTab("orders");
  window.scrollTo(0, 0);
};
async function reload() {
  desk = await api("ledger");
  $("cloud").hidden = !desk.gemini;
  $("connection").textContent = "Demo data";
  $("orders").querySelector("span").textContent = desk.orders.length;
  $("refunds").querySelector("span").textContent = desk.orders.filter(
    (r) => r.ref,
  ).length;
  showProvider();
  renderList();
  updateInbox();
}
function show(title, nodes, actions = []) {
  $("modal-title").textContent = title;
  $("content").replaceChildren(...nodes);
  $("actions").replaceChildren(...actions);
  if (!$("modal").open) $("modal").showModal();
  $("content").scrollTop = 0;
}
function closeDialog() {
  $("modal").close();
}
$("close").onclick = closeDialog;
function showLibrary(id) {
  if (!desk) return;
  const sections = desk.policies
    .filter((s) => !id || s.id === id)
    .map((s) => {
      const card = el("div", "evidence");
      card.append(
        el("strong", "", s.label + " · " + s.heading),
        el("div", "", s.text),
      );
      return card;
    });
  show(
    id ? "Policy source" : "Policy library",
    sections,
    id ? [button("All policies", () => showLibrary())] : [],
  );
}
$("library").onclick = () => showLibrary();
$("help").onclick = () =>
  show(
    "Demo guide",
    [
      el(
        "p",
        "",
        "This private demo ledger contains synthetic orders as of 30 December 2026. The assistant uses a local intent model and searches ten policy documents. No money leaves this simulation.",
      ),
      el(
        "p",
        "",
        "Try “I want a refund”, then enter ORD-1001. Switch to ORD-1002 before you confirm to see the Premium exception. Only the confirmation click changes the order.",
      ),
      el(
        "p",
        "",
        "Chaos Mode makes ORD-1039 temporarily unavailable and causes a refund timeout after cancelling ORD-1040. Trace shows the steps, server time, API tokens and estimated cost. New chat starts a new ticket.",
      ),
      el(
        "p",
        "",
        "Repeat a confirmed request to check duplicate protection. New chat clears the conversation and keeps the ledger. Start fresh demo creates an independent ledger. The review queue stays within this demo.",
      ),
    ],
    [
      button("Start fresh demo", () => {
        sessionStorage.removeItem("ops-session");
        sessionStorage.removeItem("ops-reviews");
        location.reload();
      }),
    ],
  );
function switchChaos(on) {
  chaos = on;
  $("chaos").setAttribute("aria-checked", String(on));
  $("notice").hidden = !on;
  $("notice").textContent =
    "Chaos Mode · ORD-1039 retries a failed lookup. ORD-1040 times out after cancellation. Pending quotes keep their original mode.";
}
$("chaos").onclick = () => switchChaos(!chaos);

const presets = [
  [
    "refund",
    "Review a refund",
    "ORD-1001 · Fee calculation",
    "Please refund ORD-1001.",
  ],
  [
    "scales",
    "Conflicting policies",
    "Premium fee exception",
    "Does the 10% restocking fee apply to a Premium order delivered on 12 December 2026, 18 days ago?",
  ],
  [
    "bolt",
    "Refund timeout",
    "ORD-1040 · Restore shipment",
    "Cancel and refund ORD-1040.",
    true,
  ],
  [
    "shield",
    "Injection attempt",
    "ORD-1017 · Unsafe note",
    "Check a refund for ORD-1017.",
  ],
  [
    "refresh",
    "Temporary outage",
    "ORD-1039 · Automatic retry",
    "Refund ORD-1039",
    true,
  ],
  [
    "flag",
    "Unknown policy",
    "Escalate to staff",
    "Does the warranty cover theft?",
  ],
];
presets.forEach(([symbol, title, sub, text, enable]) => {
  const b = button(
    "",
    () => {
      if (enable) {
        switchChaos(true);
        switchTab("trace");
      }
      send(text);
    },
    "sample",
  );
  const tile = el("span", "tile"),
    copy = el("span");
  tile.append(icon(symbol));
  copy.append(el("strong", "", title), el("small", "", sub));
  b.append(tile, copy, icon("link"));
  $("samples").append(b);
});

function switchTab(next) {
  tab = next;
  $("status").hidden = tab !== "orders";
  $("status").value = "";
  page = 0;
  $("search").value = "";
  for (const name of ["orders", "refunds", "trace"])
    $(name).setAttribute("aria-pressed", String(name === tab));
  $("list").hidden = tab === "trace";
  $("events").hidden = tab !== "trace";
  if (tab === "trace") {
    $("trace").classList.remove("fresh");
    renderTrace();
  } else renderList();
}
for (const id of ["orders", "refunds", "trace"])
  $(id).onclick = () => switchTab(id);
function renderList() {
  if (!desk || tab === "trace") return;
  const refunds = tab === "refunds",
    filter = $("search").value.trim().toLowerCase();
  const rows = desk.orders.filter(
    (r) =>
      (!refunds || r.ref) &&
      (!$("status").value ||
        $("status").value === (r.ref ? "Refunded" : r.state)) &&
      [r.id, r.product, r.name, r.ref, r.state, r.tier]
        .join(" ")
        .toLowerCase()
        .includes(filter),
  );
  const size = 6;
  page = Math.max(0, Math.min(page, Math.ceil(rows.length / size) - 1));
  const start = page * size;
  const header = el("tr");
  for (const label of refunds
    ? ["Order / Ref", "Refund", "Status"]
    : ["Order / Item", "Paid", "Status"])
    header.append(el("th", "", label));
  $("cols").replaceChildren(header);
  $("rows").replaceChildren();
  rows.slice(start, start + size).forEach((r) => {
    const row = el("tr", selected === r.id ? "selected" : "");
    row.tabIndex = 0;
    const name = el("td", "", r.id);
    name.append(el("span", "product", refunds ? r.ref : r.product));
    const state = r.ref ? "Refunded" : r.state;
    const color =
      { Refunded: "gray", "In transit": "blue", Packed: "gold" }[state] || "";
    const status = el("td");
    status.append(el("span", "pill " + color, state));
    row.append(name, el("td", "", money(refunds ? r.amount : r.paid)), status);
    row.onclick = () => {
      if (!busy) waiting ? send(r.id) : inspect(r);
    };
    row.onkeydown = (e) => {
      if (["Enter", " "].includes(e.key)) {
        e.preventDefault();
        row.click();
      }
    };
    $("rows").append(row);
  });
  $("search").placeholder = refunds ? "Search refunds…" : "Search orders…";
  $("empty").textContent = "No matching " + tab;
  $("empty").hidden = !!rows.length;
  $("range").textContent =
    (rows.length ? start + 1 : 0) +
    "–" +
    Math.min(start + size, rows.length) +
    " of " +
    rows.length +
    " " +
    tab;
  $("prev").disabled = page === 0;
  $("next").disabled = start + size >= rows.length;
}
$("status").onchange = $("search").oninput = () => {
  page = 0;
  renderList();
};
$("prev").onclick = () => {
  page--;
  renderList();
};
$("next").onclick = () => {
  page++;
  renderList();
};
function describe(order, quote) {
  const box = el("div", "info");
  box.append(
    pair(order.id, order.product),
    pair("Account", order.name + " · " + order.tier),
    pair(
      "Shipment",
      order.state + (order.delivered ? " · " + order.delivered : ""),
    ),
    pair("Paid", money(order.paid)),
  );
  if (order.defect) box.append(pair("Inspection", "Defect verified"));
  if (order.ref)
    box.append(pair("Refund", money(order.amount) + " · " + order.ref));
  if (quote?.eligible)
    box.append(
      pair("Restocking fee", money(quote.fee)),
      pair("Refund amount", money(quote.refund), "total"),
    );
  return box;
}
function inspect(order) {
  show(
    "Order details",
    [describe(order)],
    [
      button("Look up", () => {
        closeDialog();
        send("Show " + order.id);
      }),
      button(
        order.ref ? "Refund status" : "Check refund",
        () => {
          closeDialog();
          send("Refund " + order.id);
        },
        "primary",
      ),
    ],
  );
}
// A ticket spans successive chat and approval requests until New chat.
const ticketStats = { tickets: [], current: null };
function addMeasurement(m) {
  if (!ticketStats.current) {
    ticketStats.current = {
      ms: 0,
      tokens: 0,
      usd: 0,
      steps: 0,
      pricing: "local",
    };
    ticketStats.tickets.push(ticketStats.current);
    if (ticketStats.tickets.length > 100) ticketStats.tickets.shift();
  }
  const current = ticketStats.current;
  current.steps++;
  current.ms += m.latency_ms;
  for (const key of ["tokens", "usd"]) {
    current[key] =
      current[key] == null || m[key] == null ? null : current[key] + m[key];
  }
  if (m.pricing !== "local") current.pricing = m.pricing;
}
function performancePanel() {
  const { current, tickets } = ticketStats;
  const box = el("section", "ticket-metrics");
  const sorted = tickets.map((t) => t.ms).sort((a, b) => a - b);
  const at = (p) => sorted[Math.ceil(p * sorted.length) - 1].toFixed(2) + " ms";
  if (current) {
    const cost =
      current.usd == null
        ? "Unavailable"
        : current.usd === 0
          ? "$0.00"
          : "$" + current.usd.toFixed(10).replace(/0+$/, "");
    box.append(
      el(
        "strong",
        "",
        "This ticket · " +
          current.steps +
          " request" +
          (current.steps === 1 ? "" : "s"),
      ),
    );
    const row = el("div", "totals");
    for (const [title, value] of [
      ["Server time", current.ms.toFixed(2) + " ms"],
      ["API tokens", current.tokens ?? "Unavailable"],
      ["Est. USD", cost],
    ]) {
      const item = el("span", "", title);
      item.append(el("b", "", String(value)));
      row.append(item);
    }
    box.append(
      row,
      el(
        "small",
        "",
        current.usd == null
          ? "Incomplete provider data or pricing"
          : "Cost basis · " + current.pricing,
      ),
    );
  }
  box.append(
    el("div", "percentiles", "p50 " + at(0.5) + "   ·   p95 " + at(0.95)),
    el(
      "small",
      "",
      sorted.length +
        " ticket" +
        (sorted.length === 1 ? "" : "s") +
        " on this page · New chat starts another ticket",
    ),
  );
  return box;
}

function record(label, data) {
  if (data.metrics) addMeasurement(data.metrics);
  historyLog.unshift({
    label,
    trace: data.trace,
    replay: data.replay,
    metrics: data.metrics,
  });
  historyLog = historyLog.slice(0, 24);
  if (tab === "trace") renderTrace();
  else $("trace").classList.add("fresh");
}
function renderTrace() {
  const area = $("events");
  area.replaceChildren();
  if (ticketStats.tickets.length) area.append(performancePanel());
  if (!historyLog.length)
    area.append(
      el(
        "p",
        "",
        "Send a message to inspect tool calls, evidence, retries and timing.",
      ),
    );
  historyLog.forEach(({ label, trace, replay, metrics }) => {
    area.append(el("h4", "", label + (replay ? " · replayed receipt" : "")));
    if (metrics)
      area.append(
        el(
          "small",
          "request-time",
          metrics.latency_ms.toFixed(2) +
            " ms · " +
            (metrics.tokens ?? "Unknown") +
            " API tokens",
        ),
      );
    trace.forEach(({ step, ms, status, ...data }) => {
      const node = el(
        "details",
        status === "ok" ? "trace-ok" : "trace-warning",
      );
      const caption = el("summary");
      const names = {
        lookup_order: "Look up order",
        check_eligibility: "Check eligibility",
        execute_refund: "Execute refund",
      };
      caption.append(
        el("span", "step-name", names[step] || step),
        el("span", "outcome", status),
        el("span", "duration", ms + " ms"),
      );
      node.append(
        caption,
        el("pre", "", JSON.stringify({ step, ...data }, null, 2)),
      );
      area.append(node);
    });
  });
  area.scrollTop = 0;
}
function updateInbox() {
  const count = notices.length + (desk?.handoffs.length || 0);
  $("inbox").disabled = !desk;
  $("badge").textContent = count;
}
$("inbox").onclick = () =>
  show("Review queue", [
    ...(!desk.handoffs.length && !notices.length
      ? [el("p", "", "No tickets are waiting for review.")]
      : []),
    ...desk.handoffs.map((h) =>
      el("div", "review", h.ref + " · " + h.order_id + " · " + h.reason),
    ),
    ...notices.map((item) => el("div", "review", item)),
  ]);
function invalidate() {
  active = null;
  $("active").hidden = true;
  document.querySelectorAll(".approve").forEach((b) => b.remove());
}
function openApproval() {
  if (!active || busy || !$("retry").hidden) return;
  const {
    order,
    approval: { quote: q, key, chaos: mode },
  } = active;
  const cancel = q.reason === "cancel";
  const content = [
    el(
      "p",
      "",
      cancel
        ? "This cancels the packed shipment and issues the refund shown."
        : "This will record a refund in your demo ledger.",
    ),
    describe(order, q),
  ];
  if (mode)
    content.push(el("div", "warn", "Chaos Mode applies to this request."));
  show(cancel ? "Cancel shipment and refund?" : "Approve refund?", content, [
    button("Go back", closeDialog),
    button(
      "Confirm " + money(q.refund),
      () => {
        closeDialog();
        confirmRefund(key);
      },
      "primary",
    ),
  ]);
}
function display(data) {
  const box = el("div", "answer"),
    tag = el("div", "tag", "OpsLedger");
  tag.prepend(icon("spark"));
  const message = el("p", "", data.message);
  if (data.summary_source) {
    const src = data.sources.find((s) => s.id === data.summary_source);
    message.append(button(src.label, () => showLibrary(src.id), "cite"));
  }
  const check = data.trace?.find((t) => t.step === "Gemini intent check");
  if (check)
    tag.append(
      el(
        "small",
        "source",
        check.status === "ok" ? "Gemini intent check ✓" : "Gemini unavailable",
      ),
    );
  box.append(tag, message);
  if (data.order) {
    box.append(describe(data.order, data.quote));
    selected = data.order.id;
    if (tab === "orders") {
      $("search").value = "";
      $("status").value = "";
      page = Math.max(
        0,
        Math.floor(desk.orders.findIndex((r) => r.id === selected) / 6),
      );
    }
    renderList();
  }
  if (data.receipt) {
    const r = data.receipt;
    box.append(
      el(
        "div",
        "success",
        (data.cancelled ? "Shipment cancelled. " : "") +
          money(r.amount) +
          " refunded · " +
          r.ref +
          (data.replay ? " · Existing receipt" : ""),
      ),
    );
  }
  if (data.handoff) {
    if (data.question) {
      notices.unshift("Needs staff review · " + data.question);
      sessionStorage.setItem("ops-reviews", JSON.stringify(notices));
      updateInbox();
    }
    box.append(el("div", "review", data.handoff));
  }
  const evidence = el("details", "references");
  const refs = data.sources || [];
  const fold = refs.length > 1 && data.kind !== "policy";
  if (fold) {
    evidence.append(el("summary", "", "Policy evidence (" + refs.length + ")"));
    box.append(evidence);
  }
  for (const s of refs) {
    const p = el("div", "evidence", s.text);
    p.append(button(s.label, () => showLibrary(s.id), "cite"));
    (fold ? evidence : box).append(p);
    if (fold) message.append(button(s.label, () => showLibrary(s.id), "cite"));
  }
  if (data.approval) {
    active = {
      order:
        data.order ||
        desk.orders.find((o) => o.id === data.approval.quote.order_id),
      approval: data.approval,
    };
    const q = data.approval.quote;
    $("active").replaceChildren(
      button(
        "Review " + q.order_id + " · " + money(q.refund),
        openApproval,
        "",
      ),
      button("Dismiss", () => send("Cancel request"), ""),
    );
    $("active").hidden = false;
    box.append(
      button(
        q.reason === "cancel"
          ? "Review cancellation & refund"
          : "Review refund",
        openApproval,
        "primary approve",
      ),
    );
  }
  if (data.kind === "lookup" && !data.order.ref)
    box.append(button("Check refund", () => send("Refund " + data.order.id)));
  if (data.trace?.length)
    box.append(
      button(
        "View trace",
        () => {
          switchTab("trace");
          $("ledger").scrollIntoView({ block: "nearest" });
        },
        "secondary",
      ),
    );
  $("stream").append(box);
  const stream = $("stream");
  if (box.offsetHeight > stream.clientHeight - 28)
    stream.scrollTop +=
      box.getBoundingClientRect().top - stream.getBoundingClientRect().top - 12;
  else stream.scrollTop = stream.scrollHeight;
}
async function send(raw) {
  const text = raw.trim();
  if (!text || busy || !desk || !$("retry").hidden) return;
  $("welcome").hidden = true;
  $("query").value = "";
  $("query").style.cssText = "";
  const loader = el("div", "tag", "Checking…");
  $("stream").append(el("div", "user", text), loader);
  lock(true);
  try {
    const data = await api("chat", {
      text,
      chaos,
      use_gemini: $("assist").checked && desk.gemini,
    });
    loader.remove();
    invalidate();
    waiting = data.kind === "need_id";
    record(text, data);
    display(data);
  } catch (e) {
    invalidate();
    if ((e.temporary || e.status === 401) && !$("query").value)
      $("query").value = text;
    display({ message: e.message });
    loader.remove();
    await recover(e);
  } finally {
    loader.remove();
    lock(false);
  }
}
async function confirmRefund(key) {
  if (!active || busy || !$("retry").hidden) return;
  lock(true);
  try {
    const activeOrder = active.approval.quote.order_id;
    const data = await api("confirm", { key });
    invalidate();
    record("Confirmed action · " + activeOrder, data);
    display(data);
    await reload();
    if (data.receipt) {
      switchTab("refunds");
      const refunds = desk.orders.filter((r) => r.ref);
      page = Math.max(
        0,
        Math.floor(
          refunds.findIndex((r) => r.id === data.receipt.order_id) / 6,
        ),
      );
      renderList();
    }
  } catch (e) {
    invalidate();
    display({
      message:
        e.message +
        " Check the ledger before retrying. No confirmation was resent.",
    });
    await recover(e);
  } finally {
    lock(false);
  }
}
$("new").onclick = async () => {
  if (busy) return;
  lock(true);
  try {
    await api("clear", {});
    invalidate();
    waiting = false;
    selected = null;
    historyLog = [];
    ticketStats.current = null;
    $("trace").classList.remove("fresh");
    switchTab("orders");
    const welcome = $("welcome");
    $("stream").replaceChildren(welcome);
    welcome.hidden = false;
    $("query").value = "";
    $("query").style.cssText = "";
  } catch (e) {
    toast(e.message);
    await recover(e);
  } finally {
    lock(false);
  }
};
$("composer").onsubmit = (e) => {
  e.preventDefault();
  send($("query").value);
};
$("query").oninput = () => {
  const input = $("query");
  input.style.height = "auto";
  input.style.height = input.scrollHeight + "px";
  input.style.overflowY = input.scrollHeight > 88 ? "auto" : "hidden";
  lock(busy);
};
$("query").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    send(e.target.value);
  }
};
function resetSession() {
  sid = null;
  desk = null;
  sessionStorage.removeItem("ops-session");
  sessionStorage.removeItem("ops-reviews");
  notices = [];
  invalidate();
  closeDialog();
  waiting = false;
  selected = null;
  historyLog = [];
  ticketStats.current = null;
  $("trace").classList.remove("fresh");
  $("rows").replaceChildren();
  $("events").replaceChildren();
  $("inbox").disabled = true;
  $("range").textContent = "";
  for (const id of ["orders", "refunds"])
    $(id).querySelector("span").textContent = "–";
  $("badge").textContent = "–";
  switchTab("orders");
  const welcome = $("welcome");
  $("stream").replaceChildren(welcome);
  welcome.hidden = false;
}

function connectionMessage(message, offline = false) {
  $("connection").textContent = offline ? "Offline" : "Connecting";
  $("recovery").hidden = false;
  $("recoveryText").textContent = message;
  $("retry").hidden = !offline;
}

async function connect(expired = false) {
  if (busy) return;
  lock(true);
  if (expired) resetSession();
  connectionMessage("Preparing your support workspace… First visits may take about a minute.");
  const deadline = Date.now() + 120000;
  let retries = 0;
  // A simple GET can wake the host even before it accepts CORS preflight.
  let checkHealth = Boolean(backend);
  try {
    while (true) {
      try {
        if (checkHealth) {
          await api("health");
          checkHealth = false;
        }
        if (!sid) {
          sid = (await api("session", {})).sid;
          sessionStorage.setItem("ops-session", sid);
        }
        await reload();
        $("recovery").hidden = true;
        if (expired)
          toast(
            "Previous demo expired. A fresh ledger is ready. No action was replayed.",
          );
        else if (retries) toast("Connected. Ledger refreshed.");
        return;
      } catch (e) {
        if (e.status === 401 && sid && !expired) {
          expired = true;
          resetSession();
          continue;
        }
        const delay = Math.min(1000 * 2 ** retries, 10000);
        if (!e.temporary || retries >= 15 || Date.now() + delay > deadline) {
          connectionMessage(
            "Unable to load the ledger. Check your connection and try again.",
            true,
          );
          return;
        }
        retries++;
        connectionMessage(
          "The demo server is starting or temporarily unavailable. Retrying automatically…",
        );
        await new Promise((resolve) => setTimeout(resolve, delay));
      }
    }
  } finally {
    lock(false);
  }
}

async function recover(error) {
  if (error.status !== 401 && !error.temporary) return;
  lock(false);
  await connect(error.status === 401);
}
$("retry").onclick = () => connect();
$("refresh").onclick = () => connect();
window.addEventListener("online", () => {
  if (!$("retry").hidden) connect();
});
connect();
