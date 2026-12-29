const PRESETS = {
  gmail: "I want to make an agent that will be connected through my gmail and it will classify my mails into 3 parts enquiry, support, other",
  cicd: "Create a CI/CD DevOps agent that connects to the dev branch of my GitHub repo via SSH and automatically sets up CI/CD deployment on my target VM",
  summary: "Create a support ticket summarizer agent that analyzes incoming customer transcripts and produces action items"
};

const TAB_TITLES = {
  home: "Overview",
  master: "Agent Builder",
  testing: "API Testing",
  github: "GitHub & SSH",
  vms: "Virtual Machines",
  cicd: "CI/CD Pipelines",
  docs: "Projects & Docs"
};

const state = {
  agents: [],
  tools: [],
  githubTools: [],
  toolsRepo: null,
  agentRepos: [],
  prebuiltAgents: [],
  masterPlans: [],
  activePlan: null,
  github: null,
  repos: [],
  vms: [],
  cicdRuns: [],
  deploymentRecords: [],
  docProjects: [],
  testingRuns: [],
  activeTestRun: null,
  inspectedSpec: null,
  testDocFile: { filename: "", base64: "" },
  activeProjectId: "",
  activeDocType: "arch",
  activeDocSubtab: "overview",
  currentAdvisor: null,
  projectDocs: [],
  totalDocsCount: 0,
  dbConnected: false,
  lastMasterCode: "",
  lastWorkflowYaml: "",
  lastDeployScript: "",
  lastDockerfile: "",
  lastNginxSite: ""
};

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options
  });
  const data = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function toast(msg, kind = "ok") {
  const container = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = msg;
  container.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

function copyText(text, label) {
  if (!text) return toast("Nothing to copy yet.", "err");
  navigator.clipboard.writeText(text).then(
    () => toast(`${label} copied to clipboard.`),
    () => toast("Clipboard copy failed.", "err")
  );
}

// Lightweight safe Markdown-to-HTML formatter for the Document Reader
function renderMarkdownHtml(md) {
  const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
  let out = [];
  let inCode = false;
  let inList = false;
  let inTable = false;

  const inlineFmt = (txt) => {
    let s = escapeHtml(txt);
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    return s;
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.trim().startsWith("```")) {
      if (inList) { out.push("</ul>"); inList = false; }
      if (inTable) { out.push("</tbody></table>"); inTable = false; }
      if (!inCode) {
        inCode = true;
        out.push("<pre><code>");
      } else {
        inCode = false;
        out.push("</code></pre>");
      }
      continue;
    }
    if (inCode) {
      out.push(escapeHtml(line) + "\n");
      continue;
    }

    if (line.trim().startsWith("|") && line.trim().endsWith("|")) {
      if (inList) { out.push("</ul>"); inList = false; }
      const cells = line.trim().slice(1, -1).split("|").map((c) => c.trim());
      if (cells.every((c) => /^:?-{2,}:?$/.test(c))) continue;
      if (!inTable) {
        inTable = true;
        out.push("<table><thead><tr>" + cells.map((c) => `<th>${inlineFmt(c)}</th>`).join("") + "</tr></thead><tbody>");
      } else {
        out.push("<tr>" + cells.map((c) => `<td>${inlineFmt(c)}</td>`).join("") + "</tr>");
      }
      continue;
    } else if (inTable) {
      out.push("</tbody></table>");
      inTable = false;
    }

    if (/^###\s+/.test(line)) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h3>${inlineFmt(line.replace(/^###\s+/, ""))}</h3>`);
    } else if (/^##\s+/.test(line)) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h2>${inlineFmt(line.replace(/^##\s+/, ""))}</h2>`);
    } else if (/^#\s+/.test(line)) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h1>${inlineFmt(line.replace(/^#\s+/, ""))}</h1>`);
    } else if (/^[-*]\s+/.test(line.trim())) {
      if (!inList) { out.push("<ul>"); inList = true; }
      out.push(`<li>${inlineFmt(line.trim().replace(/^[-*]\s+/, ""))}</li>`);
    } else if (line.trim() === "---") {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push("<hr style='border:none;border-top:1px solid #e2e6ee;margin:12px 0' />");
    } else if (!line.trim()) {
      if (inList) { out.push("</ul>"); inList = false; }
    } else {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<p>${inlineFmt(line)}</p>`);
    }
  }
  if (inList) out.push("</ul>");
  if (inTable) out.push("</tbody></table>");
  if (inCode) out.push("</code></pre>");
  return out.join("\n");
}

// =========================================================================
// PORTAL NAVIGATION, SIDEBAR & GLOBAL SEARCH
// =========================================================================
function switchTab(tab, updateHash = true) {
  const validTab = TAB_TITLES[tab] ? tab : "home";
  document.querySelectorAll(".nav-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === validTab);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${validTab}`);
  });
  document.getElementById("active-blade-title").textContent = TAB_TITLES[validTab] || "Portal";
  if (updateHash && window.location.hash !== `#${validTab}`) {
    history.replaceState(null, "", `#${validTab}`);
  }
}

window.addEventListener("hashchange", () => {
  const h = window.location.hash.replace(/^#/, "");
  if (h && TAB_TITLES[h]) switchTab(h, false);
});
window.addEventListener("DOMContentLoaded", () => {
  const h = window.location.hash.replace(/^#/, "");
  if (h && TAB_TITLES[h]) switchTab(h, false);
});

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});
document.querySelectorAll("[data-jump]").forEach((tile) => {
  tile.addEventListener("click", () => switchTab(tile.dataset.jump));
});
document.querySelector(".crumb-home").addEventListener("click", () => switchTab("home"));
document.getElementById("brand-home-link").addEventListener("click", (e) => {
  e.preventDefault();
  switchTab("home");
});
document.getElementById("btn-toggle-sidebar").addEventListener("click", () => {
  document.getElementById("portal-sidebar").classList.toggle("collapsed");
});
const sidebarCollapseBtn = document.getElementById("btn-sidebar-collapse");
if (sidebarCollapseBtn) {
  sidebarCollapseBtn.addEventListener("click", () => {
    document.getElementById("portal-sidebar").classList.toggle("collapsed");
  });
}
function switchSubtab(group, panel) {
  document.querySelectorAll(`[data-subtab^="${group}:"]`).forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.subtab === `${group}:${panel}`);
  });
  document.querySelectorAll(`[id^="subpanel-${group}-"]`).forEach((el) => {
    el.classList.toggle("active", el.id === `subpanel-${group}-${panel}`);
  });
}

document.querySelectorAll("[data-subtab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const [group, panel] = String(btn.dataset.subtab || "").split(":");
    if (group && panel) switchSubtab(group, panel);
  });
});

const openCreateAgentView = () => {
  switchTab("master");
  switchSubtab("master", "create");
  document.getElementById("master-prompt").focus();
};

const sidebarNewAgentBtn = document.getElementById("btn-sidebar-new-agent");
if (sidebarNewAgentBtn) sidebarNewAgentBtn.addEventListener("click", openCreateAgentView);
const homeNewAgentBtn = document.getElementById("btn-home-new-agent");
if (homeNewAgentBtn) homeNewAgentBtn.addEventListener("click", openCreateAgentView);

document.getElementById("btn-toggle-new-agent").addEventListener("click", openCreateAgentView);
document.getElementById("btn-close-new-agent").addEventListener("click", () => {
  switchSubtab("master", "list");
});
document.getElementById("btn-close-master-result").addEventListener("click", () => {
  document.getElementById("master-result-card").classList.add("hidden");
});

document.getElementById("btn-toggle-new-repo").addEventListener("click", () => {
  switchSubtab("github", "repos");
  document.getElementById("repo-connect-input").focus();
});
document.getElementById("btn-toggle-gh-ssh").addEventListener("click", () => {
  switchSubtab("github", "ssh");
  document.getElementById("gh-private-key").focus();
});
document.getElementById("btn-test-gh-ssh-top").addEventListener("click", () => {
  switchSubtab("github", "ssh");
  document.getElementById("btn-test-gh-ssh").click();
});
document.getElementById("btn-discover-repos-top").addEventListener("click", () => {
  switchSubtab("github", "ssh");
  document.getElementById("btn-discover-repos").click();
});

document.getElementById("btn-toggle-new-vm").addEventListener("click", () => {
  const panel = document.getElementById("vm-create-panel");
  panel.classList.toggle("hidden");
  if (!panel.classList.contains("hidden")) document.getElementById("vm-name").focus();
});
document.getElementById("btn-close-new-vm").addEventListener("click", () => {
  document.getElementById("vm-create-panel").classList.add("hidden");
});

document.getElementById("btn-toggle-new-cicd").addEventListener("click", () => {
  switchSubtab("cicd", "run");
  document.getElementById("cicd-create-panel").classList.remove("hidden");
});
document.getElementById("btn-close-new-cicd").addEventListener("click", () => {
  document.getElementById("cicd-create-panel").classList.add("hidden");
});

// Global Search
const searchInput = document.getElementById("global-search");
const searchDropdown = document.getElementById("search-dropdown");

searchInput.addEventListener("input", () => {
  const q = searchInput.value.trim().toLowerCase();
  if (!q) return searchDropdown.classList.add("hidden");
  const items = [
    { label: "Master Agent Builder", type: "Service", tab: "master" },
    { label: "Testing Helper (Swagger API Agent)", type: "Service", tab: "testing" },
    { label: "GitHub SSH & Repositories", type: "Service", tab: "github" },
    { label: "Virtual Machines", type: "Service", tab: "vms" },
    { label: "CI/CD Pipelines (dev -> VM)", type: "Service", tab: "cicd" },
    { label: "Project Helper", type: "Service", tab: "docs" },
    ...state.agents.map((a) => ({ label: a.agent_name, type: "Agent", tab: "master" })),
    ...state.testingRuns.map((t) => ({ label: t.api_title || t.swagger_url, type: "API Test Report", tab: "testing" })),
    ...state.repos.map((r) => ({ label: r.full_name, type: "GitHub Repo", tab: "github" })),
    ...state.vms.map((v) => ({ label: `${v.name} (${v.host})`, type: "Virtual Machine", tab: "vms" })),
    ...state.docProjects.map((p) => ({ label: p.name, type: "Project", tab: "docs", projectId: p.id }))
  ].filter((item) => item.label.toLowerCase().includes(q) || item.type.toLowerCase().includes(q));

  searchDropdown.innerHTML = !items.length
    ? "<div class='search-hit'><span>No matching resources</span></div>"
    : items.slice(0, 8).map((item) => `
      <div class="search-hit" data-search-tab="${escapeHtml(item.tab)}" data-search-proj="${escapeHtml(item.projectId || "")}">
        <strong>${escapeHtml(item.label)}</strong>
        <span class="pill">${escapeHtml(item.type)}</span>
      </div>
    `).join("");
  searchDropdown.classList.remove("hidden");
});

searchDropdown.addEventListener("click", (e) => {
  const row = e.target.closest("[data-search-tab]");
  if (row) {
    switchTab(row.dataset.searchTab);
    if (row.dataset.searchProj) openProjectWorkspace(row.dataset.searchProj);
    searchDropdown.classList.add("hidden");
    searchInput.value = "";
  }
});

document.addEventListener("click", (e) => {
  if (!e.target.closest(".topbar-search")) searchDropdown.classList.add("hidden");
});

document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    searchInput.focus();
    searchInput.select();
  } else if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "")) {
    e.preventDefault();
    searchInput.focus();
  } else if (e.key === "Escape") {
    searchDropdown.classList.add("hidden");
    if (document.activeElement === searchInput) searchInput.blur();
  }
});

// =========================================================================
// OVERVIEW & HOME BLADE
// =========================================================================
async function loadOverview() {
  try {
    const ov = await api("/api/overview");
    state.dbConnected = Boolean(ov.db_connected);
    state.totalDocsCount = ov.docs_count || 0;
  } catch {
    state.dbConnected = false;
  }
  updateOverviewBadges();
}

function updateOverviewBadges() {
  const dbPill = document.getElementById("badge-db");
  const homeDbPill = document.getElementById("home-db-pill");
  if (state.dbConnected) {
    dbPill.textContent = "DB: PostgreSQL";
    dbPill.className = "pill pill-ok";
    homeDbPill.textContent = "PostgreSQL Connected";
    homeDbPill.className = "pill pill-ok";
    document.getElementById("home-db-status").textContent = "Connected (chassis_internal)";
  } else {
    dbPill.textContent = "DB: Local Fallback";
    dbPill.className = "pill pill-warn";
    homeDbPill.textContent = "Local JSON Fallback";
    homeDbPill.className = "pill pill-warn";
    document.getElementById("home-db-status").textContent = "Fallback Mode";
  }

  const setTxt = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.textContent = String(val);
  };
  setTxt("badge-agents", state.agents.length);
  setTxt("badge-repos", state.repos.length);
  setTxt("badge-vms", state.vms.length);
  setTxt("badge-cicd", (state.cicdRuns || []).length);
  setTxt("badge-docs", state.docProjects.length);
  setTxt("badge-tests", state.testingRuns.length);
  setTxt(
    "sidebar-total-count",
    state.agents.length + state.repos.length + state.vms.length + state.docProjects.length + state.testingRuns.length
  );

  const ghPill = document.getElementById("badge-github");
  if (state.github?.ssh_verified) {
    ghPill.textContent = `GitHub SSH: ${state.github.username || "Verified"}`;
    ghPill.className = "pill pill-ok";
  } else if (state.github?.has_ssh_key) {
    ghPill.textContent = "GitHub SSH: Key Saved";
    ghPill.className = "pill pill-warn";
  } else {
    ghPill.textContent = "GitHub SSH: Not Set";
    ghPill.className = "pill";
  }
  renderHomeOverview();
}

function renderHomeOverview() {
  const setIf = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
  };
  setIf("home-stat-agents", String(state.agents.length));
  setIf("home-stat-repos", String(state.repos.length));
  setIf("home-stat-vms", String(state.vms.length));
  setIf("home-stat-docs", `${state.docProjects.length} / ${state.totalDocsCount}`);
  setIf("home-tools-count", String(state.tools.length));
  setIf("home-test-runs-count", String(state.testingRuns.length));

  const gh = state.github || {};
  document.getElementById("home-gh-status").textContent = gh.ssh_verified
    ? "Verified"
    : (gh.has_ssh_key ? "Key saved (run SSH test)" : "Not configured");
  document.getElementById("home-gh-user").textContent = gh.username || "-";

  const rows = [
    ...state.docProjects.map((p) => ({
      name: p.name,
      type: "Project",
      status: `Week ${p.advisor?.metrics?.week_number || 1}`,
      cls: "pill-ok",
      action: `openProjectFromHome('${escapeHtml(p.id)}')`
    })),
    ...state.agents.map((a) => ({
      name: a.agent_name,
      type: "LangGraph Agent",
      status: "Ready",
      cls: "pill-ok",
      action: `switchTab('master')`
    })),
    ...state.repos.map((r) => ({
      name: r.full_name,
      type: `Repo (${r.target_branch || "dev"})`,
      status: r.has_dev_branch ? "dev ready" : r.status,
      cls: r.has_dev_branch ? "pill-ok" : "pill-warn",
      action: `switchTab('github')`
    })),
    ...state.vms.map((v) => ({
      name: `${v.name} (${v.host})`,
      type: "Virtual Machine",
      status: v.status,
      cls: v.status === "connected" ? "pill-ok" : (v.status === "error" ? "pill-err" : "pill-warn"),
      action: `switchTab('vms')`
    })),
    ...state.testingRuns.map((t) => ({
      name: t.api_title || t.swagger_url,
      type: "API Test Run",
      status: `${t.summary?.pass_rate ?? 0}% Pass`,
      cls: t.status === "PASSED" ? "pill-ok" : "pill-warn",
      action: `switchTab('testing')`
    }))
  ];

  const tbody = document.getElementById("home-resources-tbody");
  if (!rows.length) {
    tbody.innerHTML = "<tr><td colspan='4' class='empty-state'>No resources created yet.</td></tr>";
    return;
  }
  tbody.innerHTML = rows.slice(0, 12).map((r) => `
    <tr>
      <td><strong>${escapeHtml(r.name)}</strong></td>
      <td>${escapeHtml(r.type)}</td>
      <td><span class="pill ${r.cls}">${escapeHtml(r.status)}</span></td>
      <td><button class="btn-ghost btn-sm" onclick="${r.action}">Open</button></td>
    </tr>
  `).join("");
}

window.switchTab = switchTab;
window.openProjectFromHome = (id) => {
  switchTab("docs");
  openProjectWorkspace(id);
};

document.getElementById("btn-refresh-home").addEventListener("click", () => {
  Promise.all([loadOverview(), loadMasterData(), loadGithubStatus(), loadVms(), loadCicdRuns(), loadDocProjects(), loadTestingRuns()])
    .then(() => toast("Portal refreshed."))
    .catch((err) => toast(err.message, "err"));
});

// =========================================================================
// MASTER AGENT TAB (TABULAR)
// =========================================================================
document.querySelectorAll("[data-preset]").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.getElementById("master-prompt").value = PRESETS[btn.dataset.preset] || "";
  });
});

async function loadMasterData() {
  const [toolsRes, agentsRes, ghCatRes, plansRes] = await Promise.all([
    api("/api/master/tools"),
    api("/api/master/agents"),
    api("/api/master/github-sources").catch(() => ({ tools_repo: null, agent_repos: [], github_tools: [], prebuilt_agents: [] })),
    api("/api/master/plans").catch(() => ({ plans: [] }))
  ]);
  state.tools = toolsRes.tools || [];
  state.githubTools = ghCatRes.github_tools || toolsRes.github_tools || [];
  state.toolsRepo = ghCatRes.tools_repo || toolsRes.tools_repo || null;
  state.agentRepos = ghCatRes.agent_repos || [];
  state.prebuiltAgents = ghCatRes.prebuilt_agents || [];
  state.agents = agentsRes.agents || [];
  state.masterPlans = plansRes.plans || [];

  renderTools();
  renderGithubCatalog();
  renderMasterPlans();
  renderGeneratedAgents();
  updateOverviewBadges();
}

