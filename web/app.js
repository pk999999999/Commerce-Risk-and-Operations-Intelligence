"use strict";

const $ = id => document.getElementById(id);
const state = { token: null, me: null, view: "overview", alerts: [], orders: [], markets: [], activeAlert: null, searchResults: null, googleReady: false };
const titles = { platform: "Platform administration", overview: "Overview", alerts: "Risk alerts", orders: "Orders", analytics: "Analytics", catalog: "Product catalog", fulfillment: "Fulfillment", team: "Team", "api-keys": "API keys", rules: "Rules & limits", audit: "Audit trail", account: "Account" };
const adminViews = new Set(["catalog", "fulfillment", "team", "api-keys", "rules", "audit"]);
let toastTimer;

function message(id, text, error = false) {
  const node = $(id);
  node.textContent = text;
  node.classList.toggle("is-error", error);
}

function toast(text, error = false) {
  const node = $("toast");
  node.textContent = text;
  node.classList.toggle("is-error", error);
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 4500);
}

function showError(text) {
  const node = $("global-error");
  node.textContent = text;
  node.hidden = false;
}

function clearError() { $("global-error").hidden = true; }

function apiError(body, response) {
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map(item => item.msg || "Check the form fields").join("; ");
  return `Request failed (${response.status})`;
}

async function request(path, options = {}, authenticated = true) {
  const headers = { "Content-Type": "application/json", ...options.headers };
  if (authenticated && state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    if (authenticated && path.startsWith("/api/") && response.status === 401) {
      clearSession("Your session has ended. Sign in again.");
    }
    throw new Error(apiError(body, response));
  }
  return response.json();
}

const post = (path, body, authenticated = true) => request(path, { method: "POST", body: JSON.stringify(body) }, authenticated);
const patch = (path, body) => request(path, { method: "PATCH", body: JSON.stringify(body) });
const dateTime = value => value ? new Date(value).toLocaleString() : "—";
const dateOnly = value => value ? new Date(`${value}T00:00:00`).toLocaleDateString() : "—";
const number = value => new Intl.NumberFormat().format(Number(value || 0));
const money = (value, currency) => value == null ? "—" : `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(Number(value))} ${currency || ""}`.trim();

function cell(row, value, className = "") {
  const td = document.createElement("td");
  td.textContent = value == null || value === "" ? "—" : String(value);
  if (className) td.className = className;
  row.append(td);
  return td;
}

function statusCell(row, value) {
  const td = document.createElement("td");
  const badge = document.createElement("span");
  const normalized = String(value || "neutral").toLowerCase();
  const known = ["open", "investigating", "closed", "high", "critical", "medium", "low", "active", "revoked", "pending", "paid", "delivered"].includes(normalized) ? normalized : "neutral";
  badge.className = `pill pill-${known}`;
  badge.textContent = value || "—";
  td.append(badge);
  row.append(td);
}

function emptyTable(id, columns, text) {
  const tr = document.createElement("tr");
  const td = document.createElement("td");
  td.colSpan = columns;
  td.className = "empty-cell";
  td.textContent = text;
  tr.append(td);
  $(id).replaceChildren(tr);
}

function clearSession(reason = "") {
  state.token = null;
  state.me = null;
  state.activeAlert = null;
  $("new-key-value").textContent = "";
  $("new-key").hidden = true;
  $("password-form").reset();
  $("add-user-form").reset();
  $("workspace").hidden = true;
  $("auth-screen").hidden = false;
  setTab("login");
  message("login-message", reason, !!reason);
}

function setTab(tab) {
  $("login-view").hidden = tab !== "login";
  $("signup-view").hidden = tab !== "signup";
  $("tab-login").classList.toggle("active", tab === "login");
  $("tab-signup").classList.toggle("active", tab === "signup");
  $("tab-login").setAttribute("aria-selected", String(tab === "login"));
  $("tab-signup").setAttribute("aria-selected", String(tab === "signup"));
  $("auth-title").textContent = tab === "login" ? "Retailer sign-in" : "Create a retailer account";
  $("shopper-link").href = tab === "login" ? "/shop#login" : "/shop#signup";
  $("auth-subtitle").textContent = tab === "login" ? "Use your organization ID and work account to continue." : "Create your organization, verify your email and apply to sell.";
}

