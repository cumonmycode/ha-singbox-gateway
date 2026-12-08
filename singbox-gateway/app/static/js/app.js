// Каркас панели: вкладки, шапка со статусом, тема.
import { api, h } from "./lib.js";
import { ICONS } from "./icons.js";
import * as overview from "./views/overview.js";
import * as servers from "./views/servers.js";
import * as routing from "./views/routing.js";
import * as bypass from "./views/bypass.js";
import * as connections from "./views/connections.js";
import * as devices from "./views/devices.js";
import * as network from "./views/network.js";
import * as logs from "./views/logs.js";

const VIEWS = [
  { id: "overview", title: "Обзор", module: overview },
  { id: "servers", title: "Серверы", module: servers },
  { id: "routing", title: "Маршрутизация", module: routing },
  { id: "bypass", title: "Обход", module: bypass },
  { id: "connections", title: "Соединения", module: connections },
  { id: "devices", title: "Устройства", module: devices },
  { id: "network", title: "Сеть", module: network },
  { id: "logs", title: "Журнал", module: logs },
];
const STATUS_POLL_MS = 5000;
const THEMES = ["auto", "light", "dark"];
const THEME_TITLES = { auto: "Тема: как в системе", light: "Тема: светлая", dark: "Тема: тёмная" };
const THEME_ICONS = { auto: ICONS.auto, light: ICONS.sun, dark: ICONS.moon };

const viewRoot = document.getElementById("view");
const tabsRoot = document.getElementById("tabs");
let cleanup = null;
let current = null;

function go(id) {
  if (location.hash !== `#${id}`) location.hash = id;
}

function show(id) {
  const view = VIEWS.find((v) => v.id === id) || VIEWS[0];
  if (current === view.id) return;
  current = view.id;
  if (cleanup) cleanup();
  cleanup = null;
  for (const tab of tabsRoot.children) {
    if (tab.dataset.id === view.id) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  viewRoot.replaceChildren();
  document.title = `${view.title} — Sing-box Gateway`;
  cleanup = view.module.render(viewRoot, { go, refreshStatus }) || null;
  window.scrollTo({ top: 0 });
}

function buildTabs() {
  for (const view of VIEWS) {
    tabsRoot.append(h("a", { class: "tab", href: `#${view.id}`, "data-id": view.id },
      h("i", { svg: ICONS[view.id], style: "display:contents" }), h("span", {}, view.title)));
  }
}

// --- шапка ---------------------------------------------------------------------------
const headerState = document.getElementById("header-state");
const headerSub = document.getElementById("header-sub");

async function refreshStatus() {
  try {
    const status = await api("GET", "status");
    const singBox = status.services["sing-box"];
    const problem = status.last_error;
    headerState.className = `chip dot ${problem ? "bad" : singBox.running ? "ok" : "warn"}`;
    headerState.textContent = problem ? "Ошибка настроек" : singBox.running ? "Работает" : "Запускается";
    const server = status.active === "auto" ? `авто → ${status.auto_now || "…"}` : status.active || "нет серверов";
    headerSub.textContent = `${status.network.ip} · ${server}`;
    return status;
  } catch (error) {
    headerState.className = "chip dot bad";
    headerState.textContent = "Нет связи";
    headerSub.textContent = error.message;
    return null;
  }
}

// --- тема ------------------------------------------------------------------------------
const themeButton = document.getElementById("theme-toggle");

function paintTheme() {
  const theme = document.documentElement.dataset.theme;
  themeButton.innerHTML = THEME_ICONS[theme] || ICONS.auto;
  themeButton.title = THEME_TITLES[theme] || THEME_TITLES.auto;
}

themeButton.addEventListener("click", () => {
  const next = THEMES[(THEMES.indexOf(document.documentElement.dataset.theme) + 1) % THEMES.length];
  document.documentElement.dataset.theme = next;
  localStorage.setItem("sbg-theme", next);
  paintTheme();
});

buildTabs();
paintTheme();
window.addEventListener("hashchange", () => show(location.hash.slice(1)));
show(location.hash.slice(1) || "overview");
refreshStatus();
setInterval(() => { if (!document.hidden) refreshStatus(); }, STATUS_POLL_MS);