function renderTools() {
  const combined = [
    ...(state.githubTools || []).map((t) => ({ ...t, _sourceLabel: t.source_repo || "GitHub Tools Repo" })),
    ...(state.tools || []).map((t) => ({ ...t, _sourceLabel: "local/tools.json" }))
  ];
  const countEl = document.getElementById("master-tools-count-tag");
  if (countEl) countEl.textContent = String(combined.length);
  const noteEl = document.getElementById("tools-catalog-source-note");
  if (noteEl) {
    noteEl.textContent = state.toolsRepo
      ? `GitHub: ${state.toolsRepo.full_name} (${state.toolsRepo.manifest_path}) + local tools.json`
      : `${combined.length} available`;
  }

  // Compute real usage from generated agents, saved build plans & projects
  const usageMap = new Map();
  const addUsage = (toolName, label) => {
    const k = String(toolName || "").toLowerCase();
    if (!k) return;
    if (!usageMap.has(k)) usageMap.set(k, new Set());
    usageMap.get(k).add(label);
  };
  (state.agents || []).forEach((ag) => {
    (ag.tools_used || []).forEach((tn) => addUsage(tn, ag.agent_name || ag.slug));
  });
  (state.masterPlans || []).forEach((pl) => {
    (pl.tools_to_reuse || []).forEach((tr) => addUsage(tr.name || tr, `${pl.title || "Plan"} (plan)`));
  });
  // Match tools against project stack/description keywords too
  const TOOL_KEYWORDS = {
    gmail_fetch_emails: ["gmail", "email", "inbox", "mail"],
    gmail_send_reply: ["gmail", "email", "reply", "mail"],
    email_classifier: ["gmail", "email", "classif", "triage"],
    call_llm: ["llm", "gpt", "ai", "langgraph", "openai", "extract"],
    text_summarizer: ["summar", "transcript", "notes", "digest"],
    github_cicd_setup: ["cicd", "ci/cd", "deploy", "docker", "github"]
  };
  (state.docProjects || []).forEach((pr) => {
    const hay = `${pr.name || ""} ${pr.description || ""} ${pr.tech_stack || ""} ${pr.merged_context || ""}`.toLowerCase();
    combined.forEach((t) => {
      const tn = String(t.name || "").toLowerCase();
      const kws = TOOL_KEYWORDS[tn] || [tn.replace(/_/g, " ")];
      if (kws.some((kw) => hay.includes(kw))) {
        addUsage(tn, `Project: ${pr.name}`);
      }
    });
  });

  const tbody = document.getElementById("tools-registry-tbody");
  if (!combined.length) {
    tbody.innerHTML = "<tr><td colspan='5' class='empty-state'>No tools registered yet.</td></tr>";
    return;
  }
  tbody.innerHTML = combined.map((t) => {
    const usedBy = Array.from(usageMap.get(String(t.name || "").toLowerCase()) || []).sort((a, b) =>
      a.startsWith("Project:") === b.startsWith("Project:") ? 0 : a.startsWith("Project:") ? -1 : 1
    );
    const usageHtml = usedBy.length
      ? usedBy.slice(0, 4).map((u) => `<span class="pill" style="margin:1px 3px 1px 0;font-size:10px;white-space:nowrap;">${escapeHtml(u)}</span>`).join("") +
        (usedBy.length > 4 ? `<span class="muted" title="${escapeHtml(usedBy.slice(4).join(", "))}" style="font-size:10px;cursor:help;">+${usedBy.length - 4}</span>` : "")
      : `<span class="muted" style="font-size:11px;">Not used yet</span>`;
    return `
    <tr>
      <td style="white-space:nowrap;"><strong>${escapeHtml(t.display_name || t.name)}</strong><div class="list-item-meta"><code style="white-space:nowrap;">${escapeHtml(t.name)}</code></div></td>
      <td>${usageHtml}</td>
      <td style="white-space:nowrap;"><span class="pill">${escapeHtml(t.category || "tool")}</span></td>
      <td style="white-space:nowrap;"><code style="white-space:nowrap;">${escapeHtml(t._sourceLabel)}</code></td>
      <td>${escapeHtml(t.description || "-")}</td>
    </tr>`;
  }).join("");
}