async function enterSession(token) {
  state.token = token;
  try { state.me = await request("/api/me"); }
  catch (error) { state.token = null; throw error; }
  $("auth-screen").hidden = true;
  $("workspace").hidden = false;
  $("admin-nav").hidden = state.me.role !== "admin";
  $("side-tenant").textContent = state.me.tenant_name;
  $("side-tenant-id").textContent = state.me.tenant_id;
  $("top-tenant").textContent = state.me.tenant_name;
  $("side-email").textContent = state.me.actor;
  $("side-role").textContent = state.me.role;
  const initial = (state.me.actor || "M").charAt(0).toUpperCase();
  $("side-avatar").textContent = initial;
  $("top-avatar").textContent = initial;
  $("profile-email").textContent = state.me.actor;
  $("profile-tenant").textContent = `${state.me.tenant_name} (${state.me.tenant_id})`;
  $("profile-role").textContent = state.me.role;
  $("password-panel").hidden = state.me.auth_methods?.password === false;
  $("platform-link").hidden = true;
  if (state.me.role === "admin") $("platform-link").hidden = !(await request("/api/platform/access")).platform_admin;
  const sellerAdmin = state.me.role === "admin" && $("platform-link").hidden;
  await openView(sellerAdmin ? "catalog" : "overview");
}

async function openView(view) {
  if (!titles[view] || (adminViews.has(view) && state.me?.role !== "admin")) return;
  if (state.view === "api-keys" && view !== "api-keys") {
    $("new-key-value").textContent = "";
    $("new-key").hidden = true;
  }
  state.view = view;
  clearError();
  document.querySelectorAll(".view").forEach(node => { node.hidden = node.id !== `view-${view}`; });
  document.querySelectorAll(".nav-item").forEach(node => {
    node.classList.toggle("active", node.dataset.view === view);
    if (node.dataset.view === view) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  });
  $("breadcrumb-current").textContent = titles[view];
  document.title = `${titles[view]} · Meridian Commerce Intelligence`;
  window.scrollTo({ top: 0, behavior: "auto" });
  const loaders = { platform: loadPlatform, overview: loadOverview, alerts: loadAlerts, orders: loadOrders, analytics: loadAnalytics, catalog: loadSellerProducts, fulfillment: loadSellerOrders, team: loadTeam, "api-keys": loadKeys, rules: loadRules, audit: loadAudit };
  if (loaders[view]) {
    try { await loaders[view](); }
    catch (error) { showError(error.message); }
  }
}

function renderAlerts(id, rows, limit = rows.length) {
  const tbody = $(id);
  tbody.replaceChildren();
  const selection = rows.slice(0, limit);
  if (!selection.length) return emptyTable(id, id === "overview-alerts" ? 4 : 5, "No alerts to show.");
  for (const alert of selection) {
    const tr = document.createElement("tr");
    tr.className = "selectable";
    tr.tabIndex = 0;
    if (state.activeAlert === alert.alert_id && id === "alerts-table") tr.classList.add("selected");
    cell(tr, alert.order_id);
    cell(tr, alert.rule);
    statusCell(tr, alert.severity);
    statusCell(tr, alert.status);
    if (id !== "overview-alerts") cell(tr, dateTime(alert.created_at));
    const activate = () => { openView("alerts").then(() => inspectAlert(alert.alert_id)); };
    tr.addEventListener("click", activate);
    tr.addEventListener("keydown", event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); activate(); } });
    tbody.append(tr);
  }
}

function renderOrders(id, rows, limit = rows.length) {
  const tbody = $(id);
  tbody.replaceChildren();
  const selection = rows.slice(0, limit);
  if (!selection.length) return emptyTable(id, id === "overview-orders" ? 5 : 6, "No orders have arrived yet.");
  for (const order of selection) {
    const tr = document.createElement("tr");
    cell(tr, order.order_id);
    cell(tr, order.market);
    cell(tr, money(order.amount, order.currency));
    statusCell(tr, order.payment_status);
    statusCell(tr, order.shipment_status);
    if (id !== "overview-orders") cell(tr, dateTime(order.order_at));
    tbody.append(tr);
  }
}

