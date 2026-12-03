const PRESETS = {
  gmail: "I want to make an agent that will be connected through my gmail and it will classify my mails into 3 parts enquiry, support, other",
  cicd: "Create a CI/CD DevOps agent that connects to the dev branch of my GitHub repo via SSH and automatically sets up CI/CD deployment on my target VM",
  summary: "Create a support ticket summarizer agent that analyzes incoming customer transcripts and produces action items"
};

const TAB_TITLES = {
  home: "Portal Overview",
  master: "Master Agent Builder",
  github: "GitHub SSH & Repositories",
  vms: "Virtual Machines",
  cicd: "CI/CD Pipelines (dev -> VM)",
  docs: "Project Doc Helper"
};

const state = {
  agents: [],
  tools: [],
  github: null,
  repos: [],
  vms: [],
  cicdRuns: [],
  deploymentRecords: [],
  docProjects: [],
  activeProjectId: "",
  activeDocType: "arch",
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
function switchTab(tab) {
  document.querySelectorAll(".nav-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tab}`);
  });
  document.getElementById("active-blade-title").textContent = TAB_TITLES[tab] || "Portal";
}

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

// Top-left Create Drawer toggles on each tab
document.getElementById("btn-toggle-new-agent").addEventListener("click", () => {
  const panel = document.getElementById("master-create-panel");
  panel.classList.toggle("hidden");
  if (!panel.classList.contains("hidden")) document.getElementById("master-prompt").focus();
});
document.getElementById("btn-close-new-agent").addEventListener("click", () => {
  document.getElementById("master-create-panel").classList.add("hidden");
});
document.getElementById("btn-close-master-result").addEventListener("click", () => {
  document.getElementById("master-result-card").classList.add("hidden");
});