function renderGithubCatalog() {
  const totalSources = (state.toolsRepo ? 1 : 0) + state.agentRepos.length;
  const srcBadge = document.getElementById("master-sources-count");
  if (srcBadge) srcBadge.textContent = String(totalSources);

  const noteEl = document.getElementById("master-catalog-context-note");
  if (noteEl) {
    const trLabel = state.toolsRepo ? `${state.toolsRepo.full_name} (${state.githubTools.length} tools)` : "local tools.json";
    noteEl.textContent = `Tools: ${trLabel} • Pre-built agent repos: ${state.agentRepos.length} (${state.prebuiltAgents.length} agents)`;
  }

  // Tools Repo card
  const trPill = document.getElementById("tools-repo-status-pill");
  const trSummary = document.getElementById("tools-repo-summary");
  const resyncBtn = document.getElementById("btn-resync-tools-repo");
  if (state.toolsRepo) {
    trPill.textContent = `Synced (${state.githubTools.length} tools)`;
    trPill.className = "pill pill-ok";
    document.getElementById("tools-repo-input").value = state.toolsRepo.full_name || "";
    document.getElementById("tools-repo-branch").value = state.toolsRepo.branch || "main";
    document.getElementById("tools-repo-manifest").value = state.toolsRepo.manifest_path || "tools.md";
    trSummary.classList.remove("hidden");
    trSummary.innerHTML = `
      <div class="kv-row"><span>Repo</span><code>${escapeHtml(state.toolsRepo.full_name)}</code></div>
      <div class="kv-row"><span>Manifest</span><code>${escapeHtml(state.toolsRepo.manifest_path)} (${escapeHtml(state.toolsRepo.branch)})</code></div>
      <div class="kv-row"><span>Tools Parsed</span><strong>${state.githubTools.length}</strong></div>
    `;
    resyncBtn.classList.remove("hidden");
  } else {
    trPill.textContent = "Not Connected";
    trPill.className = "pill";
    trSummary.classList.add("hidden");
    resyncBtn.classList.add("hidden");
  }

  // Pre-built Agent Repos table
  const countTag = document.getElementById("agent-repos-count-tag");
  if (countTag) countTag.textContent = `${state.agentRepos.length} Repos`;
  const tbody = document.getElementById("master-agent-repos-tbody");
  if (!state.agentRepos.length) {
    tbody.innerHTML = "<tr><td colspan='5' class='empty-state'>No pre-built agent repositories added yet. Add one above so Master Agent can reuse them in build plans.</td></tr>";
    return;
  }
  tbody.innerHTML = state.agentRepos.map((src) => {
    const ags = src.agents || [];
    const agentSummary = ags.length
      ? ags.map((a) => `<div><strong>${escapeHtml(a.agent_name)}</strong><div class="list-item-meta">${escapeHtml(a.purpose || "-")}</div></div>`).join("")
      : "<span class='muted'>No agent summary parsed</span>";
    const toolsUsed = Array.from(new Set(ags.flatMap((a) => a.tools_used || [])));
    return `
      <tr>
        <td><strong>${escapeHtml(src.full_name)}</strong><div class="list-item-meta"><code>${escapeHtml(src.manifest_path)}</code> (${escapeHtml(src.branch)})</div></td>
        <td>${agentSummary}</td>
        <td>${toolsUsed.map((t) => `<code>${escapeHtml(t)}</code>`).join(" ") || "<span class='muted'>-</span>"}</td>
        <td style="white-space:nowrap;">${escapeHtml((src.updated_at || "").replace("T", " "))}</td>
        <td>
          <div class="table-actions">
            <button class="btn-secondary btn-sm" onclick="syncMasterSource('${escapeHtml(src.id)}')">Sync</button>
            <button class="btn-danger" onclick="removeMasterSource('${escapeHtml(src.id)}')">Remove</button>
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

function renderMasterPlans() {
  const tag = document.getElementById("master-plans-count-tag");
  if (tag) tag.textContent = `${state.masterPlans.length} Plans`;
  const tbody = document.getElementById("master-plans-tbody");
  if (!tbody) return;
  if (!state.masterPlans.length) {
    tbody.innerHTML = "<tr><td colspan='5' class='empty-state'>No build plans yet. Click <strong>+ Plan New Agent</strong> above.</td></tr>";
    return;
  }
  tbody.innerHTML = state.masterPlans.map((p) => {
    const tList = (p.tools_to_reuse || []).map((t) => `<code>${escapeHtml(t.name)}</code>`).join(" ") || "-";
    const aList = (p.agents_to_reuse || []).map((a) => `<code>${escapeHtml(a.agent_name)}</code>`).join(" ") || "<span class='muted'>None</span>";
    return `
      <tr>
        <td><strong>${escapeHtml(p.title)}</strong><div class="list-item-meta">${escapeHtml((p.prompt || "").slice(0, 90))}${(p.prompt || "").length > 90 ? "..." : ""}</div></td>
        <td>${tList}</td>
        <td>${aList}</td>
        <td style="white-space:nowrap;">${escapeHtml((p.created_at || "").replace("T", " "))}</td>
        <td>
          <div class="table-actions">
            <button class="btn-secondary btn-sm" onclick="openMasterPlan('${escapeHtml(p.id)}')">Open Plan</button>
            <button class="btn-primary btn-sm" onclick="copyMasterPlan('${escapeHtml(p.id)}')">Copy for Claude</button>
            <button class="btn-danger" onclick="deleteMasterPlan('${escapeHtml(p.id)}')">Delete</button>
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

function renderBuildPlan(plan) {
  if (!plan) return;
  state.activePlan = plan;
  const card = document.getElementById("master-plan-card");
  card.classList.remove("hidden");
  document.getElementById("plan-title").textContent = `Build Plan: ${plan.title}`;
  document.getElementById("plan-meta").textContent = `${plan.used_llm ? `Synthesized via ${plan.model || "LLM"}` : "Catalog Planner"} | Tools repo: ${plan.tools_repo} | Agent repos: ${plan.agent_repos_count || 0}`;
  document.getElementById("plan-dl-md").href = `/api/master/plans/${encodeURIComponent(plan.id)}/download`;

  const toolsEl = document.getElementById("plan-tools-reuse");
  const reuseTools = plan.tools_to_reuse || [];
  const newTools = plan.new_tools_needed || [];
  toolsEl.innerHTML = (!reuseTools.length && !newTools.length)
    ? "<div class='empty-state'>No tools selected.</div>"
    : reuseTools.map((t) => `
        <div class="list-item">
          <div class="list-item-main">
            <div class="list-item-title"><code>${escapeHtml(t.name)}</code> <span class="pill pill-ok">${escapeHtml(t.source_repo || "")}</span></div>
            <div class="list-item-meta">${escapeHtml(t.why_reuse || "")}</div>
          </div>
        </div>
      `).join("") + newTools.map((nt) => `
        <div class="list-item">
          <div class="list-item-main">
            <div class="list-item-title"><code>${escapeHtml(nt.name)}</code> <span class="pill pill-warn">New Tool Needed</span></div>
            <div class="list-item-meta">${escapeHtml(nt.purpose || "")}</div>
          </div>
        </div>
      `).join("");

  const agentsEl = document.getElementById("plan-agents-reuse");
  const reuseAgents = plan.agents_to_reuse || [];
  agentsEl.innerHTML = !reuseAgents.length
    ? "<div class='empty-state'>No existing pre-built agents matched; starting cleanly from reused tools.</div>"
    : reuseAgents.map((a) => `
        <div class="list-item">
          <div class="list-item-main">
            <div class="list-item-title">${escapeHtml(a.agent_name)} <span class="pill pill-info">${escapeHtml(a.source_repo || "")}</span></div>
            <div class="list-item-meta">Tools: ${(a.tools_used || []).map((x) => `<code>${escapeHtml(x)}</code>`).join(" ") || "none"}</div>
            <div class="list-item-meta">${escapeHtml(a.how_to_reuse || "")}</div>
          </div>
        </div>
      `).join("");

  const struct = plan.proposed_structure || {};
  document.getElementById("plan-structure-code").textContent = [
    struct.state_schema ? `State: ${struct.state_schema}\n` : "",
    ...(struct.folder_layout || [])
  ].filter(Boolean).join("\n");

  const nodes = struct.nodes || [];
  document.getElementById("plan-nodes-list").innerHTML = !nodes.length
    ? "<span class='muted'>No graph nodes defined.</span>"
    : nodes.map((n) => `
        <div class="kv-row">
          <span><strong>${escapeHtml(n.name)}</strong> ${(n.tools || []).map((x) => `<code>${escapeHtml(x)}</code>`).join(" ")}</span>
          <span class="muted">${escapeHtml(n.role || "")}</span>
        </div>
      `).join("");

  document.getElementById("plan-markdown-rendered").innerHTML = renderMarkdownHtml(plan.plan_markdown || "");
  card.scrollIntoView({ behavior: "smooth" });
}

function renderGeneratedAgents() {
  document.getElementById("agents-count-tag").textContent = String(state.agents.length);
  const tbody = document.getElementById("generated-agents-tbody");
  if (!state.agents.length) {
    tbody.innerHTML = "<tr><td colspan='6' class='empty-state'>No generated agents yet. Click <strong>+ New Agent</strong> above.</td></tr>";
    return;
  }
  tbody.innerHTML = state.agents.map((a) => `
    <tr>
      <td><strong>${escapeHtml(a.agent_name)}</strong><div class="list-item-meta"><code>${escapeHtml(a.slug)}</code></div></td>
      <td>${escapeHtml(a.domain || "general")}</td>
      <td>${(a.tools_used || []).map((x) => `<code>${escapeHtml(x)}</code>`).join(" ") || "-"}</td>
      <td><span class="pill pill-ok">${escapeHtml(a.framework || "LangGraph")}</span></td>
      <td>${escapeHtml((a.created_at || "").slice(0, 19).replace("T", " ") || "-")}</td>
      <td>
        <div class="table-actions">
          <button class="btn-secondary btn-sm" onclick="inspectGeneratedAgent('${escapeHtml(a.slug)}')">View Code</button>
          <button class="btn-primary btn-sm" onclick="runGeneratedAgent('${escapeHtml(a.slug)}')">Run</button>
        </div>
      </td>
    </tr>
  `).join("");
}

window.inspectGeneratedAgent = async (slug) => {
  try {
    const data = await api(`/api/master/agents/${encodeURIComponent(slug)}`);
    const detail = data.agent;
    const card = document.getElementById("master-result-card");
    card.classList.remove("hidden");
    document.getElementById("master-result-title").textContent = `Inspecting Agent: ${detail.config.agent_name || slug}`;
    document.getElementById("master-result-status").textContent = "INSPECT";
    document.getElementById("res-agent-name").textContent = detail.config.agent_name || slug;
    document.getElementById("res-agent-framework").textContent = detail.config.framework || "LangGraph";
    document.getElementById("res-test-status").textContent = "Saved on disk";
    document.getElementById("res-tools-arch").innerHTML = `
      <div><strong>Path:</strong> <code>${escapeHtml(detail.file_path)}</code></div>
      <div class="mt-8"><strong>Tools:</strong> ${(detail.config.tools_used || []).map((t) => `<code>${escapeHtml(t)}</code>`).join(" ")}</div>
    `;
    document.getElementById("res-logs").textContent = JSON.stringify(detail.config, null, 2);
    state.lastMasterCode = detail.code || "";
    document.getElementById("res-code").textContent = state.lastMasterCode;
    card.scrollIntoView({ behavior: "smooth" });
  } catch (err) {
    toast(err.message, "err");
  }
};

window.runGeneratedAgent = async (slug) => {
  try {
    toast(`Running ${slug}...`);
    const data = await api(`/api/master/agents/${encodeURIComponent(slug)}/run`, {
      method: "POST",
      body: JSON.stringify({ params: {} })
    });
    const card = document.getElementById("master-result-card");
    card.classList.remove("hidden");
    document.getElementById("res-logs").textContent = JSON.stringify(data.result?.summary_report || data.result, null, 2);
    toast(`Executed ${slug} successfully.`);
  } catch (err) {
    toast(err.message, "err");
  }
};

document.getElementById("btn-create-agent").addEventListener("click", async () => {
  const prompt = document.getElementById("master-prompt").value.trim();
  if (!prompt) return toast("Please enter an agent prompt.", "err");

  const btn = document.getElementById("btn-create-agent");
  const spinner = document.getElementById("master-spinner");
  btn.disabled = true;
  spinner.classList.remove("hidden");

  try {
    const data = await api("/api/master/create", {
      method: "POST",
      body: JSON.stringify({ prompt })
    });

    const report = data.report || {};
    const created = report.created_agent || {};
    const arch = report.langgraph_architecture || {};
    const testVerif = report.test_verification || {};

    document.getElementById("master-result-card").classList.remove("hidden");
    switchSubtab("master", "list");
    document.getElementById("master-result-title").textContent = `Generated: ${created.name || "New Agent"}`;
    document.getElementById("master-result-status").textContent = report.status || "COMPLETED";
    document.getElementById("res-agent-name").textContent = created.name || "-";
    document.getElementById("res-agent-framework").textContent = `${created.framework || "LangGraph"} (${arch.state_schema || "State"})`;
    document.getElementById("res-test-status").textContent = testVerif.test_status || "PASSED";

    const toolsHtml = (report.tools_selected || []).map(
      (t) => `<div class="kv-row"><span><code>${escapeHtml(t.tool_name)}</code></span><span>${escapeHtml(t.rationale)}</span></div>`
    ).join("");
    document.getElementById("res-tools-arch").innerHTML = `
      <div><strong>Nodes:</strong> ${(arch.nodes || []).map((n) => `<code>${escapeHtml(n)}</code>`).join(" &rarr; ")}</div>
      <div class="mt-8"><strong>Routing:</strong> ${escapeHtml(arch.routing || "-")}</div>
      <div class="mt-8"><strong>File:</strong> <code>${escapeHtml(created.file_path || "")}</code></div>
      <div class="mt-8"><strong>Tools Selected:</strong>${toolsHtml}</div>
    `;
    document.getElementById("res-logs").textContent = (data.logs || []).join("\n");
    state.lastMasterCode = data.generated_code || "";
    document.getElementById("res-code").textContent = state.lastMasterCode;

    toast(`Created ${created.name} successfully!`);
    await loadMasterData();
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    spinner.classList.add("hidden");
  }
});

document.getElementById("btn-refresh-master").addEventListener("click", loadMasterData);
document.getElementById("btn-copy-agent-code").addEventListener("click", () => copyText(state.lastMasterCode, "agent.py"));
document.getElementById("btn-master-open-sources")?.addEventListener("click", () => switchSubtab("master", "sources"));
document.getElementById("btn-close-plan-card")?.addEventListener("click", () => {
  document.getElementById("master-plan-card").classList.add("hidden");
});
document.getElementById("btn-copy-plan-md")?.addEventListener("click", () => {
  copyText(state.activePlan?.plan_markdown || "", "Claude / Antigravity Build Plan");
});

document.getElementById("btn-create-plan")?.addEventListener("click", async () => {
  const prompt = document.getElementById("master-prompt").value.trim();
  if (!prompt) return toast("Please enter a description for the new agent.", "err");

  const btn = document.getElementById("btn-create-plan");
  const spinner = document.getElementById("master-spinner");
  btn.disabled = true;
  spinner.classList.remove("hidden");
  try {
    const res = await api("/api/master/plan", {
      method: "POST",
      body: JSON.stringify({ prompt, use_llm: true })
    });
    renderBuildPlan(res.plan);
    await loadMasterData();
    toast(`Created build plan '${res.plan.title}'!`);
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    spinner.classList.add("hidden");
  }
});

document.getElementById("btn-save-tools-repo")?.addEventListener("click", async () => {
  const repo = document.getElementById("tools-repo-input").value.trim();
  const branch = document.getElementById("tools-repo-branch").value.trim() || "main";
  const manifestPath = document.getElementById("tools-repo-manifest").value.trim();
  const manifestContent = document.getElementById("tools-repo-manifest-content").value.trim();
  if (!repo) return toast("Enter your GitHub Tools Repository (owner/repo).", "err");
  try {
    const res = await api("/api/master/github-sources", {
      method: "POST",
      body: JSON.stringify({
        repo,
        kind: "tools_repo",
        branch,
        manifest_path: manifestPath,
        manifest_content: manifestContent
      })
    });
    document.getElementById("tools-repo-manifest-content").value = "";
    await loadMasterData();
    toast(`Synced Tools Repo (${(res.github_tools || []).length} tools parsed from ${res.source.manifest_path}).`);
  } catch (err) {
    toast(err.message, "err");
  }
});

document.getElementById("btn-resync-tools-repo")?.addEventListener("click", async () => {
  if (!state.toolsRepo?.id) return;
  try {
    await api(`/api/master/github-sources/${encodeURIComponent(state.toolsRepo.id)}/sync`, { method: "POST", body: "{}" });
    await loadMasterData();
    toast("Re-synced Tools Repo manifest.");
  } catch (err) {
    toast(err.message, "err");
  }
});

document.getElementById("btn-add-agent-repo")?.addEventListener("click", async () => {
  const repo = document.getElementById("agent-repo-input").value.trim();
  const branch = document.getElementById("agent-repo-branch").value.trim() || "main";
  const manifestPath = document.getElementById("agent-repo-manifest").value.trim();
  const manifestContent = document.getElementById("agent-repo-manifest-content").value.trim();
  if (!repo) return toast("Enter a Pre-Built Agent Repository (owner/repo).", "err");
  try {
    const res = await api("/api/master/github-sources", {
      method: "POST",
      body: JSON.stringify({
        repo,
        kind: "agent_repo",
        branch,
        manifest_path: manifestPath,
        manifest_content: manifestContent
      })
    });
    document.getElementById("agent-repo-input").value = "";
    document.getElementById("agent-repo-manifest-content").value = "";
    await loadMasterData();
    toast(`Synced ${(res.source.agents || []).length} agent definition(s) from ${res.source.full_name}.`);
  } catch (err) {
    toast(err.message, "err");
  }
});

window.syncMasterSource = async (id) => {
  try {
    await api(`/api/master/github-sources/${encodeURIComponent(id)}/sync`, { method: "POST", body: "{}" });
    await loadMasterData();
    toast("Re-synced GitHub manifest.");
  } catch (err) {
    toast(err.message, "err");
  }
};

window.removeMasterSource = async (id) => {
  try {
    await api(`/api/master/github-sources/${encodeURIComponent(id)}`, { method: "DELETE" });
    await loadMasterData();
    toast("Removed GitHub source.");
  } catch (err) {
    toast(err.message, "err");
  }
};

window.openMasterPlan = (id) => {
  const plan = state.masterPlans.find((p) => p.id === id);
  if (plan) {
    switchSubtab("master", "create");
    renderBuildPlan(plan);
  }
};

window.copyMasterPlan = (id) => {
  const plan = state.masterPlans.find((p) => p.id === id);
  if (plan) copyText(plan.plan_markdown || "", "Claude / Antigravity Build Plan");
};

window.deleteMasterPlan = async (id) => {
  try {
    await api(`/api/master/plans/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (state.activePlan?.id === id) {
      document.getElementById("master-plan-card").classList.add("hidden");
      state.activePlan = null;
    }
    await loadMasterData();
    toast("Build plan deleted.");
  } catch (err) {
    toast(err.message, "err");
  }
};

// =========================================================================
// GITHUB SSH & REPOS TAB (TABULAR)
// =========================================================================
async function loadGithubStatus() {
  const data = await api("/api/github/status");
  state.github = data.github;
  state.repos = data.repos || [];
  renderGithubStatus();
  renderConnectedRepos();
  populateCicdSelectors();
  updateOverviewBadges();
}

function renderGithubStatus() {
  const gh = state.github || {};
  const pill = document.getElementById("gh-ssh-pill");
  if (gh.ssh_verified) {
    pill.textContent = `Verified (${gh.username || "GitHub"})`;
    pill.className = "pill pill-ok";
  } else if (gh.has_ssh_key) {
    pill.textContent = "Key Saved (Run Test)";
    pill.className = "pill pill-warn";
  } else {
    pill.textContent = "Not Configured";
    pill.className = "pill";
  }

  if (gh.key_label) document.getElementById("gh-key-label").value = gh.key_label;
  if (gh.username) document.getElementById("gh-username").value = gh.username;

  const infoBox = document.getElementById("gh-key-info");
  if (gh.has_ssh_key || gh.public_key) {
    infoBox.classList.remove("hidden");
    document.getElementById("gh-info-user").textContent = gh.username || "Not tested yet";
    document.getElementById("gh-info-fp").textContent = gh.fingerprint || "-";
    document.getElementById("gh-info-msg").textContent = gh.ssh_message || "-";
    document.getElementById("gh-public-key").value = gh.public_key || "";
  } else {
    infoBox.classList.add("hidden");
  }
}

document.getElementById("btn-save-gh-ssh").addEventListener("click", async () => {
  const privateKey = document.getElementById("gh-private-key").value.trim();
  const label = document.getElementById("gh-key-label").value.trim();
  const username = document.getElementById("gh-username").value.trim();
  const pat = document.getElementById("gh-pat").value.trim();

  try {
    if (privateKey) {
      await api("/api/github/ssh/save", {
        method: "POST",
        body: JSON.stringify({ label, private_key: privateKey, username, pat_token: pat })
      });
      document.getElementById("gh-private-key").value = "";
      toast("GitHub SSH private key saved.");
    } else {
      await api("/api/github/account", {
        method: "POST",
        body: JSON.stringify({ username, pat_token: pat })
      });
      toast("GitHub account settings updated.");
    }
    await loadGithubStatus();
  } catch (err) {
    toast(err.message, "err");
  }
});

document.getElementById("btn-gen-gh-ssh").addEventListener("click", async () => {
  try {
    const label = document.getElementById("gh-key-label").value.trim() || "chassis-github";
    const username = document.getElementById("gh-username").value.trim();
    await api("/api/github/ssh/generate", {
      method: "POST",
      body: JSON.stringify({ label, username })
    });
    toast("Generated Ed25519 SSH keypair.");
    await loadGithubStatus();
  } catch (err) {
    toast(err.message, "err");
  }
});

document.getElementById("btn-test-gh-ssh").addEventListener("click", async () => {
  try {
    toast("Testing SSH authentication with git@github.com...");
    const data = await api("/api/github/ssh/test", { method: "POST", body: "{}" });
    state.github = data.github;
    renderGithubStatus();
    updateOverviewBadges();
    if (data.authenticated) {
      toast(`Authenticated with GitHub as ${data.username}!`);
    } else {
      toast(data.message || "GitHub SSH authentication failed.", "err");
    }
  } catch (err) {
    toast(err.message, "err");
  }
});

document.getElementById("btn-copy-gh-pub").addEventListener("click", () => {
  copyText(document.getElementById("gh-public-key").value, "GitHub Public Key");
});

document.getElementById("btn-discover-repos").addEventListener("click", async () => {
  const username = document.getElementById("gh-username").value.trim();
  const pat = document.getElementById("gh-pat").value.trim();
  try {
    const data = await api("/api/github/repos/discover", {
      method: "POST",
      body: JSON.stringify({ username: username || undefined, pat_token: pat || undefined })
    });
    const wrap = document.getElementById("discovered-repos-wrap");
    const tbody = document.getElementById("discovered-repos-tbody");
    wrap.classList.remove("hidden");
    const repos = data.repos || [];
    if (!repos.length) {
      tbody.innerHTML = "<tr><td colspan='4' class='empty-state'>No repositories found for this account.</td></tr>";
      return;
    }
    tbody.innerHTML = repos.map((r) => `
      <tr>
        <td><strong>${escapeHtml(r.full_name)}</strong></td>
        <td><span class="pill ${r.private ? "pill-warn" : "pill-ok"}">${r.private ? "Private" : "Public"}</span></td>
        <td><code>${escapeHtml(r.default_branch || "main")}</code></td>
        <td><button class="btn-primary btn-sm" onclick="quickConnectRepo('${escapeHtml(r.full_name)}')">Connect</button></td>
      </tr>
    `).join("");
    toast(`Loaded ${repos.length} repositories from GitHub.`);
  } catch (err) {
    toast(err.message, "err");
  }
});

window.quickConnectRepo = async (fullName) => {
  document.getElementById("repo-connect-input").value = fullName;
  await connectRepoFromInput();
};

async function connectRepoFromInput() {
  const repo = document.getElementById("repo-connect-input").value.trim();
  const branch = document.getElementById("repo-branch-input").value.trim() || "dev";
  const verifySsh = document.getElementById("repo-verify-ssh").checked;
  if (!repo) return toast("Enter a GitHub repository (owner/repo or SSH URL).", "err");

  try {
    const data = await api("/api/github/repos/connect", {
      method: "POST",
      body: JSON.stringify({ repo, target_branch: branch, verify_ssh: verifySsh })
    });
    document.getElementById("repo-connect-input").value = "";
    const r = data.repo;
    if (r.status === "ssh_error") {
      toast(`Saved repo, but SSH verification failed: ${r.ssh_error}`, "err");
    } else {
      toast(`Connected ${r.full_name}`);
    }
    await loadGithubStatus();
  } catch (err) {
    toast(err.message, "err");
  }
}

document.getElementById("btn-connect-repo").addEventListener("click", connectRepoFromInput);

function renderConnectedRepos() {
  document.getElementById("repos-count-tag").textContent = String(state.repos.length);
  const dl = document.getElementById("connected-gh-repos-datalist");
  if (dl) {
    dl.innerHTML = (state.repos || []).map((r) => `<option value="${escapeHtml(r.full_name)}"></option>`).join("");
  }
  const tbody = document.getElementById("connected-repos-tbody");
  if (!state.repos.length) {
    tbody.innerHTML = "<tr><td colspan='6' class='empty-state'>No repositories connected yet.</td></tr>";
    return;
  }
  tbody.innerHTML = state.repos.map((r) => {
    const statusCls = r.has_dev_branch ? "pill-ok" : (r.status === "ssh_error" ? "pill-err" : "pill-warn");
    const statusTxt = r.has_dev_branch ? `${r.target_branch || "dev"} ready` : r.status;
    return `
      <tr>
        <td><strong>${escapeHtml(r.full_name)}</strong>${r.ssh_error ? `<div class="list-item-meta" style="color:#b91c1c">${escapeHtml(r.ssh_error)}</div>` : ""}</td>
        <td><code>${escapeHtml(r.ssh_url)}</code></td>
        <td><code>${escapeHtml(r.target_branch || "dev")}</code></td>
        <td>${(r.branches || []).map((b) => `<code>${escapeHtml(b)}</code>`).join(" ") || "-"}</td>
        <td><span class="pill ${statusCls}">${escapeHtml(statusTxt)}</span></td>
        <td>
          <div class="table-actions">
            <button class="btn-secondary btn-sm" onclick="refreshRepo('${escapeHtml(r.id)}')">Refresh</button>
            <button class="btn-danger" onclick="removeRepo('${escapeHtml(r.id)}')">Remove</button>
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

window.refreshRepo = async (id) => {
  try {
    await api(`/api/github/repos/${encodeURIComponent(id)}/refresh`, { method: "POST", body: "{}" });
    toast("Refreshed repository branches.");
    await loadGithubStatus();
  } catch (err) {
    toast(err.message, "err");
  }
};

window.removeRepo = async (id) => {
  try {
    await api(`/api/github/repos/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast("Repository removed.");
    await loadGithubStatus();
  } catch (err) {
    toast(err.message, "err");
  }
};

// =========================================================================
// VM CONNECTIONS TAB (TABULAR)
// =========================================================================
async function loadVms() {
  const data = await api("/api/vms");
  state.vms = data.vms || [];
  renderVms();
  populateCicdSelectors();
  updateOverviewBadges();
}

function resetVmForm() {
  document.getElementById("vm-edit-id").value = "";
  document.getElementById("vm-form-title").textContent = "Add Target VM Connection";
  document.getElementById("btn-vm-cancel-edit").classList.add("hidden");
  document.getElementById("vm-name").value = "";
  document.getElementById("vm-host").value = "";
  document.getElementById("vm-port").value = "22";
  document.getElementById("vm-user").value = "ubuntu";
  document.getElementById("vm-deploy-path").value = "/opt/apps";
  document.getElementById("vm-app-port").value = "8000";
  document.getElementById("vm-runtime").value = "auto";
  document.getElementById("vm-ssh-key").value = "";
  document.getElementById("vm-reuse-gh-key").checked = false;
}

document.getElementById("btn-vm-cancel-edit").addEventListener("click", resetVmForm);

document.getElementById("btn-save-vm").addEventListener("click", async () => {
  const editId = document.getElementById("vm-edit-id").value;
  const payload = {
    name: document.getElementById("vm-name").value.trim(),
    host: document.getElementById("vm-host").value.trim(),
    port: Number(document.getElementById("vm-port").value || 22),
    username: document.getElementById("vm-user").value.trim(),
    deploy_path: document.getElementById("vm-deploy-path").value.trim(),
    app_port: Number(document.getElementById("vm-app-port").value || 8000),
    runtime: document.getElementById("vm-runtime").value,
    auth_type: document.getElementById("vm-auth-type").value,
    reuse_github_key: document.getElementById("vm-reuse-gh-key").checked,
    ssh_key: document.getElementById("vm-ssh-key").value.trim()
  };

  try {
    if (editId) {
      await api(`/api/vms/${encodeURIComponent(editId)}`, { method: "PUT", body: JSON.stringify(payload) });
      toast("VM connection updated.");
    } else {
      await api("/api/vms", { method: "POST", body: JSON.stringify(payload) });
      toast("VM connection saved.");
    }
    resetVmForm();
    await loadVms();
  } catch (err) {
    toast(err.message, "err");
  }
});

function renderVms() {
  document.getElementById("vms-count-tag").textContent = `${state.vms.length} VMs`;
  const tbody = document.getElementById("vms-tbody");
  if (!state.vms.length) {
    tbody.innerHTML = "<tr><td colspan='7' class='empty-state'>No VM connections saved yet.</td></tr>";
    return;
  }
  tbody.innerHTML = state.vms.map((v) => {
    const statusCls = v.status === "connected" ? "pill-ok" : (v.status === "error" ? "pill-err" : "pill-warn");
    const info = v.system_info || {};
    const sysLine = info.os ? `${info.os}` : (v.last_error || "");
    return `
      <tr>
        <td><strong>${escapeHtml(v.name)}</strong>${sysLine ? `<div class="list-item-meta">${escapeHtml(sysLine)}</div>` : ""}</td>
        <td><code>${escapeHtml(v.host)}:${v.port}</code></td>
        <td><code>${escapeHtml(v.username)}</code></td>
        <td><code>${escapeHtml(v.deploy_path)}</code></td>
        <td><code>${escapeHtml(v.runtime)}</code></td>
        <td><span class="pill ${statusCls}">${escapeHtml(v.status)}</span></td>
        <td>
          <div class="table-actions">
            <button class="btn-primary btn-sm" onclick="testVm('${escapeHtml(v.id)}')">Test SSH</button>
            <button class="btn-secondary btn-sm" onclick="editVm('${escapeHtml(v.id)}')">Edit</button>
            <button class="btn-danger" onclick="removeVm('${escapeHtml(v.id)}')">Delete</button>
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

window.editVm = (id) => {
  const vm = state.vms.find((v) => v.id === id);
  if (!vm) return;
  document.getElementById("vm-create-panel").classList.remove("hidden");
  document.getElementById("vm-edit-id").value = vm.id;
  document.getElementById("vm-form-title").textContent = `Edit VM: ${vm.name}`;
  document.getElementById("btn-vm-cancel-edit").classList.remove("hidden");
  document.getElementById("vm-name").value = vm.name;
  document.getElementById("vm-host").value = vm.host;
  document.getElementById("vm-port").value = vm.port;
  document.getElementById("vm-user").value = vm.username;
  document.getElementById("vm-deploy-path").value = vm.deploy_path;
  document.getElementById("vm-app-port").value = vm.app_port || 8000;
  document.getElementById("vm-runtime").value = vm.runtime || "auto";
  document.getElementById("vm-auth-type").value = vm.auth_type || "ssh_key";
};

window.testVm = async (id) => {
  try {
    toast("Testing VM SSH connection...");
    const data = await api(`/api/vms/${encodeURIComponent(id)}/test`, { method: "POST", body: "{}" });
    if (data.vm.status === "connected") toast(`Connected to ${data.vm.name}!`);
    else toast(`VM test failed: ${data.vm.last_error}`, "err");
    await loadVms();
  } catch (err) {
    toast(err.message, "err");
  }
};

window.removeVm = async (id) => {
  try {
    await api(`/api/vms/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast("VM deleted.");
    await loadVms();
  } catch (err) {
    toast(err.message, "err");
  }
};

document.getElementById("btn-refresh-vms").addEventListener("click", loadVms);

// =========================================================================
// CI/CD SETUP AGENT TAB (TABULAR)
// =========================================================================
function populateCicdSelectors() {
  const repoSel = document.getElementById("cicd-repo");
  const prevRepo = repoSel.value;
  repoSel.innerHTML = `<option value="">-- Select a connected repository --</option>` +
    state.repos.map((r) => `<option value="${escapeHtml(r.id)}">${escapeHtml(r.full_name)} (branch: ${escapeHtml(r.target_branch || "dev")})</option>`).join("");
  if (prevRepo) repoSel.value = prevRepo;

  const vmSel = document.getElementById("cicd-vm");
  const prevVm = vmSel.value;
  vmSel.innerHTML = `<option value="">-- Select a target VM --</option>` +
    state.vms.map((v) => `<option value="${escapeHtml(v.id)}">${escapeHtml(v.name)} (${escapeHtml(v.username)}@${escapeHtml(v.host)})</option>`).join("");
  if (prevVm) vmSel.value = prevVm;
}

document.querySelectorAll('input[name="cicd-mode"]').forEach((r) => {
  r.addEventListener("change", () => {
    const mode = document.querySelector('input[name="cicd-mode"]:checked').value;
    document.getElementById("cicd-live-options").classList.toggle("hidden", mode !== "live");
  });
});

async function loadCicdRuns() {
  const data = await api("/api/cicd/runs");
  state.cicdRuns = data.runs || [];
  state.deploymentRecords = data.deployment_records || [];
  renderDeploymentRecords();
  renderCicdRuns();
}

function renderDeploymentRecords() {
  document.getElementById("deployments-count-tag").textContent = `${state.deploymentRecords.length} Dev URLs`;
  const tbody = document.getElementById("cicd-deployments-tbody");
  if (!state.deploymentRecords.length) {
    tbody.innerHTML = "<tr><td colspan='7' class='empty-state'>No dev deployments recorded yet.</td></tr>";
    return;
  }
  tbody.innerHTML = state.deploymentRecords.map((d) => `
    <tr>
      <td><strong>${escapeHtml(d.project)}</strong></td>
      <td><code>https://${escapeHtml(d.hostname)}</code></td>
      <td>${escapeHtml(d.vps)}<div class="list-item-meta"><code>${escapeHtml(d.project_path)}</code></div></td>
      <td><code>${d.host_port}:${d.container_port}</code></td>
      <td><code>${escapeHtml(d.container_name)}</code></td>
      <td><code>${escapeHtml(d.branch)}</code></td>
      <td><code>${escapeHtml(d.last_good_tag || "-")}</code></td>
    </tr>
  `).join("");
}

function renderCicdRuns() {
  document.getElementById("cicd-count-tag").textContent = String(state.cicdRuns.length);
  const tbody = document.getElementById("cicd-runs-tbody");
  if (!state.cicdRuns.length) {
    tbody.innerHTML = "<tr><td colspan='8' class='empty-state'>No CI/CD runs yet.</td></tr>";
    return;
  }
  tbody.innerHTML = state.cicdRuns.map((run) => `
    <tr>
      <td><strong>${escapeHtml(run.repo_name)}</strong><div class="list-item-meta"><code>${escapeHtml(run.branch)}</code></div></td>
      <td><code>${escapeHtml(run.dev_url || ("https://" + (run.hostname || "")))}</code></td>
      <td><code>${escapeHtml(run.host_port || "-")}</code></td>
      <td>${escapeHtml(run.vm_name)}</td>
      <td><code>${escapeHtml(run.stack)}</code></td>
      <td><span class="pill ${run.mode === "live" ? "pill-ok" : "pill-warn"}">${escapeHtml(run.mode)}</span></td>
      <td>${escapeHtml((run.created_at || "").replace("T", " "))}</td>
      <td><button class="btn-secondary btn-sm" onclick="showCicdRun('${escapeHtml(run.id)}')">View Output</button></td>
    </tr>
  `).join("");
}

function displayCicdRun(run) {
  const card = document.getElementById("cicd-result-card");
  card.classList.remove("hidden");
  document.getElementById("cicd-result-title").textContent = `Dev Runbook Pipeline: ${run.repo_name} -> https://${run.hostname || ""}`;
  document.getElementById("cicd-result-stack").textContent = `stack: ${run.stack} | port ${run.host_port || "-"} (${run.mode})`;

  document.getElementById("cicd-steps").innerHTML = (run.steps || []).map((s) => {
    const cls = s.status === "passed" ? "pill-ok" : (s.status === "failed" ? "pill-err" : "pill-warn");
    return `<span class="pill ${cls}">${escapeHtml(s.step)}: ${escapeHtml(s.status)}</span>`;
  }).join("");

  state.lastWorkflowYaml = run.workflow_yaml || "";
  state.lastDeployScript = run.compose_yaml || run.deploy_script || "";
  state.lastDockerfile = run.dockerfile || "";
  state.lastNginxSite = (run.nginx_site || "") + "\n\n" + (run.certbot_commands || "");

  document.getElementById("cicd-workflow-yaml").textContent = state.lastWorkflowYaml;
  document.getElementById("cicd-deploy-script").textContent = state.lastDeployScript;
  document.getElementById("cicd-dockerfile").textContent = state.lastDockerfile;
  document.getElementById("cicd-nginx-certbot").textContent = state.lastNginxSite;

  const logsBlock = (run.logs || []).join("\n") +
    (run.deployment_record ? "\n\n--- Deployment Record (Phase F) ---\n" + JSON.stringify(run.deployment_record, null, 2) : "");
  document.getElementById("cicd-logs").textContent = logsBlock;

  const varsHtml = (run.github_variables || []).map((v) => `
    <div class="kv-row"><span><code>var.${escapeHtml(v.name)}</code></span><span>${escapeHtml(v.value_hint)}</span></div>
  `).join("");
  const secsHtml = (run.secrets_checklist || []).map((s) => `
    <div class="kv-row"><span><code>secret.${escapeHtml(s.name)}</code></span><span>${escapeHtml(s.value_hint)}</span></div>
  `).join("");
  document.getElementById("cicd-secrets-list").innerHTML = varsHtml + secsHtml;
  card.scrollIntoView({ behavior: "smooth" });
}

window.showCicdRun = (runId) => {
  const run = state.cicdRuns.find((r) => r.id === runId);
  if (run) {
    switchSubtab("cicd", "run");
    displayCicdRun(run);
  }
};

document.getElementById("btn-run-cicd").addEventListener("click", async () => {
  const repoId = document.getElementById("cicd-repo").value;
  const vmId = document.getElementById("cicd-vm").value;
  const branch = document.getElementById("cicd-branch").value.trim() || "dev";
  const rawPort = document.getElementById("cicd-port").value.trim();
  const appPort = rawPort ? Number(rawPort) : null;
  const hostname = document.getElementById("cicd-hostname").value.trim();
  const healthPath = document.getElementById("cicd-health-path").value.trim();
  const acrRepo = document.getElementById("cicd-acr-repo").value.trim();
  const runnerLabel = document.getElementById("cicd-runner").value.trim();
  const ghEnv = document.getElementById("cicd-gh-env").value.trim();
  const mode = document.querySelector('input[name="cicd-mode"]:checked').value;

  if (!repoId) return toast("Select a connected GitHub repository first.", "err");
  if (!vmId) return toast("Select a target VM connection first.", "err");

  const btn = document.getElementById("btn-run-cicd");
  const spinner = document.getElementById("cicd-spinner");
  btn.disabled = true;
  spinner.classList.remove("hidden");

  try {
    const data = await api("/api/cicd/run", {
      method: "POST",
      body: JSON.stringify({
        repo_id: repoId,
        vm_id: vmId,
        branch,
        app_port: appPort,
        hostname,
        health_path: healthPath,
        acr_repo: acrRepo,
        runner_label: runnerLabel,
        gh_env: ghEnv,
        mode,
        push_to_dev: mode === "live" && document.getElementById("cicd-push-dev").checked,
        provision_vm: mode === "live" && document.getElementById("cicd-provision-vm").checked,
        approve_routing: mode === "live" && document.getElementById("cicd-approve-routing").checked,
        create_dev_if_missing: mode === "live" && document.getElementById("cicd-create-dev").checked
      })
    });
    displayCicdRun(data.run);
    toast(`Dev Deployment Pipeline completed (${mode})!`);
    await loadCicdRuns();
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    spinner.classList.add("hidden");
  }
});

document.getElementById("btn-refresh-cicd").addEventListener("click", loadCicdRuns);
document.getElementById("btn-copy-workflow").addEventListener("click", () => copyText(state.lastWorkflowYaml, "Workflow YAML"));
document.getElementById("btn-copy-deploy").addEventListener("click", () => copyText(state.lastDeployScript, "Compose YAML"));
document.getElementById("btn-copy-dockerfile").addEventListener("click", () => copyText(state.lastDockerfile, "Dockerfile"));
document.getElementById("btn-copy-nginx").addEventListener("click", () => copyText(state.lastNginxSite, "Nginx & Certbot config"));

// =========================================================================
// PROJECT HELPER TAB (SCOPE, TEAM, TASKS/EXCEL & DOCS)
// =========================================================================
function openCreateProjectDrawer(proj = null) {
  const panel = document.getElementById("doc-create-panel");
  panel.classList.remove("hidden");
  if (proj) {
    document.getElementById("doc-edit-id").value = proj.id;
    document.getElementById("doc-form-title").textContent = `Edit Project: ${proj.name}`;
    document.getElementById("doc-proj-name").value = proj.name || "";
    document.getElementById("doc-proj-repo").value = proj.repo_name || "";
    document.getElementById("doc-proj-start").value = proj.start_date || "";
    document.getElementById("doc-proj-end").value = proj.target_end_date || "";
    document.getElementById("doc-proj-phase").value = proj.phase || "kickoff";
    document.getElementById("doc-proj-stack").value = proj.tech_stack || "";
    document.getElementById("doc-proj-desc").value = proj.description || "";
    document.getElementById("doc-proj-init-ctx").value = "";
  } else {
    document.getElementById("doc-edit-id").value = "";
    document.getElementById("doc-form-title").textContent = "Create New Project";
    document.getElementById("doc-proj-name").value = "";
    document.getElementById("doc-proj-repo").value = "";
    document.getElementById("doc-proj-start").value = new Date().toISOString().slice(0, 10);
    document.getElementById("doc-proj-end").value = "";
    document.getElementById("doc-proj-phase").value = "kickoff";
    document.getElementById("doc-proj-stack").value = "";
    document.getElementById("doc-proj-desc").value = "";
    document.getElementById("doc-proj-init-ctx").value = "";
  }
  const refInput = document.getElementById("doc-proj-ref-docx");
  if (refInput) refInput.value = "";
  const scopeInput = document.getElementById("doc-proj-scope-file");
  if (scopeInput) scopeInput.value = "";
  document.getElementById("doc-proj-name").focus();
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const res = String(reader.result || "");
      const idx = res.indexOf(",");
      resolve(idx >= 0 ? res.slice(idx + 1) : res);
    };
    reader.onerror = () => reject(new Error("Failed to read file."));
    reader.readAsDataURL(file);
  });
}

async function uploadReferenceDocxFile(projectId, file) {
  const b64 = await readFileAsBase64(file);
  return api(`/api/docs/projects/${encodeURIComponent(projectId)}/reference-docx`, {
    method: "POST",
    body: JSON.stringify({
      filename: file.name,
      content_base64: b64
    })
  });
}

async function uploadScopeFile(projectId, file) {
  const b64 = await readFileAsBase64(file);
  return api(`/api/docs/projects/${encodeURIComponent(projectId)}/scope`, {
    method: "POST",
    body: JSON.stringify({
      filename: file.name,
      content_base64: b64
    })
  });
}

function renderProjectStyleProfile(proj) {
  const sp = proj?.style_profile || {};
  const hasRef = Boolean(sp.source_filename);
  document.getElementById("doc-style-name").textContent = hasRef
    ? `${sp.source_filename}${sp.ai_enriched ? " (AI Analyzed)" : ""}`
    : "Default Runbook Theme";

  const fonts = sp.fonts || {};
  document.getElementById("doc-style-fonts").textContent = hasRef
    ? `${fonts.heading || "Calibri"} / ${fonts.body || "Calibri"} / ${fonts.mono || "Courier New"}`
    : "Calibri / Courier New";

  const hdr = sp.header || {};
  const ftr = sp.footer || {};
  const hdrTxt = hdr.text ? `"${hdr.text.slice(0, 28)}"` : (hdr.logo_filename ? `[Logo: ${hdr.logo_filename}]` : "Document Title");
  const ftrTxt = ftr.text ? `"${ftr.text.slice(0, 28)}"` : (ftr.has_page_numbers === false ? "None" : "Page X of Y");
  document.getElementById("doc-style-hf").textContent = `${hdrTxt} | ${ftrTxt}`;

  const clrs = sp.colors || {};
  const swatchItems = [
    ["Title", clrs.title || "0D2953"],
    ["Heading", clrs.heading || "111827"],
    ["Accent", clrs.accent || "FF9900"],
    ["Table Header", clrs.table_header_fill || "F5F4F1"],
    ["Code BG", clrs.code_bg || "F7F6F3"]
  ];
  document.getElementById("doc-style-swatches").innerHTML = swatchItems.map(([label, hex]) => `
    <span class="swatch-chip">
      <span class="swatch-dot" style="background:#${escapeHtml(String(hex).replace(/^#/, ""))}"></span>
      ${escapeHtml(label)} <code>#${escapeHtml(String(hex).replace(/^#/, ""))}</code>
    </span>
  `).join("");

  const cleanJson = { ...sp };
  if (cleanJson.header && cleanJson.header.logo_base64) {
    cleanJson.header = { ...cleanJson.header, logo_base64: `[embedded ${cleanJson.header.logo_filename || "logo"}]` };
  }
  document.getElementById("doc-style-json").textContent = JSON.stringify(cleanJson, null, 2);
}

document.getElementById("btn-doc-new-proj").addEventListener("click", () => openCreateProjectDrawer(null));
document.getElementById("btn-close-new-proj").addEventListener("click", () => {
  document.getElementById("doc-create-panel").classList.add("hidden");
});

document.getElementById("btn-doc-back-list").addEventListener("click", () => {
  state.activeProjectId = "";
  document.getElementById("doc-project-workspace").classList.add("hidden");
  document.getElementById("doc-projects-table-view").classList.remove("hidden");
  document.getElementById("btn-doc-back-list").classList.add("hidden");
  document.getElementById("doc-preview-wrap").classList.add("hidden");
});

document.getElementById("btn-ws-edit-proj").addEventListener("click", () => {
  const proj = state.docProjects.find((p) => p.id === state.activeProjectId);
  if (proj) openCreateProjectDrawer(proj);
});

async function loadDocProjects() {
  const data = await api("/api/docs/projects");
  state.docProjects = data.projects || [];
  state.totalDocsCount = state.docProjects.reduce((acc, p) => acc + (p.advisor?.metrics?.docs_count || 0), 0);
  renderDocProjectsTable();
  updateOverviewBadges();
  window.refreshAutomationContext?.();

  if (state.activeProjectId) {
    const exists = state.docProjects.some((p) => p.id === state.activeProjectId);
    if (exists) await openProjectWorkspace(state.activeProjectId);
    else document.getElementById("btn-doc-back-list").click();
  }
}

function renderDocProjectsTable() {
  document.getElementById("doc-projects-count-tag").textContent = `${state.docProjects.length} Projects`;
  const tbody = document.getElementById("doc-projects-tbody");
  if (!state.docProjects.length) {
    tbody.innerHTML = "<tr><td colspan='7' class='empty-state'>No projects created yet. Click <strong>+ New Project</strong> on the top right.</td></tr>";
    return;
  }

  tbody.innerHTML = state.docProjects.map((p) => {
    const m = p.advisor?.metrics || {};
    const recs = p.advisor?.recommendations || [];
    const topRec = recs.find((r) => r.priority === "HIGH") || recs[0];
    const recBadge = topRec
      ? `<span class="pill ${topRec.priority === "HIGH" ? "pill-warn" : "pill-ok"}">${escapeHtml(topRec.label)}</span>`
      : "-";
    return `
      <tr class="clickable-row" onclick="openProjectWorkspace('${escapeHtml(p.id)}')">
        <td><strong>${escapeHtml(p.name)}</strong><div class="list-item-meta">${escapeHtml(p.tech_stack || p.description || "")}</div></td>
        <td><code>${escapeHtml(p.repo_name || "-")}</code></td>
        <td>Week ${m.week_number || 1} <span class="list-item-meta">(${escapeHtml(p.start_date || "-")})</span></td>
        <td><span class="tag">${escapeHtml(p.phase || "kickoff")}</span><div class="list-item-meta">${(p.developers || []).length} devs &bull; ${(p.tasks || []).length} tasks</div></td>
        <td><strong>${m.docs_count || 0}</strong></td>
        <td>${recBadge}</td>
        <td onclick="event.stopPropagation()">
          <div class="table-actions">
            <button class="btn-primary btn-sm" onclick="openProjectWorkspace('${escapeHtml(p.id)}')">Open</button>
            <button class="btn-secondary btn-sm" onclick="editDocProject('${escapeHtml(p.id)}')">Edit</button>
            <button class="btn-danger" onclick="deleteDocProject('${escapeHtml(p.id)}')">Delete</button>
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

window.editDocProject = (id) => {
  const proj = state.docProjects.find((p) => p.id === id);
  if (proj) openCreateProjectDrawer(proj);
};

window.deleteDocProject = async (id) => {
  try {
    await api(`/api/docs/projects/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast("Project deleted.");
    if (state.activeProjectId === id) {
      document.getElementById("btn-doc-back-list").click();
    }
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  }
};

function switchDocSubtab(subtab) {
  state.activeDocSubtab = subtab || "overview";
  document.querySelectorAll(".ws-subtab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.docSubtab === state.activeDocSubtab);
  });
  document.querySelectorAll(".doc-ws-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `doc-subpanel-${state.activeDocSubtab}`);
  });
}

document.querySelectorAll(".ws-subtab").forEach((btn) => {
  btn.addEventListener("click", () => switchDocSubtab(btn.dataset.docSubtab));
});

window.openProjectWorkspace = async (projectId) => {
  const proj = state.docProjects.find((p) => p.id === projectId);
  if (!proj) return;
  state.activeProjectId = proj.id;

  document.getElementById("doc-projects-table-view").classList.add("hidden");
  document.getElementById("doc-create-panel").classList.add("hidden");
  document.getElementById("doc-project-workspace").classList.remove("hidden");
  document.getElementById("btn-doc-back-list").classList.remove("hidden");
  switchDocSubtab(state.activeDocSubtab || "overview");

  const devsCount = (proj.developers || []).length;
  const tasksCount = (proj.tasks || []).length;
  document.getElementById("ws-mini-dev-count").textContent = String(devsCount);
  document.getElementById("ws-mini-task-count").textContent = String(tasksCount);
  document.getElementById("ws-subtab-task-badge").textContent = String(tasksCount);

  document.getElementById("ws-proj-title").textContent = proj.name;
  document.getElementById("ws-proj-meta").textContent = `${proj.repo_name || "Workspace"} | Stack: ${proj.tech_stack || "Not set"} | Start: ${proj.start_date || "-"}`;
  const snapCount = (proj.context_entries || []).length;
  document.getElementById("doc-ctx-count").textContent = `${snapCount} ${snapCount === 1 ? "snapshot" : "snapshots"}`;
  document.getElementById("doc-stored-context").textContent = proj.merged_context || "No context saved yet. Copy a prompt below into Antigravity or Claude and paste the output back.";
  document.getElementById("ws-scope-name").textContent = proj.scope_filename || "None uploaded";
  const scopeTxt = proj.scope_text || "";
  document.getElementById("ws-scope-preview").textContent = scopeTxt
    ? `${scopeTxt.slice(0, 1400)}${scopeTxt.length > 1400 ? "\n... (truncated preview)" : ""}`
    : "No project scope uploaded yet. Upload a .pdf or .docx scope file above to generate skill-matched tasks.";
  const wsScopeInput = document.getElementById("ws-scope-file-input");
  if (wsScopeInput) wsScopeInput.value = "";
  const dlXlsxBtn = document.getElementById("doc-tasks-dl-xlsx");
  if (dlXlsxBtn) dlXlsxBtn.href = `/api/docs/projects/${encodeURIComponent(proj.id)}/tasks/export`;
  renderProjectStyleProfile(proj);
  renderDevelopersTable(proj);
  renderTasksTable(proj);
  document.getElementById("doc-style-json").classList.add("hidden");
  const wsRefInput = document.getElementById("ws-ref-docx-input");
  if (wsRefInput) wsRefInput.value = "";

  const [advRes, docsRes] = await Promise.all([
    api(`/api/docs/projects/${encodeURIComponent(proj.id)}/advisor`),
    api(`/api/docs/projects/${encodeURIComponent(proj.id)}/documents`)
  ]);
  state.currentAdvisor = advRes.advisor;
  state.projectDocs = docsRes.documents || [];
  document.getElementById("ws-mini-doc-count").textContent = String(state.projectDocs.length);
  document.getElementById("ws-subtab-doc-badge").textContent = String(state.projectDocs.length);
  renderAdvisor();
  renderProjectDocsTable();
  updatePromptDisplay();
};

function renderAdvisor() {
  const adv = state.currentAdvisor;
  if (!adv) return;
  const m = adv.metrics || {};

  document.getElementById("ws-week-badge").textContent = `Week ${m.week_number || 1} (${m.phase || "kickoff"})`;
  if (m.progress_pct !== null && m.progress_pct !== undefined) {
    document.getElementById("doc-timeline-label").textContent = `Week ${m.week_number} (${m.days_elapsed}d elapsed${m.days_remaining !== null ? `, ${m.days_remaining}d left` : ""})`;
    document.getElementById("doc-timeline-pct").textContent = `${m.progress_pct}%`;
    document.getElementById("doc-progress-fill").style.width = `${m.progress_pct}%`;
  } else {
    document.getElementById("doc-timeline-label").textContent = `Week ${m.week_number} (${m.days_elapsed} days since start)`;
    document.getElementById("doc-timeline-pct").textContent = "Ongoing";
    document.getElementById("doc-progress-fill").style.width = "35%";
  }

  const aiList = adv.ai_suggestions && adv.ai_suggestions.length ? adv.ai_suggestions : adv.recommendations;
  const list = document.getElementById("doc-recommendations-list");
  list.innerHTML = (aiList || []).map((r) => {
    const cls = r.priority === "HIGH" ? "pill-err" : (r.priority === "MEDIUM" ? "pill-warn" : "pill-ok");
    const docType = r.doc_type || "arch";
    return `
      <div class="list-item">
        <div class="list-item-main">
          <div class="list-item-title">${escapeHtml(r.title || r.label)} <span class="pill ${cls}">${escapeHtml(r.priority)} &bull; ${escapeHtml(r.due_status || "")}</span></div>
          <div class="list-item-meta">${escapeHtml(r.reason)}</div>
        </div>
        <div class="list-item-actions">
          <button class="btn-secondary btn-sm" onclick="useRecommendedPrompt('${escapeHtml(docType)}')">Prompt</button>
          ${docType !== "context" ? `<button class="btn-primary btn-sm" onclick="quickWriteDoc('${escapeHtml(docType)}')">Write Doc</button>` : ""}
        </div>
      </div>
    `;
  }).join("");
}

window.useRecommendedPrompt = (docType) => {
  setActiveDocType(docType);
  copyText(document.getElementById("doc-suggested-prompt").value, `${docType.toUpperCase()} prompt`);
};

function setActiveDocType(docType) {
  state.activeDocType = docType;
  document.querySelectorAll(".doc-type-chip").forEach((c) => {
    c.classList.toggle("active", c.dataset.doctype === docType);
  });
  updatePromptDisplay();
}

function updatePromptDisplay() {
  const promptBox = document.getElementById("doc-suggested-prompt");
  if (state.currentAdvisor?.prompts?.[state.activeDocType]) {
    promptBox.value = state.currentAdvisor.prompts[state.activeDocType];
    return;
  }
  promptBox.value = "";
}

document.querySelectorAll(".doc-type-chip").forEach((chip) => {
  chip.addEventListener("click", () => setActiveDocType(chip.dataset.doctype));
});

document.getElementById("btn-doc-refresh").addEventListener("click", () => {
  loadDocProjects().then(() => toast("Projects refreshed.")).catch((e) => toast(e.message, "err"));
});

document.getElementById("btn-doc-save-proj").addEventListener("click", async () => {
  const editId = document.getElementById("doc-edit-id").value;
  const payload = {
    name: document.getElementById("doc-proj-name").value.trim(),
    repo_name: document.getElementById("doc-proj-repo").value.trim(),
    start_date: document.getElementById("doc-proj-start").value,
    target_end_date: document.getElementById("doc-proj-end").value,
    phase: document.getElementById("doc-proj-phase").value,
    tech_stack: document.getElementById("doc-proj-stack").value.trim(),
    description: document.getElementById("doc-proj-desc").value.trim(),
    initial_context: document.getElementById("doc-proj-init-ctx").value.trim()
  };

  const saveBtn = document.getElementById("btn-doc-save-proj");
  const saveSpin = document.getElementById("doc-save-spinner");
  const refFileInput = document.getElementById("doc-proj-ref-docx");
  const refFile = refFileInput && refFileInput.files ? refFileInput.files[0] : null;
  const scopeFileInput = document.getElementById("doc-proj-scope-file");
  const scopeFile = scopeFileInput && scopeFileInput.files ? scopeFileInput.files[0] : null;

  saveBtn.disabled = true;
  if (refFile || scopeFile) saveSpin.classList.remove("hidden");

  try {
    let data;
    let savedId = editId;
    if (editId) {
      data = await api(`/api/docs/projects/${encodeURIComponent(editId)}`, { method: "PUT", body: JSON.stringify(payload) });
      toast("Project updated.");
    } else {
      data = await api("/api/docs/projects", { method: "POST", body: JSON.stringify(payload) });
      savedId = data.project.id;
      state.activeProjectId = savedId;
      toast("Project created.");
    }
    if (scopeFile && savedId) {
      const scRes = await uploadScopeFile(savedId, scopeFile);
      toast(`Extracted ${scRes.characters_extracted || 0} chars from scope ${scopeFile.name}!`);
      scopeFileInput.value = "";
    }
    if (refFile && savedId) {
      await uploadReferenceDocxFile(savedId, refFile);
      toast(`Extracted style & header/footer from ${refFile.name}!`);
      refFileInput.value = "";
    }
    document.getElementById("doc-create-panel").classList.add("hidden");
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  } finally {
    saveBtn.disabled = false;
    saveSpin.classList.add("hidden");
  }
});

document.getElementById("btn-ws-upload-scope").addEventListener("click", async () => {
  if (!state.activeProjectId) return toast("Open a project first.", "err");
  const input = document.getElementById("ws-scope-file-input");
  const file = input && input.files ? input.files[0] : null;
  if (!file) return toast("Choose a .pdf or .docx scope file first.", "err");

  const btn = document.getElementById("btn-ws-upload-scope");
  btn.disabled = true;
  try {
    const res = await uploadScopeFile(state.activeProjectId, file);
    input.value = "";
    toast(`Scope uploaded (${res.characters_extracted || 0} chars extracted from ${file.name}).`);
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("btn-ws-upload-docx").addEventListener("click", async () => {
  if (!state.activeProjectId) return toast("Open a project first.", "err");
  const input = document.getElementById("ws-ref-docx-input");
  const file = input && input.files ? input.files[0] : null;
  if (!file) return toast("Choose a .docx reference file first.", "err");

  const btn = document.getElementById("btn-ws-upload-docx");
  btn.disabled = true;
  try {
    await uploadReferenceDocxFile(state.activeProjectId, file);
    input.value = "";
    toast(`Style profile extracted and saved from ${file.name}!`);
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("btn-toggle-style-json").addEventListener("click", () => {
  document.getElementById("doc-style-json").classList.toggle("hidden");
});

document.getElementById("btn-copy-ai-prompt").addEventListener("click", () => {
  copyText(document.getElementById("doc-suggested-prompt").value, "AI Prompt");
});

document.getElementById("btn-save-context-only").addEventListener("click", async () => {
  if (!state.activeProjectId) return toast("Open a project first.", "err");
  const pasted = document.getElementById("doc-ai-output").value.trim();
  if (!pasted) return toast("Paste the AI output first.", "err");
  try {
    await api(`/api/docs/projects/${encodeURIComponent(state.activeProjectId)}/context`, {
      method: "POST",
      body: JSON.stringify({
        pasted_output: pasted,
        source_tool: document.getElementById("doc-source-tool").value,
        doc_type: state.activeDocType
      })
    });
    document.getElementById("doc-ai-output").value = "";
    toast("Stored AI output into project context.");
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  }
});

document.getElementById("btn-generate-suggestions").addEventListener("click", async () => {
  if (!state.activeProjectId) return;
  const btn = document.getElementById("btn-generate-suggestions");
  const spin = document.getElementById("doc-suggest-spinner");
  btn.disabled = true;
  spin.classList.remove("hidden");
  try {
    const data = await api(`/api/docs/projects/${encodeURIComponent(state.activeProjectId)}/suggestions`, {
      method: "POST",
      body: "{}"
    });
    state.currentAdvisor = data.advisor;
    renderAdvisor();
    toast(data.used_llm ? `Generated AI suggestions via ${data.model}!` : "Generated timeline suggestions.");
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    spin.classList.add("hidden");
  }
});

async function writeFormattedDoc(docType) {
  if (!state.activeProjectId) return toast("Open a project first.", "err");
  const btn = document.getElementById("btn-generate-doc");
  const spin = document.getElementById("doc-write-spinner");
  btn.disabled = true;
  spin.classList.remove("hidden");
  try {
    const pasted = document.getElementById("doc-ai-output").value.trim();
    const title = document.getElementById("doc-custom-title").value.trim();
    const sourceTool = document.getElementById("doc-source-tool").value;

    const data = await api(`/api/docs/projects/${encodeURIComponent(state.activeProjectId)}/generate`, {
      method: "POST",
      body: JSON.stringify({
        doc_type: docType,
        pasted_output: pasted,
        title,
        source_tool: sourceTool,
        save_to_context: true,
        use_llm: true
      })
    });
    document.getElementById("doc-ai-output").value = "";
    document.getElementById("doc-custom-title").value = "";
    toast(`Generated ${data.document.doc_label}!`);
    await loadDocProjects();
    previewSavedDoc(data.document.id);
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    spin.classList.add("hidden");
  }
}

window.quickWriteDoc = (docType) => writeFormattedDoc(docType);

document.getElementById("btn-generate-doc").addEventListener("click", () => {
  const targetType = state.activeDocType === "context" ? "arch" : state.activeDocType;
  writeFormattedDoc(targetType);
});

function renderProjectDocsTable() {
  const tbody = document.getElementById("doc-saved-tbody");
  if (!state.projectDocs.length) {
    tbody.innerHTML = "<tr><td colspan='5' class='empty-state'>No documents generated yet. Click <strong>+ Write Arch</strong>, <strong>+ Write Tech</strong>, <strong>+ Write Weekly</strong>, or <strong>+ Write Runbook</strong> above.</td></tr>";
    return;
  }
  tbody.innerHTML = state.projectDocs.map((d) => `
    <tr>
      <td><strong>${escapeHtml(d.title)}</strong><div class="list-item-meta">${escapeHtml(d.source_tool)}</div></td>
      <td><span class="pill pill-ok">${escapeHtml(d.doc_label)}</span></td>
      <td>Week ${d.week_number}</td>
      <td>${escapeHtml((d.created_at || "").replace("T", " "))}</td>
      <td>
        <div class="table-actions">
          <button class="btn-secondary btn-sm" onclick="previewSavedDoc('${escapeHtml(d.id)}')">Open</button>
          <a class="btn-primary btn-sm" href="/api/docs/documents/${encodeURIComponent(d.id)}/download?format=docx" download>.docx</a>
          <a class="btn-secondary btn-sm" href="/api/docs/documents/${encodeURIComponent(d.id)}/download?format=md" download>.md</a>
          <a class="btn-secondary btn-sm" href="/api/docs/documents/${encodeURIComponent(d.id)}/download?format=html" download>.html</a>
          <button class="btn-danger" onclick="deleteSavedDoc('${escapeHtml(d.id)}')">Delete</button>
        </div>
      </td>
    </tr>
  `).join("");
}

window.previewSavedDoc = async (docId) => {
  try {
    const data = await api(`/api/docs/documents/${encodeURIComponent(docId)}`);
    const doc = data.document;
    const wrap = document.getElementById("doc-preview-wrap");
    switchDocSubtab("docs");
    wrap.classList.remove("hidden");
    document.getElementById("doc-preview-title").textContent = `${doc.title} (${doc.doc_label})`;
    document.getElementById("doc-preview-rendered").innerHTML = renderMarkdownHtml(doc.content || "");
    document.getElementById("doc-dl-docx").href = `/api/docs/documents/${encodeURIComponent(doc.id)}/download?format=docx`;
    document.getElementById("doc-dl-md").href = `/api/docs/documents/${encodeURIComponent(doc.id)}/download?format=md`;
    document.getElementById("doc-dl-html").href = `/api/docs/documents/${encodeURIComponent(doc.id)}/download?format=html`;
    wrap.scrollIntoView({ behavior: "smooth" });
  } catch (err) {
    toast(err.message, "err");
  }
};

window.deleteSavedDoc = async (docId) => {
  try {
    await api(`/api/docs/documents/${encodeURIComponent(docId)}`, { method: "DELETE" });
    toast("Document deleted.");
    document.getElementById("doc-preview-wrap").classList.add("hidden");
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  }
};

// =========================================================================
// PROJECT HELPER: DEVELOPERS & TIMELINE TASKS
// =========================================================================
function resetDeveloperForm() {
  document.getElementById("dev-edit-id").value = "";
  document.getElementById("dev-name-input").value = "";
  document.getElementById("dev-role-input").value = "";
  document.getElementById("dev-skills-input").value = "";
  document.getElementById("dev-capacity-input").value = "40";
  document.getElementById("btn-save-developer").textContent = "+ Add Developer";
  document.getElementById("btn-cancel-edit-dev").classList.add("hidden");
}

function parseSkillsList(raw) {
  if (Array.isArray(raw)) return raw.map((s) => String(s).trim()).filter(Boolean);
  return String(raw || "").split(",").map((s) => s.trim()).filter(Boolean);
}

function renderDevelopersTable(proj) {
  const devs = proj?.developers || [];
  document.getElementById("ws-dev-count-tag").textContent = `${devs.length} Developer${devs.length === 1 ? "" : "s"}`;
  const tbody = document.getElementById("doc-developers-tbody");
  const assigneeSel = document.getElementById("new-task-assignee");
  if (assigneeSel) {
    assigneeSel.innerHTML = `<option value="">Unassigned</option>` + devs.map((d) =>
      `<option value="${escapeHtml(d.name)}">${escapeHtml(d.name)} (${escapeHtml(d.role || "Developer")})</option>`
    ).join("");
  }

  if (!devs.length) {
    tbody.innerHTML = "<tr><td colspan='5' class='empty-state'>No developers added yet. Add your team above so AI tasks match skills &amp; roles.</td></tr>";
    return;
  }

  tbody.innerHTML = devs.map((d) => {
    const skills = parseSkillsList(d.skills);
    const capText = d.capacity || (d.capacity_hours ? `${d.capacity_hours} hrs/wk` : "40 hrs/wk");
    return `
      <tr>
        <td><strong>${escapeHtml(d.name)}</strong></td>
        <td>${escapeHtml(d.role || "Developer")}</td>
        <td>${skills.map((s) => `<span class="tag">${escapeHtml(s)}</span>`).join(" ") || "<span class='muted'>-</span>"}</td>
        <td>${escapeHtml(capText)}</td>
        <td>
          <div class="table-actions">
            <button class="btn-secondary btn-sm" onclick="editDeveloperRow('${escapeHtml(d.id)}')">Edit</button>
            <button class="btn-danger" onclick="deleteDeveloperRow('${escapeHtml(d.id)}')">Remove</button>
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

window.editDeveloperRow = (devId) => {
  const proj = state.docProjects.find((p) => p.id === state.activeProjectId);
  const dev = (proj?.developers || []).find((d) => d.id === devId);
  if (!dev) return;
  document.getElementById("dev-add-drawer")?.classList.remove("hidden");
  document.getElementById("dev-edit-id").value = dev.id;
  document.getElementById("dev-name-input").value = dev.name || "";
  document.getElementById("dev-role-input").value = dev.role || "";
  document.getElementById("dev-skills-input").value = parseSkillsList(dev.skills).join(", ");
  const capNum = parseInt(String(dev.capacity || dev.capacity_hours || "40").replace(/[^0-9]/g, ""), 10) || 40;
  document.getElementById("dev-capacity-input").value = String(capNum);
  document.getElementById("btn-save-developer").textContent = "Update Developer";
  document.getElementById("btn-cancel-edit-dev").classList.remove("hidden");
  document.getElementById("dev-name-input").focus();
};

document.getElementById("btn-toggle-add-dev")?.addEventListener("click", () => {
  document.getElementById("dev-add-drawer")?.classList.toggle("hidden");
});
document.getElementById("btn-close-add-dev")?.addEventListener("click", () => {
  document.getElementById("dev-add-drawer")?.classList.add("hidden");
});
document.getElementById("btn-toggle-doc-writer")?.addEventListener("click", () => {
  document.getElementById("doc-writer-drawer")?.classList.toggle("hidden");
});
document.getElementById("btn-close-doc-writer")?.addEventListener("click", () => {
  document.getElementById("doc-writer-drawer")?.classList.add("hidden");
});

window.deleteDeveloperRow = async (devId) => {
  if (!state.activeProjectId) return;
  try {
    await api(`/api/docs/projects/${encodeURIComponent(state.activeProjectId)}/developers/${encodeURIComponent(devId)}`, { method: "DELETE" });
    toast("Developer removed.");
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  }
};

document.getElementById("btn-cancel-edit-dev").addEventListener("click", resetDeveloperForm);

document.getElementById("btn-save-developer").addEventListener("click", async () => {
  if (!state.activeProjectId) return toast("Open a project first.", "err");
  const devId = document.getElementById("dev-edit-id").value.trim();
  const hrs = parseInt(document.getElementById("dev-capacity-input").value || "40", 10) || 40;
  const payload = {
    name: document.getElementById("dev-name-input").value.trim(),
    role: document.getElementById("dev-role-input").value.trim(),
    skills: document.getElementById("dev-skills-input").value.trim(),
    capacity: `${hrs} hrs/wk`
  };
  if (!payload.name) return toast("Developer name is required.", "err");

  try {
    const url = devId
      ? `/api/docs/projects/${encodeURIComponent(state.activeProjectId)}/developers/${encodeURIComponent(devId)}`
      : `/api/docs/projects/${encodeURIComponent(state.activeProjectId)}/developers`;
    await api(url, { method: devId ? "PUT" : "POST", body: JSON.stringify(payload) });
    toast(devId ? "Developer updated." : "Developer saved.");
    resetDeveloperForm();
    document.getElementById("dev-add-drawer")?.classList.add("hidden");
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  }
});

function renderTasksTable(proj) {
  const tasks = proj?.tasks || [];
  const devs = proj?.developers || [];
  const tbody = document.getElementById("doc-tasks-tbody");
  if (!tasks.length) {
    tbody.innerHTML = "<tr><td colspan='7' class='empty-state'>No tasks created yet. Upload a scope document, add developers, and click <strong>Generate Tasks (AI)</strong>.</td></tr>";
    return;
  }

  const statuses = [
    ["TODO", "Todo"],
    ["IN_PROGRESS", "In Progress"],
    ["BLOCKED", "Blocked"],
    ["DONE", "Done"]
  ];
  const prios = [
    ["HIGH", "High"],
    ["MEDIUM", "Medium"],
    ["LOW", "Low"]
  ];

  tbody.innerHTML = tasks.map((t) => {
    const curAssignee = (t.assigned_to || "").trim();
    const devOpts = [`<option value="">Unassigned</option>`].concat(
      devs.map((d) => `<option value="${escapeHtml(d.name)}" ${curAssignee.toLowerCase() === (d.name || "").toLowerCase() ? "selected" : ""}>${escapeHtml(d.name)} (${escapeHtml(d.role || "Dev")})</option>`)
    ).join("");
    const curStatus = String(t.status || "TODO").toUpperCase();
    const statusOpts = statuses.map(([val, lbl]) => `<option value="${val}" ${curStatus === val ? "selected" : ""}>${lbl}</option>`).join("");
    const curPrio = String(t.priority || "MEDIUM").toUpperCase();
    const prioOpts = prios.map(([val, lbl]) => `<option value="${val}" ${curPrio === val ? "selected" : ""}>${lbl}</option>`).join("");
    const reqSkills = parseSkillsList(t.required_skills).join(", ");

    return `
      <tr data-task-id="${escapeHtml(t.id)}">
        <td>
          <div class="cell-stack">
            <div class="list-item-meta"><span class="tag">${escapeHtml(t.task_key || "TASK")}</span> &bull; Week ${escapeHtml(String(t.week_number || 1))}</div>
            <input class="tbl-inp task-title-inp" type="text" value="${escapeHtml(t.title || "")}" />
            <input class="tbl-inp task-phase-inp" type="text" value="${escapeHtml(t.phase || "build")}" placeholder="Phase" />
            <input class="tbl-inp task-desc-inp" type="text" value="${escapeHtml(t.description || "")}" placeholder="Task details" />
          </div>
        </td>
        <td>
          <input class="tbl-inp task-skills-inp" type="text" value="${escapeHtml(reqSkills)}" placeholder="Skills" />
        </td>
        <td>
          <select class="tbl-sel task-dev-sel">${devOpts}</select>
          <div class="list-item-meta">${escapeHtml(t.assigned_role || "")}</div>
        </td>
        <td>
          <div class="cell-stack">
            <input class="tbl-inp task-start-inp" type="date" value="${escapeHtml(t.start_date || "")}" />
            <input class="tbl-inp task-due-inp" type="date" value="${escapeHtml(t.due_date || "")}" />
          </div>
        </td>
        <td>
          <div class="cell-stack">
            <input class="tbl-inp-xs task-hours-inp" type="number" min="1" value="${escapeHtml(String(t.estimated_hours || 8))}" />
            <select class="tbl-sel task-prio-sel">${prioOpts}</select>
          </div>
        </td>
        <td>
          <select class="tbl-sel task-status-sel">${statusOpts}</select>
        </td>
        <td>
          <div class="table-actions">
            <button class="btn-primary btn-sm" onclick="saveTaskRow('${escapeHtml(t.id)}')">Save</button>
            <button class="btn-danger" onclick="deleteTaskRow('${escapeHtml(t.id)}')">Delete</button>
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

window.saveTaskRow = async (taskId) => {
  if (!state.activeProjectId) return;
  const row = document.querySelector(`tr[data-task-id="${CSS.escape(taskId)}"]`);
  if (!row) return;
  const payload = {
    title: row.querySelector(".task-title-inp").value.trim(),
    phase: row.querySelector(".task-phase-inp").value.trim(),
    description: row.querySelector(".task-desc-inp").value.trim(),
    required_skills: row.querySelector(".task-skills-inp").value.trim(),
    assigned_to: row.querySelector(".task-dev-sel").value,
    start_date: row.querySelector(".task-start-inp").value,
    due_date: row.querySelector(".task-due-inp").value,
    estimated_hours: parseInt(row.querySelector(".task-hours-inp").value || "8", 10) || 8,
    priority: row.querySelector(".task-prio-sel").value,
    status: row.querySelector(".task-status-sel").value
  };
  try {
    await api(`/api/docs/projects/${encodeURIComponent(state.activeProjectId)}/tasks/${encodeURIComponent(taskId)}`, {
      method: "PUT",
      body: JSON.stringify(payload)
    });
    toast("Task updated.");
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  }
};

window.deleteTaskRow = async (taskId) => {
  if (!state.activeProjectId) return;
  try {
    await api(`/api/docs/projects/${encodeURIComponent(state.activeProjectId)}/tasks/${encodeURIComponent(taskId)}`, {
      method: "DELETE"
    });
    toast("Task deleted.");
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  }
};

document.getElementById("btn-generate-tasks").addEventListener("click", async () => {
  if (!state.activeProjectId) return toast("Open a project first.", "err");
  const btn = document.getElementById("btn-generate-tasks");
  const spin = document.getElementById("doc-tasks-spinner");
  btn.disabled = true;
  spin.classList.remove("hidden");
  try {
    const res = await api(`/api/docs/projects/${encodeURIComponent(state.activeProjectId)}/tasks/generate`, {
      method: "POST",
      body: "{}"
    });
    toast(res.used_llm
      ? `Generated ${(res.tasks || []).length} skill-matched tasks via ${res.model}!`
      : `Generated ${(res.tasks || []).length} baseline timeline tasks.`);
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    spin.classList.add("hidden");
  }
});

document.getElementById("btn-toggle-add-task").addEventListener("click", () => {
  document.getElementById("task-add-drawer").classList.toggle("hidden");
});
document.getElementById("btn-close-add-task").addEventListener("click", () => {
  document.getElementById("task-add-drawer").classList.add("hidden");
});

document.getElementById("btn-create-task").addEventListener("click", async () => {
  if (!state.activeProjectId) return toast("Open a project first.", "err");
  const payload = {
    title: document.getElementById("new-task-title").value.trim(),
    assigned_to: document.getElementById("new-task-assignee").value,
    start_date: document.getElementById("new-task-start").value,
    due_date: document.getElementById("new-task-due").value,
    required_skills: document.getElementById("new-task-skills").value.trim(),
    priority: document.getElementById("new-task-priority").value.toUpperCase(),
    estimated_hours: parseInt(document.getElementById("new-task-hours").value || "8", 10) || 8,
    description: document.getElementById("new-task-desc").value.trim(),
    status: "TODO"
  };
  if (!payload.title) return toast("Task title is required.", "err");
  try {
    await api(`/api/docs/projects/${encodeURIComponent(state.activeProjectId)}/tasks`, {
      method: "POST",
      body: JSON.stringify(payload)
    });
    document.getElementById("new-task-title").value = "";
    document.getElementById("new-task-skills").value = "";
    document.getElementById("new-task-desc").value = "";
    document.getElementById("task-add-drawer").classList.add("hidden");
    toast("Task added.");
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  }
});

// =========================================================================
// TESTING HELPER AGENT (SWAGGER URL + INPUT/OUTPUT JSON CONTRACT)
// =========================================================================
document.getElementById("btn-toggle-new-test").addEventListener("click", () => {
  switchSubtab("testing", "run");
  document.getElementById("testing-setup-panel").classList.remove("hidden");
  document.getElementById("test-swagger-url").focus();
});
document.getElementById("btn-close-new-test").addEventListener("click", () => {
  document.getElementById("testing-setup-panel").classList.add("hidden");
});
document.getElementById("btn-close-case-detail").addEventListener("click", () => {
  document.getElementById("test-case-detail-drawer").classList.add("hidden");
});

document.querySelectorAll("[data-test-cat]").forEach((chip) => {
  chip.addEventListener("click", () => chip.classList.toggle("active"));
});

document.getElementById("test-io-doc-file").addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  const statusEl = document.getElementById("test-doc-file-status");
  if (!file) {
    state.testDocFile = { filename: "", base64: "" };
    statusEl.textContent = "No contract document uploaded yet.";
    return;
  }
  try {
    const b64 = await readFileAsBase64(file);
    state.testDocFile = { filename: file.name, base64: b64 };
    statusEl.textContent = `Loaded ${file.name} (${Math.max(1, Math.round(file.size / 1024))} KB) — click Inspect or Run.`;
    if (file.name.toLowerCase().endsWith(".json")) {
      const txt = await file.text();
      try {
        const parsed = JSON.parse(txt);
        const inp = parsed.input ?? parsed.request ?? parsed.body ?? (Array.isArray(parsed.cases) ? parsed.cases[0]?.input : null);
        const out = parsed.expected_output ?? parsed.output ?? parsed.response ?? (Array.isArray(parsed.cases) ? parsed.cases[0]?.expected_output : null);
        if (inp !== undefined && inp !== null) document.getElementById("test-inline-input").value = JSON.stringify(inp, null, 2);
        if (out !== undefined && out !== null) document.getElementById("test-inline-output").value = JSON.stringify(out, null, 2);
      } catch { /* ignore invalid JSON */ }
    }
  } catch (err) {
    toast(err.message, "err");
  }
});

document.getElementById("btn-test-load-demo").addEventListener("click", () => {
  switchSubtab("testing", "run");
  const demoSwagger = `${window.location.origin}/api/testing/demo/openapi.json`;
  document.getElementById("test-swagger-url").value = demoSwagger;
  document.getElementById("test-base-url").value = window.location.origin;
  document.getElementById("test-inline-input").value = JSON.stringify({
    customer_id: "cust_101",
    amount: 149.5,
    currency: "USD"
  }, null, 2);
  document.getElementById("test-inline-output").value = JSON.stringify({
    ok: true,
    order_id: "ord_demo_101",
    status: "CREATED"
  }, null, 2);
  document.getElementById("testing-setup-panel").classList.remove("hidden");
  toast("Loaded built-in Demo Orders API Swagger & Input/Output JSON contract.");
});

function getSelectedTestCategories() {
  return Array.from(document.querySelectorAll("[data-test-cat].active")).map((c) => c.dataset.testCat);
}

function getSelectedEndpointIds() {
  return Array.from(document.querySelectorAll(".test-ep-checkbox:checked")).map((cb) => cb.value);
}

function buildTestingPayload() {
  return {
    swagger_url: document.getElementById("test-swagger-url").value.trim(),
    base_url: document.getElementById("test-base-url").value.trim(),
    auth_header: document.getElementById("test-auth-header").value.trim(),
    doc_filename: state.testDocFile.filename || "",
    doc_base64: state.testDocFile.base64 || "",
    inline_input_json: document.getElementById("test-inline-input").value.trim(),
    inline_output_json: document.getElementById("test-inline-output").value.trim(),
    selected_endpoint_ids: getSelectedEndpointIds(),
    categories: getSelectedTestCategories(),
    use_llm: document.getElementById("test-use-llm").checked
  };
}

document.getElementById("btn-inspect-swagger").addEventListener("click", async () => {
  const payload = buildTestingPayload();
  if (!payload.swagger_url) return toast("Enter a Swagger / OpenAPI URL first.", "err");
  const btn = document.getElementById("btn-inspect-swagger");
  const spin = document.getElementById("testing-spinner");
  btn.disabled = true;
  spin.classList.remove("hidden");
  try {
    const res = await api("/api/testing/inspect", {
      method: "POST",
      body: JSON.stringify(payload)
    });
    state.inspectedSpec = res.spec;
    const card = document.getElementById("testing-inspect-card");
    card.classList.remove("hidden");
    document.getElementById("test-spec-title").textContent = `${res.spec.title} (v${res.spec.version})`;
    document.getElementById("test-spec-meta").textContent = `Spec: ${res.spec.spec_url} | Base URL: ${res.spec.base_url} | Contract blocks: ${res.contract?.json_blocks_count || 0}`;
    const eps = res.spec.endpoints || [];
    document.getElementById("test-endpoints-count").textContent = `${eps.length} Endpoints`;
    document.getElementById("test-endpoints-checklist").innerHTML = !eps.length
      ? "<div class='empty-state'>No endpoints found in spec.</div>"
      : eps.map((ep) => `
        <label class="endpoint-check-item">
          <input type="checkbox" class="test-ep-checkbox" value="${escapeHtml(ep.id)}" checked />
          <span class="method-badge method-${escapeHtml(ep.method)}">${escapeHtml(ep.method)}</span>
          <div style="min-width:0;flex:1;">
            <div style="font-weight:600;color:var(--navy);word-break:break-all;"><code>${escapeHtml(ep.path)}</code></div>
            <div class="list-item-meta">${escapeHtml(ep.summary || "")}</div>
          </div>
        </label>
      `).join("");
    if (res.contract?.sample_input_json && !document.getElementById("test-inline-input").value.trim()) {
      document.getElementById("test-inline-input").value = res.contract.sample_input_json;
    }
    if (res.contract?.sample_output_json && !document.getElementById("test-inline-output").value.trim()) {
      document.getElementById("test-inline-output").value = res.contract.sample_output_json;
    }
    toast(`Inspected ${eps.length} endpoints from ${res.spec.title}.`);
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    spin.classList.add("hidden");
  }
});

document.getElementById("btn-run-testing-agent").addEventListener("click", async () => {
  const payload = buildTestingPayload();
  if (!payload.swagger_url) return toast("Enter a Swagger / OpenAPI URL first.", "err");
  const btn = document.getElementById("btn-run-testing-agent");
  const spin = document.getElementById("testing-spinner");
  btn.disabled = true;
  spin.classList.remove("hidden");
  try {
    const res = await api("/api/testing/run", {
      method: "POST",
      body: JSON.stringify(payload)
    });
    renderTestReport(res.run);
    await loadTestingRuns();
    toast(`Completed ${res.run.summary?.total || 0} API test cases (${res.run.summary?.pass_rate || 0}% passed).`);
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    spin.classList.add("hidden");
  }
});

function renderTestReport(run) {
  if (!run) return;
  state.activeTestRun = run;
  const s = run.summary || {};
  const card = document.getElementById("testing-report-card");
  card.classList.remove("hidden");
  document.getElementById("test-case-detail-drawer").classList.add("hidden");

  document.getElementById("test-report-title").textContent = `Report: ${run.api_title || "Swagger API"}`;
  document.getElementById("test-report-meta").textContent = `Run ${run.id} | Base: ${run.base_url} | ${run.used_llm ? `LLM (${run.model || "gpt-4o"})` : "Deterministic Contract Engine"}`;

  const stPill = document.getElementById("test-report-status");
  stPill.textContent = run.status || "COMPLETED";
  stPill.className = `pill ${run.status === "PASSED" ? "pill-ok" : "pill-warn"}`;

  document.getElementById("test-dl-md").href = `/api/testing/runs/${encodeURIComponent(run.id)}/download?format=md`;
  document.getElementById("test-dl-html").href = `/api/testing/runs/${encodeURIComponent(run.id)}/download?format=html`;
  document.getElementById("test-dl-json").href = `/api/testing/runs/${encodeURIComponent(run.id)}/download?format=json`;

  document.getElementById("test-kpi-total").textContent = String(s.total || 0);
  document.getElementById("test-kpi-passed").textContent = String(s.passed || 0);
  document.getElementById("test-kpi-warned").textContent = String(s.warned || 0);
  document.getElementById("test-kpi-failed").textContent = String((s.failed || 0) + (s.errors || 0));
  document.getElementById("test-kpi-rate").textContent = `${s.pass_rate ?? 0}% (${s.avg_latency_ms ?? 0}ms)`;

  const results = run.results || [];
  const tbody = document.getElementById("test-results-tbody");
  tbody.innerHTML = !results.length
    ? "<tr><td colspan='7' class='empty-state'>No test results recorded.</td></tr>"
    : results.map((r, idx) => {
      const vCls = r.verdict === "PASS" ? "pill-ok" : (r.verdict === "WARN" ? "pill-warn" : "pill-err");
      return `
        <tr>
          <td><span class="pill ${vCls}">${escapeHtml(r.verdict)}</span></td>
          <td><strong>${escapeHtml(r.name)}</strong><div class="list-item-meta">${escapeHtml(r.category)}</div></td>
          <td><span class="method-badge method-${escapeHtml(r.method)}">${escapeHtml(r.method)}</span> <code>${escapeHtml(r.path)}</code></td>
          <td><code>${escapeHtml(JSON.stringify(r.expected_status || []))}</code> / <strong>${escapeHtml(String(r.actual_status || "ERR"))}</strong></td>
          <td>${escapeHtml(String(r.latency_ms ?? 0))} ms</td>
          <td style="max-width:260px;">${escapeHtml((r.notes || []).join(" "))}</td>
          <td><button class="btn-secondary btn-sm" onclick="inspectTestCaseDetail(${idx})">Details</button></td>
        </tr>
      `;
    }).join("");

  document.getElementById("test-report-rendered").innerHTML = renderMarkdownHtml(run.report_markdown || "");
  card.scrollIntoView({ behavior: "smooth" });
}

window.inspectTestCaseDetail = (idx) => {
  const r = (state.activeTestRun?.results || [])[idx];
  if (!r) return;
  const drawer = document.getElementById("test-case-detail-drawer");
  drawer.classList.remove("hidden");
  document.getElementById("test-detail-title").textContent = `${r.verdict}: ${r.name}`;
  document.getElementById("test-detail-request").textContent = JSON.stringify({
    method: r.method,
    url: r.request_url,
    body: r.body
  }, null, 2);
  document.getElementById("test-detail-expected").textContent = r.expected_output !== null && r.expected_output !== undefined
    ? JSON.stringify(r.expected_output, null, 2)
    : `Expected HTTP Status: ${JSON.stringify(r.expected_status || [])}`;
  document.getElementById("test-detail-actual").textContent = typeof r.actual_response === "string"
    ? r.actual_response
    : JSON.stringify(r.actual_response, null, 2);
  drawer.scrollIntoView({ behavior: "smooth" });
};

async function loadTestingRuns() {
  const data = await api("/api/testing/runs");
  state.testingRuns = data.runs || [];
  renderTestingRunsTable();
  updateOverviewBadges();
}

function renderTestingRunsTable() {
  document.getElementById("test-runs-count-tag").textContent = String(state.testingRuns.length);
  const tbody = document.getElementById("test-runs-tbody");
  if (!state.testingRuns.length) {
    tbody.innerHTML = "<tr><td colspan='7' class='empty-state'>No API test runs yet. Enter a Swagger URL and click <strong>Run Testing Helper Agent</strong> above.</td></tr>";
    return;
  }
  tbody.innerHTML = state.testingRuns.map((run) => {
    const s = run.summary || {};
    const cls = run.status === "PASSED" ? "pill-ok" : "pill-warn";
    return `
      <tr>
        <td style="max-width:260px;"><strong>${escapeHtml(run.api_title || "Swagger API")}</strong><div class="list-item-meta" style="word-break:break-all;"><code>${escapeHtml(run.swagger_url || "")}</code></div></td>
        <td>${escapeHtml(String(run.endpoints_tested || 0))}</td>
        <td>${escapeHtml(String(s.passed || 0))} / ${escapeHtml(String(s.total || 0))}</td>
        <td><strong>${escapeHtml(String(s.pass_rate ?? 0))}%</strong></td>
        <td><span class="pill ${cls}">${escapeHtml(run.status || "DONE")}</span></td>
        <td style="white-space:nowrap;">${escapeHtml((run.created_at || "").replace("T", " "))}</td>
        <td>
          <div class="table-actions">
            <button class="btn-secondary btn-sm" onclick="openSavedTestRun('${escapeHtml(run.id)}')">Report</button>
            <button class="btn-danger" onclick="deleteSavedTestRun('${escapeHtml(run.id)}')">Delete</button>
          </div>
        </td>
      </tr>
    `;
  }).join("");
}

window.openSavedTestRun = (id) => {
  const run = state.testingRuns.find((r) => r.id === id);
  if (run) {
    switchSubtab("testing", "run");
    renderTestReport(run);
  }
};

window.deleteSavedTestRun = async (id) => {
  try {
    await api(`/api/testing/runs/${encodeURIComponent(id)}`, { method: "DELETE" });
    toast("Test run deleted.");
    if (state.activeTestRun?.id === id) {
      document.getElementById("testing-report-card").classList.add("hidden");
      state.activeTestRun = null;
    }
    await loadTestingRuns();
  } catch (err) {
    toast(err.message, "err");
  }
};

document.getElementById("btn-refresh-tests").addEventListener("click", () => {
  loadTestingRuns().then(() => toast("Test history refreshed.")).catch((e) => toast(e.message, "err"));
});

// Initial Boot
Promise.all([loadOverview(), loadMasterData(), loadGithubStatus(), loadVms(), loadCicdRuns(), loadDocProjects(), loadTestingRuns()]).catch((err) => {
  toast(`Initialization error: ${err.message}`, "err");
});


// =========================================================================
// SPLIT-SCREEN LOGIN / SIGNUP / OPTIONAL GITHUB SSO / LOGOUT
// =========================================================================
(function initAuthFlow() {
  const gate = document.getElementById("auth-gate");
  const root = document.querySelector(".portal-root");
  if (!gate || !root) return;

  const renderAuth = () => {
    const user = localStorage.getItem("chassis_internal_user");
    if (user) {
      gate.style.display = "none";
      root.style.display = "";
    } else {
      gate.style.display = "grid";
      root.style.display = "none";
    }
  };

  let mode = "signin";
  document.querySelectorAll(".auth-mode-btn").forEach((b) => {
    b.addEventListener("click", () => {
      mode = b.dataset.authMode;
      document.querySelectorAll(".auth-mode-btn").forEach((x) => x.classList.toggle("active", x === b));
      document.getElementById("btn-auth-submit").innerHTML = mode === "signup" ? "Create Account &rarr;" : "Sign In &rarr;";
    });
  });

  document.getElementById("btn-toggle-pw")?.addEventListener("click", (e) => {
    const pw = document.getElementById("auth-password");
    if (!pw) return;
    pw.type = pw.type === "password" ? "text" : "password";
    e.target.textContent = pw.type === "password" ? "Show" : "Hide";
  });

  document.getElementById("auth-forgot-link")?.addEventListener("click", (e) => {
    e.preventDefault();
    toast("Please contact your Algorizz workspace admin to reset your password.");
  });

  document.getElementById("auth-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const email = (document.getElementById("auth-email")?.value || "").trim().toLowerCase();
    const hint = document.getElementById("auth-email-hint");
    if (!email.endsWith("@algorizz.com")) {
      if (hint) hint.style.display = "block";
      return;
    }
    if (hint) hint.style.display = "none";
    localStorage.setItem("chassis_internal_user", email);
    renderAuth();
    toast(`Signed in as ${email}`);
  });

  document.getElementById("btn-github-sso")?.addEventListener("click", () => {
    localStorage.setItem("chassis_internal_user", "github-sso@algorizz.com");
    renderAuth();
    toast("Signed in with GitHub SSO (Optional).");
  });

  document.getElementById("btn-logout")?.addEventListener("click", () => {
    localStorage.removeItem("chassis_internal_user");
    renderAuth();
    toast("Signed out.");
  });

  renderAuth();
})();

// =========================================================================
// Phase 1 Automation: Stage-to-Stage Handoffs & Saved API Auth Profiles
// =========================================================================
(function initAutomationHelpers() {
  const AUTH_PROFILES_KEY = "chassis_saved_auth_profiles";

  function loadAuthProfiles() {
    try {
      const raw = localStorage.getItem(AUTH_PROFILES_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr : [];
    } catch {
      return [];
    }
  }

  function saveAuthProfiles(list) {
    localStorage.setItem(AUTH_PROFILES_KEY, JSON.stringify(list));
  }

  function renderAuthProfiles() {
    const sel = document.getElementById("test-auth-profile-select");
    if (!sel) return;
    const profiles = loadAuthProfiles();
    sel.innerHTML = `<option value="">Saved auth profiles (${profiles.length})...</option>` +
      profiles.map((p, i) => `<option value="${i}">${escapeHtml(p.name)}</option>`).join("");
  }

  document.getElementById("test-auth-profile-select")?.addEventListener("change", (e) => {
    const idx = e.target.value;
    if (idx === "") return;
    const profiles = loadAuthProfiles();
    const item = profiles[Number(idx)];
    const input = document.getElementById("test-auth-header");
    if (item && input) {
      input.value = item.value;
      toast(`Applied auth profile "${item.name}".`);
    }
  });

  document.getElementById("btn-save-auth-profile")?.addEventListener("click", () => {
    const input = document.getElementById("test-auth-header");
    const nameInput = document.getElementById("test-auth-profile-name");
    const value = (input?.value || "").trim();
    if (!value) {
      toast("Enter an Authorization header first.", "err");
      return;
    }
    const profiles = loadAuthProfiles();
    const rawName = (nameInput?.value || "").trim();
    const profileName = rawName || `Profile ${profiles.length + 1}`;
    const filtered = profiles.filter((p) => p.name !== profileName);
    filtered.push({ name: profileName, value });
    saveAuthProfiles(filtered);
    renderAuthProfiles();
    const sel = document.getElementById("test-auth-profile-select");
    if (sel) sel.value = String(filtered.length - 1);
    if (nameInput) nameInput.value = "";
    toast(`Saved and selected "${profileName}".`);
  });

  document.getElementById("btn-del-auth-profile")?.addEventListener("click", () => {
    const sel = document.getElementById("test-auth-profile-select");
    if (!sel || sel.value === "") {
      toast("Select a saved profile to delete.", "err");
      return;
    }
    const profiles = loadAuthProfiles();
    const removed = profiles.splice(Number(sel.value), 1)[0];
    saveAuthProfiles(profiles);
    renderAuthProfiles();
    if (removed) toast(`Deleted auth profile "${removed.name}".`);
  });

  // Handoff: Projects & Docs -> Agent Builder
  document.getElementById("btn-ws-send-to-agent")?.addEventListener("click", () => {
    const proj = (state.docProjects || []).find((p) => p.id === state.activeProjectId);
    if (!proj) {
      toast("Open a project first.", "err");
      return;
    }
    const scopeHint = (proj.scope_text || proj.merged_context || "").trim().slice(0, 1200);
    const lines = [
      `${proj.name}: ${proj.description || "Autonomous AI agent"}`,
      proj.tech_stack ? `Tech Stack: ${proj.tech_stack}` : "",
      scopeHint && scopeHint !== proj.description ? `\nScope Notes:\n${scopeHint}` : ""
    ].filter(Boolean);
    const promptEl = document.getElementById("master-prompt");
    if (promptEl) promptEl.value = lines.join("\n");
    if (typeof switchTab === "function") switchTab("master");
    document.querySelector('[data-subtab="master:create"]')?.click();
    toast(`Sent "${proj.name}" scope to Agent Builder.`);
  });

  // Handoff: Agent Builder -> API Testing
  document.getElementById("btn-master-to-testing")?.addEventListener("click", () => {
    if (typeof switchTab === "function") switchTab("testing");
    toast("Ready to test endpoints in API Testing.");
  });

  // Handoff: API Testing -> CI/CD Pipelines
  document.getElementById("btn-test-to-cicd")?.addEventListener("click", () => {
    if (typeof switchTab === "function") switchTab("cicd");
    toast("Ready to configure CI/CD deployment.");
  });

  renderAuthProfiles();
})();

// =========================================================================
// Overview Readiness Strip, Quick Launch, Global Dev Roster & CI/CD Preflight
// =========================================================================
(function initEnterpriseWorkflowUpgrades() {
  const ROSTER_KEY = "chassis_global_dev_roster";

  function loadRoster() {
    try {
      const raw = localStorage.getItem(ROSTER_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr : [];
    } catch {
      return [];
    }
  }

  function saveRoster(list) {
    localStorage.setItem(ROSTER_KEY, JSON.stringify(list));
  }

  function updateRosterCount() {
    const el = document.getElementById("roster-count-tag");
    if (el) el.textContent = String(loadRoster().length);
  }

  function updateOverviewIntelligence() {
    const textEl = document.getElementById("home-attention-text");
    const engineEl = document.getElementById("home-engine-pill");
    if (engineEl) {
      if (state.dbConnected) {
        engineEl.textContent = "DB: PostgreSQL · Connected";
        engineEl.style.background = "#f0fdf4";
        engineEl.style.borderColor = "#bbf7d0";
        engineEl.style.color = "#166534";
      } else {
        engineEl.textContent = "DB: Local Fallback (psql offline)";
        engineEl.style.background = "#fffbeb";
        engineEl.style.borderColor = "#fde68a";
        engineEl.style.color = "#92400e";
      }
    }
    const projectsCount = (state.docProjects || []).length;
    const agentsCount = (state.agents || []).length;
    const testsCount = (state.testingRuns || []).length;
    const reposCount = (state.repos || []).length;
    const vmsCount = (state.vms || []).length;
    const cicdCount = (state.cicdRuns || []).length;

    const setStagePill = (id, label, kind) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.textContent = label;
      el.className = `pill ${kind === "ok" ? "pill-ok" : ""}`;
      if (kind === "warn") {
        el.style.background = "#fffbeb";
        el.style.borderColor = "#fde68a";
        el.style.color = "#92400e";
      } else if (kind === "idle") {
        el.style.background = "#f1f5f9";
        el.style.borderColor = "#e2e8f0";
        el.style.color = "#64748b";
      } else {
        el.style.background = "";
        el.style.borderColor = "";
        el.style.color = "";
      }
    };

    setStagePill(
      "wf-state-plan",
      projectsCount > 0 ? `${projectsCount} Active` : "Not started",
      projectsCount > 0 ? "ok" : "idle"
    );
    setStagePill(
      "wf-state-build",
      agentsCount > 0 && testsCount > 0
        ? `${agentsCount} Agent${agentsCount === 1 ? "" : "s"} · ${testsCount} Test${testsCount === 1 ? "" : "s"}`
        : agentsCount > 0 || testsCount > 0
        ? "In progress"
        : "Not started",
      agentsCount > 0 && testsCount > 0 ? "ok" : agentsCount > 0 || testsCount > 0 ? "warn" : "idle"
    );
    setStagePill(
      "wf-state-deploy",
      cicdCount > 0
        ? `${cicdCount} Run(s)`
        : reposCount > 0 || vmsCount > 0
        ? "Ready to run"
        : "Needs setup",
      cicdCount > 0 ? "ok" : reposCount > 0 || vmsCount > 0 ? "warn" : "idle"
    );

    const readyStages = (projectsCount > 0 ? 1 : 0) + (agentsCount > 0 || testsCount > 0 ? 1 : 0) + (cicdCount > 0 || (reposCount > 0 && vmsCount > 0) ? 1 : 0);
    const meterVal = document.getElementById("sidebar-meter-val");
    const meterFill = document.getElementById("sidebar-meter-fill");
    const meterSub = document.getElementById("sidebar-meter-sub");
    if (meterVal) meterVal.textContent = `${readyStages} / 3`;
    if (meterFill) meterFill.style.width = `${Math.max(8, Math.round((readyStages / 3) * 100))}%`;
    if (meterSub) {
      meterSub.textContent = readyStages === 3 ? "All delivery stages active" : "Plan · Build · Deploy";
    }

    if (!textEl) return;

    if (projectsCount === 0) {
      textEl.textContent = "Start by creating a project or uploading a scope doc / meeting transcript — or run the 5-second Demo API test.";
    } else if (agentsCount === 0) {
      textEl.textContent = `${projectsCount} project(s) ready — send scope straight to Agent Builder to generate your first build plan.`;
    } else if (testsCount === 0) {
      textEl.textContent = `${agentsCount} agent(s) built — run an API contract test before deploying to a VM.`;
    } else if (reposCount === 0 || vmsCount === 0) {
      textEl.textContent = `${testsCount} test report(s) saved — connect a GitHub repo and target VM to run CI/CD Dry-Run.`;
    } else {
      textEl.textContent = `Pipeline healthy: ${projectsCount} project(s) · ${agentsCount} agent(s) · ${testsCount} test run(s) · ${reposCount} repo(s) / ${vmsCount} VM(s).`;
    }
  }

  function updateCicdPreflight() {
    const repoSel = document.getElementById("cicd-repo");
    const vmSel = document.getElementById("cicd-vm");
    const liveChecked = document.querySelector('input[name="cicd-mode"]:checked')?.value === "live";
    const pfRepo = document.getElementById("pf-repo");
    const pfVm = document.getElementById("pf-vm");
    const pfMode = document.getElementById("pf-mode");

    const hasRepo = Boolean(repoSel && repoSel.value);
    const hasVm = Boolean(vmSel && vmSel.value);

    if (pfRepo) {
      pfRepo.className = `preflight-item ${hasRepo ? "ok" : ""}`;
      pfRepo.innerHTML = `${hasRepo ? "&#10003;" : "&#9675;"} Repo`;
    }
    if (pfVm) {
      pfVm.className = `preflight-item ${hasVm ? "ok" : ""}`;
      pfVm.innerHTML = `${hasVm ? "&#10003;" : "&#9675;"} Target VM`;
    }
    if (pfMode) {
      pfMode.className = `preflight-item ${liveChecked ? "warn" : "ok"}`;
      pfMode.innerHTML = liveChecked ? "&#9888; Live Deploy" : "&#10003; Safe Dry-Run";
    }
  }

  function launchDemoApi() {
    if (typeof switchTab === "function") switchTab("testing");
    setTimeout(() => document.getElementById("btn-test-load-demo")?.click(), 120);
  }

  // Quick Launch & Attention Strip Buttons
  document.getElementById("btn-qa-demo-api")?.addEventListener("click", launchDemoApi);
  document.getElementById("qa-pill-demo-api")?.addEventListener("click", launchDemoApi);
  document.getElementById("btn-qa-new-project")?.addEventListener("click", () => {
    if (typeof switchTab === "function") switchTab("docs");
    setTimeout(() => document.getElementById("btn-toggle-new-project")?.click(), 120);
  });
  document.getElementById("qa-pill-project")?.addEventListener("click", () => {
    if (typeof switchTab === "function") switchTab("docs");
    setTimeout(() => document.getElementById("btn-toggle-new-project")?.click(), 120);
  });
  document.getElementById("qa-pill-agent")?.addEventListener("click", () => {
    if (typeof switchTab === "function") switchTab("master");
    setTimeout(() => document.querySelector('[data-subtab="master:create"]')?.click(), 120);
  });
  document.getElementById("qa-pill-cicd")?.addEventListener("click", () => {
    if (typeof switchTab === "function") switchTab("cicd");
  });

  // Global Reusable Developer Roster
  document.getElementById("btn-roster-save")?.addEventListener("click", () => {
    const proj = (state.docProjects || []).find((p) => p.id === state.activeProjectId);
    const devs = proj?.developers || [];
    if (!devs.length) {
      toast("Add at least one developer in this project first.", "err");
      return;
    }
    const existing = loadRoster();
    const map = new Map(existing.map((d) => [d.name.toLowerCase(), d]));
    devs.forEach((d) => {
      if (d.name) {
        map.set(d.name.toLowerCase(), {
          name: d.name,
          role: d.role || "Engineer",
          skills: d.skills || ""
        });
      }
    });
    saveRoster(Array.from(map.values()));
    updateRosterCount();
    toast(`Saved ${devs.length} developer(s) to reusable workspace roster.`);
  });

  document.getElementById("btn-roster-import")?.addEventListener("click", async () => {
    if (!state.activeProjectId) {
      toast("Open a project first.", "err");
      return;
    }
    const roster = loadRoster();
    if (!roster.length) {
      toast("Workspace roster is empty. Save a project team first.", "err");
      return;
    }
    const proj = (state.docProjects || []).find((p) => p.id === state.activeProjectId);
    const existingNames = new Set((proj?.developers || []).map((d) => (d.name || "").toLowerCase()));
    let added = 0;
    for (const dev of roster) {
      if (existingNames.has(dev.name.toLowerCase())) continue;
      try {
        await api(`/api/docs/projects/${encodeURIComponent(state.activeProjectId)}/developers`, {
          method: "POST",
          body: JSON.stringify(dev)
        });
        added++;
      } catch {}
    }
    if (added > 0 && typeof loadDocProjects === "function") {
      await loadDocProjects();
      if (typeof openProjectWorkspace === "function") await openProjectWorkspace(state.activeProjectId);
      toast(`Imported ${added} developer(s) from workspace roster.`);
    } else {
      toast("All roster developers are already assigned to this project.");
    }
  });

  // Live Preflight listeners
  document.getElementById("cicd-repo")?.addEventListener("change", updateCicdPreflight);
  document.getElementById("cicd-vm")?.addEventListener("change", updateCicdPreflight);
  document.querySelectorAll('input[name="cicd-mode"]').forEach((r) => {
    r.addEventListener("change", updateCicdPreflight);
  });

  // Refresh dynamic Overview intelligence & preflight gently after initial API loads
  updateRosterCount();
  updateCicdPreflight();
  setTimeout(updateOverviewIntelligence, 900);
  setTimeout(updateOverviewIntelligence, 2400);
  document.querySelectorAll('[data-tab="home"], [data-jump="home"], #btn-refresh-home').forEach((el) => {
    el.addEventListener("click", () => setTimeout(updateOverviewIntelligence, 350));
  });

  // === Meeting Transcript Upload + Top Auto-Fill Bar in Create Project ===
  document.getElementById("btn-doc-top-scope")?.addEventListener("click", () => {
    document.getElementById("doc-proj-scope-file")?.click();
  });
  document.getElementById("btn-doc-top-transcript")?.addEventListener("click", () => {
    document.getElementById("doc-transcript-file")?.click();
  });
  document.getElementById("doc-proj-scope-file")?.addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const statusEl = document.getElementById("doc-quick-upload-status");
    if (statusEl) statusEl.textContent = `Selected: ${file.name}`;
    const nameEl = document.getElementById("doc-proj-name");
    if (nameEl && !nameEl.value.trim()) {
      nameEl.value = file.name.replace(/\.(pdf|docx)$/i, "").replace(/[_-]+/g, " ").trim();
    }
    toast(`Scope doc "${file.name}" ready — click Save Project to parse & extract.`);
  });
  document.getElementById("btn-doc-trigger-scope")?.addEventListener("click", () => {
    document.getElementById("doc-proj-scope-file")?.click();
  });
  document.getElementById("btn-doc-add-transcript")?.addEventListener("click", () => {
    document.getElementById("doc-transcript-file")?.click();
  });
  document.getElementById("doc-transcript-file")?.addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const ctxEl = document.getElementById("doc-proj-init-ctx");
      if (!ctxEl) return;
      const content = String(reader.result || "").trim();
      const header = `[Meeting Transcript: ${file.name}]`;
      ctxEl.value = ctxEl.value.trim() ? `${ctxEl.value.trim()}\n\n${header}\n${content}` : `${header}\n${content}`;
      const statusEl = document.getElementById("doc-quick-upload-status");
      if (statusEl) statusEl.textContent = `Transcript loaded: ${file.name}`;
      document.getElementById("btn-doc-autofill-notes")?.click();
    };
    reader.readAsText(file);
    e.target.value = "";
  });
  document.getElementById("btn-doc-autofill-notes")?.addEventListener("click", () => {
    const text = (document.getElementById("doc-proj-init-ctx")?.value || "").trim();
    if (!text) {
      toast("Paste notes or upload a meeting transcript first.", "err");
      return;
    }
    const nameEl = document.getElementById("doc-proj-name");
    const descEl = document.getElementById("doc-proj-desc");
    const stackEl = document.getElementById("doc-proj-stack");
    const knownStack = ["Python", "FastAPI", "Flask", "Django", "LangGraph", "Node.js", "React", "Next.js", "TypeScript", "PostgreSQL", "Docker", "Redis", "Salesforce", "Gmail", "OpenAI"];
    const foundStack = knownStack.filter((k) => new RegExp(`\\b${k.replace(".", "\\.")}\\b`, "i").test(text));
    const cleaned = text.replace(/^\[.*?\]\s*/gm, "").trim();
    const sentences = cleaned.split(/(?<=[.!?])\s+|\n+/).map((s) => s.trim()).filter(Boolean);
    if (nameEl && !nameEl.value.trim()) {
      const candidate = (sentences[0] || "New Project").replace(/[.!?]+$/, "");
      nameEl.value = candidate.length > 52 ? candidate.slice(0, 52).replace(/\s+\S*$/, "") : candidate;
    }
    if (descEl && !descEl.value.trim()) {
      descEl.value = (sentences[1] || sentences[0] || "").slice(0, 220);
    }
    if (stackEl && !stackEl.value.trim() && foundStack.length) {
      stackEl.value = foundStack.join(", ");
    }
    toast(`Auto-filled project fields${foundStack.length ? ` (${foundStack.length} stack tags detected)` : ""}.`);
  });

  // === Reuse Linked Repos in Agent Builder -> GitHub Repos ===
  function populateReuseRepoSelectors() {
    const sel = document.getElementById("master-reuse-repo-select");
    const pfProj = document.getElementById("cicd-quickfill-project");
    const repoSet = new Set();
    (state.docProjects || []).forEach((p) => { if (p.repo_name) repoSet.add(p.repo_name.trim()); });
    (state.repos || []).forEach((r) => { if (r.full_name) repoSet.add(r.full_name.trim()); });
    const list = Array.from(repoSet).filter(Boolean);
    if (sel) {
      sel.innerHTML = `<option value="">Pick linked repo (${list.length})...</option>` +
        list.map((r) => `<option value="${escapeHtml(r)}">${escapeHtml(r)}</option>`).join("");
    }
    if (pfProj) {
      const projs = state.docProjects || [];
      pfProj.innerHTML = `<option value="">Quick fill from Project (${projs.length})...</option>` +
        projs.map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`).join("");
    }
  }
  document.getElementById("btn-reuse-to-tools")?.addEventListener("click", () => {
    const val = document.getElementById("master-reuse-repo-select")?.value;
    if (!val) return toast("Pick a linked repo first.", "err");
    const inp = document.getElementById("tools-repo-input");
    if (inp) { inp.value = val; inp.focus(); }
    toast(`Filled Tools Repo with "${val}".`);
  });
  document.getElementById("btn-reuse-to-agent")?.addEventListener("click", () => {
    const val = document.getElementById("master-reuse-repo-select")?.value;
    if (!val) return toast("Pick a linked repo first.", "err");
    const inp = document.getElementById("agent-repo-input");
    if (inp) { inp.value = val; inp.focus(); }
    toast(`Filled Agent Repo with "${val}".`);
  });

  // === CI/CD Quick Fill from Project + 1-Click Linked Repo Bridge ===
  window.refreshAutomationContext = () => {
    populateReuseRepoSelectors();
    updateOverviewIntelligence();
    if (typeof renderTools === "function") renderTools();
  };

  let pendingCicdProjectRepo = "";
  document.getElementById("cicd-quickfill-project")?.addEventListener("change", (e) => {
    const pid = e.target.value;
    const connectBtn = document.getElementById("btn-cicd-connect-proj-repo");
    if (!pid) {
      if (connectBtn) connectBtn.classList.add("hidden");
      return;
    }
    const proj = (state.docProjects || []).find((p) => p.id === pid);
    if (!proj) return;
    const slug = String(proj.name || "app").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    const hostEl = document.getElementById("cicd-hostname");
    const branchEl = document.getElementById("cicd-branch");
    const acrEl = document.getElementById("cicd-acr-repo");
    if (hostEl) hostEl.value = `dev.${slug}.algorizz.com`;
    if (branchEl && !branchEl.value.trim()) branchEl.value = "dev";
    if (acrEl) acrEl.value = slug;

    const repoName = (proj.repo_name || "").trim();
    const repoSel = document.getElementById("cicd-repo");
    if (repoName && repoSel) {
      const matched = (state.repos || []).find((r) => (r.full_name || "").toLowerCase() === repoName.toLowerCase());
      if (matched) {
        repoSel.value = matched.id;
        if (connectBtn) connectBtn.classList.add("hidden");
      } else if (connectBtn) {
        pendingCicdProjectRepo = repoName;
        connectBtn.textContent = `+ Connect "${repoName}"`;
        connectBtn.classList.remove("hidden");
      }
    } else if (connectBtn) {
      connectBtn.classList.add("hidden");
    }
    updateCicdPreflight();
    toast(`Auto-filled deployment settings from "${proj.name}".`);
  });

  document.getElementById("btn-cicd-connect-proj-repo")?.addEventListener("click", async () => {
    if (!pendingCicdProjectRepo) return;
    try {
      await api("/api/github/repos/connect", {
        method: "POST",
        body: JSON.stringify({ repo: pendingCicdProjectRepo, target_branch: "dev", verify_ssh: false })
      });
      if (typeof loadRepos === "function") await loadRepos();
      const repoSel = document.getElementById("cicd-repo");
      const matched = (state.repos || []).find((r) => (r.full_name || "").toLowerCase() === pendingCicdProjectRepo.toLowerCase());
      if (repoSel && matched) repoSel.value = matched.id;
      document.getElementById("btn-cicd-connect-proj-repo")?.classList.add("hidden");
      updateCicdPreflight();
      toast(`Connected "${pendingCicdProjectRepo}" to CI/CD.`);
    } catch (err) {
      toast(err.message, "err");
    }
  });

  setTimeout(populateReuseRepoSelectors, 1100);
  setTimeout(populateReuseRepoSelectors, 2600);
  document.querySelectorAll('[data-tab="master"], [data-tab="cicd"], [data-subtab="master:sources"]').forEach((el) => {
    el.addEventListener("click", () => setTimeout(populateReuseRepoSelectors, 200));
  });
})();