function renderMarkets(id, rows) {
  const target = $(id);
  target.replaceChildren();
  if (!rows.length) { target.textContent = "Market sales will appear after order facts are processed."; target.classList.add("empty-state"); return; }
  target.classList.remove("empty-state");
  for (const item of rows) {
    const row = document.createElement("div");
    row.className = "market-row";
    const left = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = item.market;
    const count = document.createElement("small");
    count.textContent = `${number(item.orders)} orders`;
    left.append(title, count);
    const right = document.createElement("b");
    right.textContent = money(item.gross, item.currency);
    row.append(left, right);
    target.append(row);
  }
}

async function loadOverview() {
  $("overview-updated").textContent = "Refreshing workspace data…";
  const results = await Promise.allSettled([request("/api/alerts?limit=100"), request("/api/orders?limit=100"), request("/api/analytics")]);
  const [alerts, orders, markets] = results.map(result => result.status === "fulfilled" ? result.value : null);
  if (alerts) {
    state.alerts = alerts;
    $("metric-alerts").textContent = number(alerts.length);
    $("metric-open").textContent = number(alerts.filter(item => item.status !== "closed").length);
    renderAlerts("overview-alerts", alerts, 6);
  } else emptyTable("overview-alerts", 4, "Alerts are temporarily unavailable.");
  if (orders) {
    state.orders = orders;
    $("metric-orders").textContent = number(orders.length);
    renderOrders("overview-orders", orders, 6);
  } else emptyTable("overview-orders", 5, "Orders are temporarily unavailable.");
  if (markets) {
    state.markets = markets;
    $("metric-markets").textContent = number(new Set(markets.map(item => item.market)).size);
    renderMarkets("overview-markets", markets.slice(0, 6));
  } else $("overview-markets").textContent = "Analytics are temporarily unavailable.";
  $("overview-updated").textContent = `Updated ${new Date().toLocaleTimeString()}`;
  if (results.every(result => result.status === "rejected")) throw new Error("Workspace data could not be loaded. Please try again.");
  if (results.some(result => result.status === "rejected")) showError("Some workspace data is temporarily unavailable. Refresh to try again.");
}

async function loadAlerts() {
  state.alerts = await request("/api/alerts?limit=100");
  renderAlertQueue();
}

function renderAlertQueue() {
  const source = state.searchResults ?? state.alerts;
  const filter = $("alert-status-filter").value;
  const rows = filter === "all" ? source : source.filter(item => item.status === filter);
  $("alert-count").textContent = `${rows.length} shown`;
  renderAlerts("alerts-table", rows);
  $("alert-search-note").textContent = state.searchResults ? "Search covers up to 50 matching alerts." : "Showing up to 100 recent alerts.";
}

async function inspectAlert(id) {
  try {
    const alert = await request(`/api/alerts/${encodeURIComponent(id)}`);
    state.activeAlert = id;
    $("alert-empty").hidden = true;
    $("alert-detail").hidden = false;
    $("detail-title").textContent = alert.rule;
    $("detail-order").textContent = alert.order_id;
    $("detail-severity").textContent = alert.severity;
    $("detail-date").textContent = dateTime(alert.created_at);
    $("detail-evidence").textContent = JSON.stringify(alert.evidence, null, 2);
    $("detail-status").value = alert.status;
    $("alert-status-control").hidden = state.me.role === "viewer";
    message("alert-detail-message", "");
    renderAlertQueue();
  } catch (error) { toast(error.message, true); }
}

async function loadOrders() {
  state.orders = await request("/api/orders?limit=100");
  $("orders-count").textContent = `${state.orders.length} shown`;
  renderOrders("orders-table", state.orders);
}

