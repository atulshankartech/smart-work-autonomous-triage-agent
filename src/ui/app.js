"use strict";

const SAMPLES = {
  outage: {
    raw_input:
      "Production checkout API returning 503 timeouts for customers after yesterday's deploy.\nAlso auth token refresh throws null exception sometimes.\nNeed to fix it ASAP.",
    context: "Production environment; no confirmed reproduction steps yet.",
    environment: "production",
  },
  feature: {
    raw_input:
      "Add CSV export to the admin billing dashboard and run an alter table migration to store export logs.",
    context: "Zero downtime required and no schema change allowed during release freeze.",
    environment: "production",
  },
  checklist: {
    raw_input:
      "[ ] 1. Run billing database schema migration\n[ ] 2. Update login key rotation script\n[ ] 3. Fix typo in README guide\n[ ] 4. Deploy to prod and verify",
    context: "Must preserve rollback capability and pass automated tests.",
    environment: "production",
  },
  security: {
    raw_input:
      "Security scanner detected auth bypass vulnerability in JWT token validation in production API.\nRotate signing keys and patch token parser.",
    context: "Active production exposure; notify stakeholders.",
    environment: "production",
  },
};

const SEVERITY_ICONS = {
  P0: "🔴 P0 (Critical)",
  P1: "🟠 P1 (High)",
  P2: "🟡 P2 (Medium)",
  P3: "🟢 P3 (Low)",
};

let lastResult = null;

