// Соединения в реальном времени: какое устройство, к какому сайту и каким маршрутом идёт.
import { ROUTES, api, formatBytes, formatSpeed, h, pageHead, routeChip, segmented, toast } from "../lib.js";
import { ICONS } from "../icons.js";

const POLL_MS = 1500;
const MAX_ROWS = 300;

function duration(start, end) {
  const begin = Date.parse(start);
  if (Number.isNaN(begin)) return "";
  const seconds = Math.max(0, Math.round(((end ? end * 1000 : Date.now()) - begin) / 1000));
  if (seconds < 60) return `${seconds} с`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} мин`;
  return `${Math.floor(seconds / 3600)} ч ${Math.floor((seconds % 3600) / 60)} мин`;
}

/** Домен с возможностью переноса только после точек. */
function hostText(host) {
  return String(host).split(".").flatMap((part, i) => (i ? [".", h("wbr"), part] : [part]));
}

function routeCell(row) {
  return h("div", {}, routeChip(row.route), row.server ? h("div", { class: "conn-sub" }, row.server) : "");
}

export function render(root) {
  let snapshot = null;
  let previous = new Map();
  let speeds = new Map();
  let seen = null;
  let tab = "active";
  let routeFilter = "";
  let query = "";
  let paused = false;

  const stats = h("div", { class: "small muted" });
  const tableBox = h("div", { class: "table-wrap" });
  const search = h("input", { class: "input", type: "search", placeholder: "Сайт, IP или устройство",
    "aria-label": "Поиск по соединениям", autocomplete: "off", spellcheck: "false" });
  search.addEventListener("input", () => { query = search.value.trim().toLowerCase(); paint(); });
  const pause = h("button", { class: "btn btn-sm", type: "button" });
  const paintPause = () => {
    pause.innerHTML = paused ? ICONS.play : ICONS.pause;
    pause.append(paused ? "Продолжить" : "Пауза");
  };
  pause.addEventListener("click", () => { paused = !paused; paintPause(); });
  paintPause();

  const routeOptions = [{ value: "", label: "Все" },
    ...Object.entries(ROUTES).map(([value, info]) => ({ value, label: info.label, tone: info.tone }))];
  root.append(
    pageHead("Соединения", "Кто, куда и каким путём ходит прямо сейчас. Обновляется каждые полторы секунды."),
    h("div", { class: "card" },
      h("div", { class: "conn-toolbar" },
        segmented([{ value: "active", label: "Активные" }, { value: "closed", label: "Недавно закрытые" }], tab,
          (value) => { tab = value; paint(); }),
        search, h("span", { class: "spacer" }), pause),
      h("div", { class: "conn-toolbar" },
        segmented(routeOptions, routeFilter, (value) => { routeFilter = value; paint(); }), h("span", { class: "spacer" }), stats),
      tableBox));

  function measure(rows, time) {
    const next = new Map();
    const nextSpeeds = new Map();
    for (const row of rows) {
      const before = previous.get(row.id);
      next.set(row.id, { up: row.upload, down: row.download, time });
      if (before && time > before.time) {
        const seconds = time - before.time;
        nextSpeeds.set(row.id, { up: (row.upload - before.up) / seconds, down: (row.download - before.down) / seconds });
      }
    }
    previous = next;
    speeds = nextSpeeds;
  }

  function matches(row) {
    if (routeFilter && row.route !== routeFilter) return false;
    if (!query) return true;
    return [row.host, row.ip, row.device, row.source, row.server].some((v) => v && String(v).toLowerCase().includes(query));
  }

  async function closeConnection(row, button) {
    button.disabled = true;
    try {
      await api("DELETE", `connections/${encodeURIComponent(row.id)}`);
      toast(`Соединение с ${row.host} закрыто`);
      await poll(true);
    } catch (error) {
      toast(error.message, "error");
      button.disabled = false;
    }
  }

  function rowElement(row, active) {
    const speed = speeds.get(row.id);
    const fresh = active && seen !== null && !seen.has(row.id);
    const close = active ? h("button", { class: "icon-btn", type: "button", svg: ICONS.trash,
      title: "Закрыть соединение", "aria-label": `Закрыть соединение с ${row.host}` }) : null;
    if (close) close.addEventListener("click", () => closeConnection(row, close));
    return h("tr", { class: fresh ? "fresh" : null },
      h("td", {}, h("div", { class: "conn-host" }, hostText(row.host)),
        h("div", { class: "conn-sub mono" }, `${row.network} · ${row.ip ? `${row.ip}:` : "порт "}${row.port}`)),
      h("td", { class: "conn-hide-sm" }, h("div", {}, row.device || row.source),
        row.device ? h("div", { class: "conn-sub mono" }, row.source) : ""),
      h("td", {}, routeCell(row)),
      h("td", { class: "conn-hide-sm small muted" }, row.rule),
      h("td", { class: "conn-num" }, active && speed ? `↓ ${formatSpeed(speed.down)}` : "",
        h("div", { class: "conn-sub" }, `↓ ${formatBytes(row.download)} ↑ ${formatBytes(row.upload)}`)),
      h("td", { class: "conn-num conn-hide-sm" }, duration(row.start, row.closed_at)),
      h("td", {}, close));
  }

  function paint() {
    if (!snapshot) return;
    const active = tab === "active";
    const rows = (active ? snapshot.connections : snapshot.closed).filter(matches);
    if (active) {
      rows.sort((a, b) => (speeds.get(b.id)?.down || 0) - (speeds.get(a.id)?.down || 0) || (b.start > a.start ? 1 : -1));
    }
    const shown = rows.slice(0, MAX_ROWS);
    const totalDown = [...speeds.values()].reduce((sum, s) => sum + Math.max(0, s.down), 0);
    stats.textContent = `Активных: ${snapshot.connections.length} · сейчас ↓ ${formatSpeed(totalDown)}`
      + (rows.length > MAX_ROWS ? ` · показаны первые ${MAX_ROWS}` : "");
    if (!shown.length) {
      tableBox.replaceChildren(h("div", { class: "empty" }, h("strong", {}, "Пусто"),
        query || routeFilter ? "Под фильтр ничего не подходит." : active ? "Сейчас соединений нет." : "Закрытых соединений пока нет."));
      return;
    }
    tableBox.replaceChildren(h("table", { class: "conn-table" },
      h("thead", {}, h("tr", {}, h("th", {}, "Сайт"), h("th", { class: "conn-hide-sm" }, "Устройство"), h("th", {}, "Маршрут"),
        h("th", { class: "conn-hide-sm" }, "Почему"), h("th", { class: "conn-num" }, "Трафик"),
        h("th", { class: "conn-num conn-hide-sm" }, "Время"), h("th", {}, ""))),
      h("tbody", {}, shown.map((row) => rowElement(row, active)))));
    if (active) seen = new Set(snapshot.connections.map((row) => row.id));
  }

  async function poll(force = false) {
    if ((paused && !force) || document.hidden) return;
    try {
      snapshot = await api("GET", "connections");
    } catch (error) {
      tableBox.replaceChildren(h("div", { class: "notice bad" }, error.message));
      return;
    }
    measure(snapshot.connections, snapshot.time);
    paint();
  }

  poll(true);
  const timer = setInterval(poll, POLL_MS);
  return () => clearInterval(timer);
}