async function loadAnalytics() {
  const [marketResult, dailyResult] = await Promise.allSettled([request("/api/analytics"), request("/api/analytics/daily")]);
  if (marketResult.status === "fulfilled") renderMarkets("analytics-markets", marketResult.value);
  else $("analytics-markets").textContent = "Market analytics are temporarily unavailable.";
  if (dailyResult.status === "fulfilled") {
    const daily = dailyResult.value;
    const tbody = $("daily-table");
    tbody.replaceChildren();
    if (!daily.length) emptyTable("daily-table", 4, "Daily metrics will appear after reconciliation runs.");
    for (const item of daily) {
      const tr = document.createElement("tr");
      cell(tr, dateOnly(item.day)); cell(tr, item.market); cell(tr, number(item.order_count)); cell(tr, money(item.gross_amount, item.currency));
      tbody.append(tr);
    }
    const totals = new Map();
    for (const item of daily) totals.set(item.day, (totals.get(item.day) || 0) + Number(item.order_count || 0));
    const points = [...totals].sort((a, b) => b[0].localeCompare(a[0])).slice(0, 7).reverse();
    const maximum = Math.max(1, ...points.map(item => item[1]));
    const chart = $("daily-chart"); chart.replaceChildren();
    if (!points.length) chart.textContent = "No daily metrics yet.";
    for (const [day, count] of points) {
      const row = document.createElement("div"); row.className = "bar-row";
      const label = document.createElement("span"); label.textContent = dateOnly(day);
      const track = document.createElement("div"); track.className = "bar-track";
      const fill = document.createElement("div"); fill.className = "bar-fill"; fill.style.width = `${Math.max(2, count / maximum * 100)}%`; track.append(fill);
      const value = document.createElement("b"); value.textContent = number(count);
      row.append(label, track, value); chart.append(row);
    }
  } else { emptyTable("daily-table", 4, "Daily analytics are temporarily unavailable."); $("daily-chart").textContent = "Daily analytics are temporarily unavailable."; }
  if (marketResult.status === "rejected" && dailyResult.status === "rejected") throw new Error("Analytics are temporarily unavailable.");
}

async function loadTeam() {
  const users = await request("/api/admin/users");
  $("team-count").textContent = `${users.length} members`;
  const tbody = $("users-table"); tbody.replaceChildren();
  if (!users.length) return emptyTable("users-table", 4, "No team members found.");
  for (const user of users) {
    const tr = document.createElement("tr");
    cell(tr, user.email);
    const roleCell = document.createElement("td");
    const role = document.createElement("select");
    role.setAttribute("aria-label", `Role for ${user.email}`);
    for (const value of ["viewer", "investigator", "admin"]) { const option = document.createElement("option"); option.value = value; option.textContent = value; role.append(option); }
    role.value = user.role;
    role.disabled = user.email === state.me.actor;
    roleCell.append(role); tr.append(roleCell);
    const accessCell = document.createElement("td");
    const access = document.createElement("select"); access.setAttribute("aria-label", `Access for ${user.email}`);
    for (const [value, label] of [["true", "Active"], ["false", "Disabled"]]) { const option = document.createElement("option"); option.value = value; option.textContent = label; access.append(option); }
    access.value = String(user.active); access.disabled = user.email === state.me.actor;
    accessCell.append(access); tr.append(accessCell);
    const action = document.createElement("td");
    if (user.email !== state.me.actor) {
      const save = document.createElement("button"); save.type = "button"; save.className = "button button-secondary"; save.textContent = "Save";
      save.addEventListener("click", async () => { try { await patch(`/api/admin/users/${user.id}`, { role: role.value, active: access.value === "true" }); toast("Team member updated."); await loadTeam(); } catch (error) { toast(error.message, true); } });
      action.append(save);
    } else action.textContent = "You";
    tr.append(action); tbody.append(tr);
  }
}

async function loadKeys() {
  const keys = await request("/api/admin/api-keys");
  const tbody = $("keys-table"); tbody.replaceChildren();
  if (!keys.length) return emptyTable("keys-table", 5, "No API keys have been created.");
  for (const key of keys) {
    const tr = document.createElement("tr");
    cell(tr, key.label); cell(tr, key.role); cell(tr, dateTime(key.created_at));
    statusCell(tr, key.revoked_at ? "revoked" : "active");
    const td = document.createElement("td");
    if (!key.revoked_at) {
      const revoke = document.createElement("button"); revoke.type = "button"; revoke.className = "button button-danger"; revoke.textContent = "Revoke";
      revoke.addEventListener("click", async () => { if (!confirm(`Revoke the API key “${key.label}”?`)) return; try { await request(`/api/admin/api-keys/${key.id}`, { method: "DELETE" }); toast("API key revoked."); await loadKeys(); } catch (error) { toast(error.message, true); } });
      td.append(revoke);
    }
    tr.append(td); tbody.append(tr);
  }
}