document.getElementById("btn-toggle-new-repo").addEventListener("click", () => {
  document.getElementById("repo-connect-panel").scrollIntoView({ behavior: "smooth" });
  document.getElementById("repo-connect-input").focus();
});
document.getElementById("btn-toggle-gh-ssh").addEventListener("click", () => {
  document.getElementById("gh-ssh-panel").scrollIntoView({ behavior: "smooth" });
  document.getElementById("gh-private-key").focus();
});
document.getElementById("btn-test-gh-ssh-top").addEventListener("click", () => {
  document.getElementById("btn-test-gh-ssh").click();
});
document.getElementById("btn-discover-repos-top").addEventListener("click", () => {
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
  document.getElementById("cicd-create-panel").classList.toggle("hidden");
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
    { label: "GitHub SSH & Repositories", type: "Service", tab: "github" },
    { label: "Virtual Machines", type: "Service", tab: "vms" },
    { label: "CI/CD Pipelines (dev -> VM)", type: "Service", tab: "cicd" },
    { label: "Project Doc Helper", type: "Service", tab: "docs" },
    ...state.agents.map((a) => ({ label: a.agent_name, type: "Agent", tab: "master" })),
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

  document.getElementById("badge-agents").textContent = `Agents: ${state.agents.length}`;
  document.getElementById("badge-repos").textContent = `Repos: ${state.repos.length}`;
  document.getElementById("badge-vms").textContent = `VMs: ${state.vms.length}`;
  document.getElementById("badge-docs").textContent = `Docs: ${state.totalDocsCount}`;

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
  document.getElementById("home-stat-agents").textContent = String(state.agents.length);
  document.getElementById("home-stat-repos").textContent = String(state.repos.length);
  document.getElementById("home-stat-vms").textContent = String(state.vms.length);
  document.getElementById("home-stat-docs").textContent = `${state.docProjects.length} / ${state.totalDocsCount}`;
  document.getElementById("home-tools-count").textContent = String(state.tools.length);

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
  Promise.all([loadOverview(), loadMasterData(), loadGithubStatus(), loadVms(), loadCicdRuns(), loadDocProjects()])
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
  const [toolsRes, agentsRes] = await Promise.all([
    api("/api/master/tools"),
    api("/api/master/agents")
  ]);
  state.tools = toolsRes.tools || [];
  state.agents = agentsRes.agents || [];
  renderTools();
  renderGeneratedAgents();
  updateOverviewBadges();
}

function renderTools() {
  const tbody = document.getElementById("tools-registry-tbody");
  if (!state.tools.length) {
    tbody.innerHTML = "<tr><td colspan='4' class='empty-state'>No tools registered in tools.json.</td></tr>";
    return;
  }
  tbody.innerHTML = state.tools.map((t) => `
    <tr>
      <td><strong>${escapeHtml(t.display_name || t.name)}</strong></td>
      <td><code>${escapeHtml(t.name)}</code></td>
      <td><span class="pill">${escapeHtml(t.category || "tool")}</span></td>
      <td>${escapeHtml(t.description)}</td>
    </tr>
  `).join("");
}

function renderGeneratedAgents() {
  document.getElementById("agents-count-tag").textContent = `${state.agents.length} Agents`;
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
  document.getElementById("repos-count-tag").textContent = `${state.repos.length} Repositories`;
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
  document.getElementById("cicd-count-tag").textContent = `${state.cicdRuns.length} Runs`;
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
  if (run) displayCicdRun(run);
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
// PROJECT DOC HELPER TAB (TABULAR LIST + OPENED WORKSPACE VIEW)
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
  document.getElementById("doc-proj-name").focus();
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
    tbody.innerHTML = "<tr><td colspan='7' class='empty-state'>No projects created yet. Click <strong>+ New Project</strong> on the top left.</td></tr>";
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
        <td><span class="tag">${escapeHtml(p.phase || "kickoff")}</span></td>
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

window.openProjectWorkspace = async (projectId) => {
  const proj = state.docProjects.find((p) => p.id === projectId);
  if (!proj) return;
  state.activeProjectId = proj.id;

  document.getElementById("doc-projects-table-view").classList.add("hidden");
  document.getElementById("doc-create-panel").classList.add("hidden");
  document.getElementById("doc-project-workspace").classList.remove("hidden");
  document.getElementById("btn-doc-back-list").classList.remove("hidden");

  document.getElementById("ws-proj-title").textContent = proj.name;
  document.getElementById("ws-proj-meta").textContent = `${proj.repo_name || "Workspace"} | Stack: ${proj.tech_stack || "Not set"} | Start: ${proj.start_date || "-"}`;
  document.getElementById("doc-ctx-count").textContent = `${(proj.context_entries || []).length} snapshots`;
  document.getElementById("doc-stored-context").textContent = proj.merged_context || "No context saved yet. Copy a prompt below into Antigravity or Claude and paste the output back.";

  const [advRes, docsRes] = await Promise.all([
    api(`/api/docs/projects/${encodeURIComponent(proj.id)}/advisor`),
    api(`/api/docs/projects/${encodeURIComponent(proj.id)}/documents`)
  ]);
  state.currentAdvisor = advRes.advisor;
  state.projectDocs = docsRes.documents || [];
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

  try {
    let data;
    if (editId) {
      data = await api(`/api/docs/projects/${encodeURIComponent(editId)}`, { method: "PUT", body: JSON.stringify(payload) });
      toast("Project updated.");
    } else {
      data = await api("/api/docs/projects", { method: "POST", body: JSON.stringify(payload) });
      state.activeProjectId = data.project.id;
      toast("Project created.");
    }
    document.getElementById("doc-create-panel").classList.add("hidden");
    await loadDocProjects();
  } catch (err) {
    toast(err.message, "err");
  }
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

// Initial Boot
Promise.all([loadOverview(), loadMasterData(), loadGithubStatus(), loadVms(), loadCicdRuns(), loadDocProjects()]).catch((err) => {
  toast(`Initialization error: ${err.message}`, "err");
});