function clearNode(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function badge(label, variant) {
  const s = document.createElement("span");
  s.className = variant ? `badge ${variant}` : "badge";
  s.textContent = label;
  return s;
}

function td(text) {
  const cell = document.createElement("td");
  cell.textContent = text;
  return cell;
}

function announce(message) {
  document.getElementById("action-status").textContent = message;
}

async function fetchHealth() {
  const el = document.getElementById("engine-status");
  try {
    const res = await fetch("/api/health");
    if (!res.ok) throw new Error();
    const data = await res.json();
    el.textContent = `Engine: ${data.engine_label}`;
  } catch {
    el.textContent = "Engine: Offline";
  }
}

function renderTrace(data) {
  const stageList = document.getElementById("stage-trace-list");
  clearNode(stageList);
  data.execution_trace.forEach((step) => {
    const li = document.createElement("li");
    li.className = "item-box";
    const head = document.createElement("div");
    head.className = "meta-badges";
    const strong = document.createElement("strong");
    strong.textContent = step.title;
    head.appendChild(strong);
    head.appendChild(badge(step.component));
    head.appendChild(badge(`Engine: ${step.engine}`));
    head.appendChild(badge(`${step.duration_ms} ms`, "badge-low"));
    li.appendChild(head);
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = step.summary;
    li.appendChild(p);
    stageList.appendChild(li);
  });

  const tbody = document.getElementById("tool-trace-body");
  clearNode(tbody);
  data.tool_trace.forEach((rec) => {
    const tr = document.createElement("tr");
    tr.appendChild(td(rec.tool));
    tr.appendChild(td(rec.task_id));
    tr.appendChild(td(rec.reason_chosen));
    tr.appendChild(td(rec.output_summary));
    tr.appendChild(td(`${rec.duration_ms} ms`));
    tr.appendChild(td(rec.status));
    tbody.appendChild(tr);
  });
}

function renderPlanner(planner) {
  document.getElementById("planner-summary").textContent = planner.reasoning;
  const cycleEl = document.getElementById("cycle-warning");
  if (planner.cycles_detected.length > 0) {
    cycleEl.textContent = planner.cycles_detected.join(" ");
    cycleEl.hidden = false;
  } else {
    cycleEl.hidden = true;
  }

  const list = document.getElementById("subtasks-list");
  clearNode(list);
  planner.sub_tasks.forEach((task) => {
    const li = document.createElement("li");
    li.className = "item-box";
    const row = document.createElement("div");
    row.className = "meta-badges";
    const title = document.createElement("strong");
    title.textContent = `${task.id}: ${task.title}`;
    row.appendChild(title);
    row.appendChild(badge(task.category));
    row.appendChild(badge(`Tools: ${task.assigned_tools.length}`));
    li.appendChild(row);
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = task.description;
    li.appendChild(p);
    if (task.dependencies.length > 0) {
      const deps = document.createElement("p");
      deps.className = "help-small";
      deps.textContent = `Depends on: ${task.dependencies.join(", ")}`;
      li.appendChild(deps);
    }
    list.appendChild(li);
  });
}

function renderAlertList(panelId, listId, items) {
  const panel = document.getElementById(panelId);
  const list = document.getElementById(listId);
  clearNode(list);
  if (!items || items.length === 0) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  items.forEach((text) => {
    const li = document.createElement("li");
    li.textContent = text;
    list.appendChild(li);
  });
}

function renderTriage(triage) {
  document.getElementById("triage-summary").textContent = triage.summary;
  renderAlertList("contradictions-panel", "contradictions-list", triage.contradictions);
  renderAlertList("gaps-panel", "gaps-list", triage.flagged_gaps);
  renderAlertList("unknown-panel", "unknown-list", triage.undetermined_items);

  const tbody = document.getElementById("triage-table-body");
  clearNode(tbody);
  const artifacts = [];

  triage.items.forEach((item) => {
    const tr = document.createElement("tr");
    tr.appendChild(td(`${item.sub_task_id}: ${item.title}`));

    const sevCell = document.createElement("td");
    sevCell.appendChild(badge(SEVERITY_ICONS[item.severity] || item.severity, `badge-${item.severity.toLowerCase()}`));
    tr.appendChild(sevCell);

    tr.appendChild(td(`${Math.round(item.confidence * 100)}%`));
    tr.appendChild(td(item.why_priority));
    tr.appendChild(td(`Risk: ${item.risk_level}. ${item.mitigations.join(" ")}`));
    tr.appendChild(td(item.assumptions.join(" ")));
    tr.appendChild(td(item.recommended_owner));
    tbody.appendChild(tr);

    (item.artifacts || []).forEach((art) => artifacts.push(art));
  });

  const artContainer = document.getElementById("artifacts-container");
  const artGrid = document.getElementById("artifacts-grid");
  clearNode(artGrid);
  if (artifacts.length === 0) {
    artContainer.hidden = true;
  } else {
    artContainer.hidden = false;
    artifacts.forEach((art) => {
      const card = document.createElement("div");
      card.className = "diff-card";
      const h = document.createElement("strong");
      h.textContent = `${art.title} (${art.tool_name})`;
      const pre = document.createElement("pre");
      pre.className = "artifact-pre";
      pre.textContent = art.content;
      card.appendChild(h);
      card.appendChild(pre);
      artGrid.appendChild(card);
    });
  }
}

function renderRefiner(refiner) {
  document.getElementById("refiner-summary").textContent = refiner.final_summary;

  const diffBody = document.getElementById("diff-table-body");
  clearNode(diffBody);
  refiner.self_correction_diff.forEach((entry) => {
    const tr = document.createElement("tr");
    tr.appendChild(td(entry.target));
    tr.appendChild(td(entry.before));
    tr.appendChild(td(entry.after));
    tr.appendChild(td(entry.why));
    diffBody.appendChild(tr);
  });

  const checklist = document.getElementById("checklist-list");
  clearNode(checklist);
  refiner.checklist.forEach((step) => {
    const li = document.createElement("li");
    li.className = "item-box";

    const label = document.createElement("label");
    label.className = "check-item-label";
    const cb = document.createElement("input");
    cb.type = "checkbox";

    const body = document.createElement("div");
    const row = document.createElement("div");
    row.className = "meta-badges";
    const title = document.createElement("strong");
    title.textContent = `${step.id}: ${step.title}`;
    row.appendChild(title);
    row.appendChild(badge(SEVERITY_ICONS[step.priority] || step.priority, `badge-${step.priority.toLowerCase()}`));
    row.appendChild(badge(step.owner));
    if (step.requires_approval) {
      row.appendChild(badge("Human Approval Required", "badge-high"));
    }

    body.appendChild(row);
    const p1 = document.createElement("p");
    p1.className = "muted";
    p1.textContent = step.action;
    body.appendChild(p1);

    if (step.requires_approval && step.approval_reason) {
      const reason = document.createElement("p");
      reason.className = "help-small";
      reason.textContent = `Approval required because: ${step.approval_reason}`;
      body.appendChild(reason);
    }

    const p2 = document.createElement("p");
    p2.className = "help-small";
    p2.textContent = `Verification: ${step.verification} | Done: ${step.done_criteria}`;
    body.appendChild(p2);

    label.appendChild(cb);
    label.appendChild(body);
    li.appendChild(label);
    checklist.appendChild(li);
  });
}

function renderDelta(delta) {
  const box = document.getElementById("plan-delta-box");
  const list = document.getElementById("plan-delta-list");
  clearNode(list);
  if (!delta) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  [
    `New information: ${delta.new_information}`,
    `Affected tasks: ${delta.affected_task_ids.join(", ") || "None"}`,
    `Added: ${delta.added.join("; ") || "None"}`,
    `Removed: ${delta.removed.join("; ") || "None"}`,
    `Reprioritized: ${delta.reprioritized.join("; ") || "None"}`,
    `Reasons: ${delta.reasons.join(" ")}`,
  ].forEach((line) => {
    const li = document.createElement("li");
    li.textContent = line;
    list.appendChild(li);
  });
}

function renderAll(data) {
  lastResult = data;
  document.getElementById("challenge-tag").textContent = data.challenge;
  document.getElementById("engine-tag").textContent = `Engine: ${data.engine_label}`;
  document.getElementById("autonomy-tag").textContent = `Autonomy: ${data.autonomy_level}`;

  const fallback = document.getElementById("fallback-note");
  if (data.fallback_reason) {
    fallback.textContent = data.fallback_reason;
    fallback.hidden = false;
  } else {
    fallback.hidden = true;
  }

  renderTrace(data);
  renderPlanner(data.planner);
  renderTriage(data.triage);
  renderRefiner(data.refiner);
  renderDelta(data.plan_delta);

  const region = document.getElementById("results-region");
  region.hidden = false;
  if (data.plan_delta) {
    document.getElementById("plan-delta-heading").focus();
    announce(`Replan complete. ${data.plan_delta.affected_task_ids.length} task(s) affected.`);
  } else {
    document.getElementById("results-heading").focus();
    announce(`Triage complete using ${data.engine_label} engine.`);
  }
}

async function readJson(res) {
  try {
    return await res.json();
  } catch {
    return {};
  }
}

function toMarkdown(data) {
  const lines = [
    `# Smart Task & Bug Triage Report (${data.challenge})`,
    `- **Engine:** ${data.engine_label}`,
    `- **Autonomy:** ${data.autonomy_level}`,
    "",
    "## Final Execution Checklist",
  ];
  data.refiner.checklist.forEach((step) => {
    lines.push(`- [ ] **${step.id} [${step.priority}] ${step.title}** (${step.owner}): ${step.action}`);
  });
  return lines.join("\n");
}

function downloadFile(filename, content, mime) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function init() {
  fetchHealth();

  const rawInput = document.getElementById("raw-input");
  const contextInput = document.getElementById("context-input");
  const envSelect = document.getElementById("env-select");
  const autonomySelect = document.getElementById("autonomy-select");
  const preferLive = document.getElementById("prefer-live");
  const errorBox = document.getElementById("form-error");
  const submitBtn = document.getElementById("submit-btn");

  document.querySelectorAll("[data-scenario]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const s = SAMPLES[btn.dataset.scenario];
      if (!s) return;
      rawInput.value = s.raw_input;
      contextInput.value = s.context;
      envSelect.value = s.environment;
      rawInput.focus();
    });
  });

  document.getElementById("dark-toggle").addEventListener("click", (e) => {
    const active = document.documentElement.classList.toggle("theme-dark");
    e.currentTarget.setAttribute("aria-pressed", String(active));
  });

  document.getElementById("contrast-toggle").addEventListener("click", (e) => {
    const active = document.documentElement.classList.toggle("theme-contrast");
    e.currentTarget.setAttribute("aria-pressed", String(active));
  });

  document.getElementById("toggle-trace-btn").addEventListener("click", (e) => {
    const container = document.getElementById("trace-container");
    const expanded = e.currentTarget.getAttribute("aria-expanded") === "true";
    e.currentTarget.setAttribute("aria-expanded", String(!expanded));
    e.currentTarget.textContent = expanded ? "Expand Trace" : "Collapse Trace";
    container.hidden = expanded;
  });

  document.getElementById("export-md-btn").addEventListener("click", () => {
    if (!lastResult) return;
    downloadFile("triage-report.md", toMarkdown(lastResult), "text/markdown");
    announce("Exported Markdown report.");
  });

  document.getElementById("export-json-btn").addEventListener("click", () => {
    if (!lastResult) return;
    downloadFile("triage-report.json", JSON.stringify(lastResult, null, 2), "application/json");
    announce("Exported JSON report.");
  });

  document.getElementById("copy-plan-btn").addEventListener("click", async () => {
    if (!lastResult) return;
    const btn = document.getElementById("copy-plan-btn");
    let message = "Copied!";
    try {
      if (!navigator.clipboard) throw new Error("Clipboard unavailable");
      await navigator.clipboard.writeText(toMarkdown(lastResult));
      announce("Checklist copied to clipboard.");
    } catch {
      message = "Copy blocked - use Export";
      announce("Could not access the clipboard. Use Export Markdown instead.");
    }
    btn.textContent = message;
    setTimeout(() => {
      btn.textContent = "Copy Checklist";
    }, 2000);
  });

  document.getElementById("triage-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    errorBox.hidden = true;
    submitBtn.disabled = true;
    submitBtn.textContent = "Running Agent...";
    try {
      const res = await fetch("/api/triage", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          raw_input: rawInput.value,
          context: contextInput.value,
          environment: envSelect.value,
          autonomy_level: autonomySelect.value,
          prefer_live_llm: preferLive.checked,
        }),
      });
      const data = await readJson(res);
      if (!res.ok) {
        errorBox.textContent = data.error || `Request failed (HTTP ${res.status}).`;
        errorBox.hidden = false;
        return;
      }
      renderAll(data);
    } catch {
      errorBox.textContent = "Network error contacting server.";
      errorBox.hidden = false;
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Run 4-Stage Autonomous Agent";
    }
  });

  document.getElementById("replan-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const replanErr = document.getElementById("replan-error");
    const replanBtn = document.getElementById("replan-btn");
    replanErr.hidden = true;
    replanBtn.disabled = true;
    replanBtn.textContent = "Replanning...";
    try {
      const res = await fetch("/api/replan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          raw_input: rawInput.value,
          context: contextInput.value,
          environment: envSelect.value,
          autonomy_level: autonomySelect.value,
          prefer_live_llm: preferLive.checked,
          new_information: document.getElementById("new-info-input").value,
        }),
      });
      const data = await readJson(res);
      if (!res.ok) {
        replanErr.textContent = data.error || `Unable to replan (HTTP ${res.status}).`;
        replanErr.hidden = false;
        return;
      }
      renderAll(data);
    } catch {
      replanErr.textContent = "Network error contacting server.";
      replanErr.hidden = false;
    } finally {
      replanBtn.disabled = false;
      replanBtn.textContent = "Replan Affected Tasks";
    }
  });
}

document.addEventListener("DOMContentLoaded", init);