async function loadRules() {
  const [config, rules, markets] = await Promise.all([request("/api/admin/config"), request("/api/admin/market-rules"), request("/api/admin/markets")]);
  const current = config[0];
  $("config-current").textContent = current ? `Current: threshold ${money(current.fraud_amount, "")}, quota ${number(current.daily_event_quota)} events/day (version ${current.version}).` : "No configuration set.";
  if (current) { $("config-form").elements.fraud_amount.value = current.fraud_amount; $("config-form").elements.daily_event_quota.value = current.daily_event_quota; }
  const marketSelect = $("rule-market"); marketSelect.replaceChildren();
  const placeholder = document.createElement("option"); placeholder.value = ""; placeholder.textContent = "Choose market"; marketSelect.append(placeholder);
  for (const market of markets) { const option = document.createElement("option"); option.value = market.code; option.textContent = market.code; marketSelect.append(option); }
  const configBody = $("config-history"); configBody.replaceChildren();
  if (!config.length) emptyTable("config-history", 5, "No organization changes yet.");
  for (const item of config) { const tr = document.createElement("tr"); cell(tr, item.version); cell(tr, money(item.fraud_amount, "")); cell(tr, number(item.daily_event_quota)); cell(tr, item.actor); cell(tr, dateTime(item.created_at)); configBody.append(tr); }
  const rulesBody = $("rule-history"); rulesBody.replaceChildren();
  if (!rules.length) emptyTable("rule-history", 4, "No market overrides yet.");
  for (const item of rules) { const tr = document.createElement("tr"); cell(tr, item.market); cell(tr, item.version); cell(tr, money(item.fraud_amount, "")); cell(tr, item.actor); rulesBody.append(tr); }
}

async function loadAudit() {
  const events = await request("/api/admin/audit");
  const tbody = $("audit-table"); tbody.replaceChildren();
  if (!events.length) return emptyTable("audit-table", 5, "No recorded actions yet.");
  for (const item of events) {
    const tr = document.createElement("tr");
    cell(tr, dateTime(item.created_at)); cell(tr, item.actor); cell(tr, item.action); cell(tr, item.subject);
    const summary = JSON.stringify(item.detail || {});
    const detailCell = document.createElement("td");
    const detail = document.createElement("details");
    const label = document.createElement("summary");
    label.textContent = summary.length > 75 ? `${summary.slice(0, 72)}…` : summary;
    const full = document.createElement("pre");
    full.textContent = JSON.stringify(item.detail || {}, null, 2);
    detail.append(label, full);
    detailCell.append(detail);
    tr.append(detailCell);
    tbody.append(tr);
  }
}

async function exportOrders() {
  try {
    const response = await fetch("/api/export/orders.csv", { headers: { Authorization: `Bearer ${state.token}` } });
    if (!response.ok) throw new Error(`Export failed (${response.status})`);
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a"); link.href = url; link.download = "orders.csv"; document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast("Order export downloaded.");
  } catch (error) { toast(error.message, true); }
}

