// Журнал: живой вывод служб с фильтром.
import { api, h, pageHead, toast } from "../lib.js";
import { ICONS } from "../icons.js";

const POLL_MS = 2000;
const MAX_LINES = 1500;
// eslint-disable-next-line no-control-regex
const ANSI = /\x1b\[[0-9;]*m/g;
const SOURCES = [["", "Все"], ["gateway", "Шлюз"], ["sing-box", "sing-box"], ["byedpi", "ByeDPI"], ["zapret", "zapret"], ["dnsmasq", "DHCP"]];

function level(text) {
  if (/\b(FATAL|ERROR|PANIC)\b|ошибк/i.test(text)) return "err";
  if (/\bWARN/.test(text)) return "warn";
  return "";
}

export function render(root) {
  let since = 0;
  let entries = [];
  let follow = true;
  let source = "";
  let query = "";

  const sourceSelect = h("select", { class: "input", style: "width:auto", "aria-label": "Источник" },
    SOURCES.map(([value, label]) => h("option", { value }, label)));
  const search = h("input", { class: "input", type: "search", placeholder: "Фильтр", style: "max-width:240px" });
  const followButton = h("button", { class: "btn", type: "button" });
  const copyButton = h("button", { class: "btn btn-ghost", type: "button", svg: ICONS.copy });
  copyButton.append("Копировать");
  const box = h("div", { class: "log", tabindex: "0", "aria-label": "Журнал" });
  root.append(pageHead("Журнал", "Сообщения шлюза, sing-box, ByeDPI, zapret и DHCP. Пригодится, если что-то не работает."),
    h("div", { class: "row", style: "margin-bottom:12px" }, sourceSelect, search, h("span", { class: "spacer" }),
      copyButton, followButton),
    box);

  const paintFollow = () => {
    followButton.innerHTML = follow ? ICONS.pause : ICONS.play;
    followButton.append(follow ? "Пауза" : "Следить");
  };

  const visible = () => entries.filter((e) => (!source || e.source === source)
    && (!query || e.text.toLowerCase().includes(query)));

  function lineEl(entry) {
    const time = new Date(entry.time * 1000).toLocaleTimeString("ru-RU");
    return h("div", { class: level(entry.text) },
      h("span", { class: "t" }, time), " ", h("span", { class: "src" }, entry.source.padEnd(8)), " ", entry.text);
  }

  function paint() {
    const items = visible();
    box.replaceChildren(...(items.length ? items.map(lineEl) : [h("div", { class: "t" }, "Пока пусто")]));
    if (follow) box.scrollTop = box.scrollHeight;
  }

  async function poll() {
    try {
      const { lines } = await api("GET", `logs?since=${since}`);
      if (!lines.length) {
        if (!entries.length) paint();
        return;
      }
      since = lines[lines.length - 1].seq;
      entries = entries.concat(lines.map((l) => ({ ...l, text: l.line.replace(ANSI, "") }))).slice(-MAX_LINES);
      paint();
    } catch (error) {
      box.append(h("div", { class: "err" }, `— ${error.message}`));
    }
  }

  sourceSelect.addEventListener("change", () => { source = sourceSelect.value; paint(); });
  search.addEventListener("input", () => { query = search.value.trim().toLowerCase(); paint(); });
  followButton.addEventListener("click", () => {
    follow = !follow;
    paintFollow();
    if (follow) box.scrollTop = box.scrollHeight;
  });
  box.addEventListener("wheel", () => {
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
    if (follow !== atBottom) { follow = atBottom; paintFollow(); }
  }, { passive: true });
  copyButton.addEventListener("click", async () => {
    const text = visible().map((e) => `${new Date(e.time * 1000).toISOString()} ${e.source} ${e.text}`).join("\n");
    try {
      await navigator.clipboard.writeText(text);
      toast("Журнал скопирован");
    } catch {
      toast("Браузер не дал скопировать — выделите текст вручную", "error");
    }
  });

  paintFollow();
  poll();
  const timer = setInterval(() => { if (!document.hidden) poll(); }, POLL_MS);
  return () => clearInterval(timer);
}