async function initGoogle() {
  const config = await request("/auth/config", {}, false);
  if (!config.google_client_id) {
    document.querySelectorAll(".or-divider, .google-slot").forEach(node => { node.hidden = true; });
    return;
  }
  for (let attempt = 0; attempt < 40 && !window.google?.accounts?.id; attempt++) await new Promise(resolve => setTimeout(resolve, 100));
  if (!window.google?.accounts?.id) throw new Error("Google sign-in could not load.");
  state.googleReady = true;
  const google = window.google.accounts.id;
  google.initialize({ client_id: config.google_client_id, callback: async ({ credential }) => {
    try {
      if (state.token) {
        await post("/auth/google/link", { credential });
        message("link-message", "Google account linked.");
      } else if (!$("signup-view").hidden) {
        const form = new FormData($("signup-form"));
        const tenant_id = String(form.get("tenant_id") || "");
        const name = String(form.get("name") || "");
        const market = String(form.get("market") || "");
        if (!/^[a-z][a-z0-9-]{2,62}$/.test(tenant_id) || !name.trim() || !market) throw new Error("Enter an organization name, ID, and market first.");
        const result = await post("/auth/google/signup", { tenant_id, name, market, credential }, false);
        await enterSession(result.access_token);
      } else {
        const tenant_id = String(new FormData($("login-form")).get("tenant_id") || "");
        if (!tenant_id.trim()) throw new Error("Enter your organization ID first.");
        const result = await post("/auth/google/login", { tenant_id, credential }, false);
        await enterSession(result.access_token);
      }
    } catch (error) {
      if (state.token) message("link-message", error.message, true);
      else message($("signup-view").hidden ? "login-message" : "signup-message", error.message, true);
    }
  }});
  for (const id of ["google-login", "google-signup", "google-link"]) google.renderButton($(id), { theme: "outline", size: "large", width: 280, text: "continue_with" });
}

$("tab-login").addEventListener("click", () => setTab("login"));
$("tab-signup").addEventListener("click", () => setTab("signup"));
document.querySelectorAll("[data-view]").forEach(button => button.addEventListener("click", () => openView(button.dataset.view)));
document.querySelectorAll("[data-goto]").forEach(button => button.addEventListener("click", () => openView(button.dataset.goto)));

$("login-form").addEventListener("submit", async event => {
  event.preventDefault(); message("login-message", "");
  try {
    const result = await post("/auth/login", Object.fromEntries(new FormData(event.target)), false);
    event.target.reset();
    await enterSession(result.access_token);
  }
  catch (error) { message("login-message", error.message, true); }
});

$("signup-form").addEventListener("submit", async event => {
  event.preventDefault(); message("signup-message", "");
  try {
    const result = await post("/auth/signup", Object.fromEntries(new FormData(event.target)), false);
    message("signup-message", result.message);
    if (result.verification_url) { const link = document.createElement("a"); link.href = result.verification_url; link.textContent = " Verify now (local development)"; $("signup-message").append(link); }
  } catch (error) { message("signup-message", error.message, true); }
});

$("logout").addEventListener("click", async () => {
  try { await request("/auth/logout", { method: "POST" }); clearSession(); }
  catch (error) { clearSession("Sign-out could not be confirmed on the server. Your local session was cleared."); }
});

$("refresh-overview").addEventListener("click", () => loadOverview().catch(error => showError(error.message)));
$("refresh-alerts").addEventListener("click", () => { state.searchResults = null; $("alert-search").value = ""; $("clear-alert-search").hidden = true; loadAlerts().catch(error => showError(error.message)); });
$("refresh-analytics").addEventListener("click", () => loadAnalytics().catch(error => showError(error.message)));
$("refresh-audit").addEventListener("click", () => loadAudit().catch(error => showError(error.message)));
$("alert-status-filter").addEventListener("change", renderAlertQueue);
$("alert-search-form").addEventListener("submit", async event => {
  event.preventDefault();
  const query = $("alert-search").value.trim();
  if (!query) { state.searchResults = null; renderAlertQueue(); return; }
  try { state.searchResults = await request(`/api/alerts/search?q=${encodeURIComponent(query)}`); $("clear-alert-search").hidden = false; renderAlertQueue(); }
  catch (error) { toast(error.message, true); }
});
$("clear-alert-search").addEventListener("click", () => { $("alert-search").value = ""; state.searchResults = null; $("clear-alert-search").hidden = true; renderAlertQueue(); });
$("save-alert").addEventListener("click", async () => {
  if (!state.activeAlert) return;
  try { await patch(`/api/alerts/${encodeURIComponent(state.activeAlert)}/status`, { status: $("detail-status").value }); await loadAlerts(); await inspectAlert(state.activeAlert); message("alert-detail-message", "Status saved."); }
  catch (error) { message("alert-detail-message", error.message, true); }
});
$("export-orders").addEventListener("click", exportOrders);

$("add-user-form").addEventListener("submit", async event => {
  event.preventDefault();
  try { await post("/api/admin/users", Object.fromEntries(new FormData(event.target))); event.target.reset(); message("add-user-message", "Team member added."); await loadTeam(); }
  catch (error) { message("add-user-message", error.message, true); }
});

$("add-key-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    const created = await post("/api/admin/api-keys", Object.fromEntries(new FormData(event.target)));
    $("new-key-value").textContent = created.api_key;
    $("new-key").hidden = false;
    message("key-message", "Key created. Copy it now.");
    event.target.reset();
    await loadKeys();
  } catch (error) { message("key-message", error.message, true); }
});
$("copy-key").addEventListener("click", async () => { try { await navigator.clipboard.writeText($("new-key-value").textContent); toast("API key copied."); } catch { toast("Copy failed. Select the key and copy it manually.", true); } });

$("config-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = new FormData(event.target);
  try { const result = await post("/api/admin/config", { fraud_amount: Number(form.get("fraud_amount")), daily_event_quota: Number(form.get("daily_event_quota")) }); message("config-message", `Version ${result.version} saved.`); await loadRules(); }
  catch (error) { message("config-message", error.message, true); }
});
$("market-rule-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = new FormData(event.target);
  try { const result = await post(`/api/admin/market-rules/${encodeURIComponent(form.get("market"))}`, { fraud_amount: Number(form.get("fraud_amount")) }); message("rule-message", `${result.market} rule version ${result.version} saved.`); await loadRules(); }
  catch (error) { message("rule-message", error.message, true); }
});
$("password-form").addEventListener("submit", async event => {
  event.preventDefault();
  try { await post("/auth/change-password", Object.fromEntries(new FormData(event.target))); event.target.reset(); clearSession("Password changed. Sign in with your new password."); }
  catch (error) { message("password-message", error.message, true); }
});

function resetProductForm() {
  $("product-form").reset();
  $("product-form").elements.product_id.value = "";
  $("product-form-title").textContent = "Add a product";
  message("product-message", "");
}

async function loadSellerProducts() {
  const application = await request("/api/seller/application");
  $("product-form").hidden = application.status !== "approved";
  if (application.status !== "approved") {
    const target = $("seller-products");
    target.textContent = "Seller application: " + application.status + ". ";
    if (application.status === "unregistered") {
      const apply = document.createElement("button");
      apply.textContent = "Apply to sell as " + state.me.tenant_name;
      apply.onclick = async () => {
        try { await post("/api/seller/application", {business_name: state.me.tenant_name}); await loadSellerProducts(); }
        catch (error) { toast(error.message, true); }
      };
      target.append(apply);
    }
    return;
  }
  const products = await request("/api/seller/products");
  const target = $("seller-products");
  target.replaceChildren();
  if (!products.length) { target.textContent = "No products yet. Add your first listing using the form."; return; }
  for (const product of products) {
    const card = document.createElement("article"); card.className = "seller-product";
    const details = document.createElement("div");
    const title = document.createElement("strong"); title.textContent = product.title;
    const meta = document.createElement("p"); meta.className = "muted";
    meta.textContent = `${product.category} · ${money(product.price, "INR")} · ${product.stock} in stock · ${product.active ? "Published" : "Draft"}`;
    details.append(title, meta);
    const actions = document.createElement("div"); actions.className = "seller-actions";
    const edit = document.createElement("button"); edit.type = "button"; edit.className = "button button-secondary"; edit.textContent = "Edit";
    edit.onclick = () => {
      const form = $("product-form");
      for (const field of ["title", "category", "description", "price", "stock"]) form.elements[field].value = product[field];
      form.elements.active.checked = product.active;
      form.elements.product_id.value = product.id;
      $("product-form-title").textContent = "Edit product";
      form.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    const file = document.createElement("input"); file.type = "file"; file.accept = "image/png,image/jpeg,image/webp"; file.className = "image-upload";
    file.setAttribute("aria-label", `Upload image for ${product.title}`);
    file.onchange = async () => {
      if (!file.files?.[0]) return;
      const body = new FormData(); body.append("image", file.files[0]);
      try {
        const response = await fetch(`/api/seller/products/${product.id}/image`, { method: "POST", headers: { Authorization: `Bearer ${state.token}` }, body });
        if (!response.ok) throw new Error(apiError(await response.json().catch(() => null), response));
        toast("Product image uploaded."); await loadSellerProducts();
      } catch (error) { toast(error.message, true); }
    };
    actions.append(edit, file); card.append(details, actions); target.append(card);
  }
}

async function loadSellerOrders() {
  const orders = await request("/api/seller/orders");
  const target = $("seller-orders"); target.replaceChildren();
  if (!orders.length) { target.textContent = "No customer orders yet."; return; }
  for (const order of orders) {
    const card = document.createElement("article"); card.className = "seller-product";
    const details = document.createElement("div");
    const title = document.createElement("strong"); title.textContent = `${order.title} × ${order.quantity}`;
    const address = order.address_snapshot;
    const meta = document.createElement("p"); meta.className = "muted";
    meta.textContent = `${order.customer_name} · ${order.status} · ${money(order.unit_price * order.quantity, "INR")} · ${address.recipient}, ${address.line1}, ${address.city}, ${address.region} ${address.postal_code} · ${address.phone}`;
    details.append(title, meta); card.append(details);
    const next = { placed: "processing", processing: "shipped", shipped: "delivered", return_requested: "returned" }[order.status];
    if (next) {
      const button = document.createElement("button"); button.type = "button"; button.className = "button button-secondary";
      button.textContent = next === "returned" ? "Accept return" : `Mark ${next}`;
      button.onclick = async () => {
        try { await patch(`/api/seller/orders/${order.order_id}/items/${order.item_id}`, { status: next }); toast("Fulfillment updated."); await loadSellerOrders(); }
        catch (error) { toast(error.message, true); }
      };
      card.append(button);
    }
    target.append(card);
  }
}

$("product-form-reset").addEventListener("click", resetProductForm);
$("product-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.target, data = new FormData(form), id = data.get("product_id");
  const body = { title: data.get("title"), category: data.get("category"), description: data.get("description"), price: Number(data.get("price")), stock: Number(data.get("stock")), active: data.has("active") };
  try {
    if (id) await request(`/api/seller/products/${id}`, { method: "PUT", body: JSON.stringify(body) });
    else await post("/api/seller/products", body);
    resetProductForm(); toast("Product saved."); await loadSellerProducts();
  } catch (error) { message("product-message", error.message, true); }
});

setTab(location.hash === "#signup" ? "signup" : "login");
initGoogle().catch(() => { document.querySelectorAll(".google-slot").forEach(node => { node.textContent = "Google sign-in is temporarily unavailable."; }); });
const verification = new URLSearchParams(location.hash.slice(1)).get("verify");
if (verification) {
  post("/auth/verify-email", { token: verification }, false)
    .then(() => message("login-message", "Email verified. Sign in to continue."))
    .catch(error => message("login-message", error.message, true))
    .finally(() => history.replaceState(null, "", location.pathname));
}

async function loadPlatform() {
  const [counts, sellers] = await Promise.all([request("/api/platform/overview"), request("/api/platform/sellers")]);
  $("platform-summary").textContent = Object.entries(counts).map(([key, value]) => key.replaceAll("_", " ") + ": " + value).join(" · ");
  const target = $("applications");
  target.replaceChildren();
  if (!sellers.length) target.textContent = "No applications received.";
  for (const seller of sellers) {
    const row = document.createElement("article");
    row.className = "seller-product";
    const title = document.createElement("strong");
    title.textContent = seller.business_name + " (" + seller.tenant_id + ") · " + seller.status;
    row.append(title);
    for (const status of ["approved", "rejected", "suspended"].filter(value => value !== seller.status)) {
      const action = document.createElement("button");
      action.className = "button button-secondary";
      action.textContent = {approved:"Approve",rejected:"Reject",suspended:"Suspend"}[status];
      action.onclick = async () => {
        if (!confirm(action.textContent + " " + seller.business_name + "?")) return;
        try { await patch("/api/platform/sellers/" + encodeURIComponent(seller.tenant_id), {status}); await loadPlatform(); }
        catch (error) { toast(error.message, true); }
      };
      row.append(action);
    }
    target.append(row);
  }
}
