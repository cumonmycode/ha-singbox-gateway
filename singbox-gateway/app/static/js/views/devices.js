// Устройства: имена, режим маршрутизации для каждого устройства, закреплённые адреса.
import { api, busy, h, pageHead, same, saveBar, segmented, toast } from "../lib.js";
import { ICONS } from "../icons.js";

const MODES = [
  { value: "rules", label: "По правилам", hint: "Как настроено на вкладке «Маршрутизация»" },
  { value: "proxy", label: "Всё через VPN", tone: "proxy" },
  { value: "direct", label: "Напрямую", tone: "direct", hint: "Шлюз не трогает трафик устройства" },
];

/** Что уйдёт на сервер: только устройства, у которых что-то настроено. */
function payload(rows) {
  const result = {};
  for (const row of rows) {
    const pinned = row.pin || row.mode !== "rules";
    if (!row.name && !pinned) continue;
    result[row.mac] = { name: row.name, mode: row.mode, ip: pinned ? row.pinnedIp || row.ip : "" };
  }
  return result;
}

function toRows(devices) {
  return devices.map((d) => ({
    mac: d.mac, ip: d.ip, online: d.online, hostname: d.hostname,
    name: d.name || "", mode: d.mode || "rules", pin: Boolean(d.pinned_ip), pinnedIp: d.pinned_ip || "",
  }));
}

export function render(root) {
  let rows = [];
  let saved = {};
  let filter = "";
  let version = null; // отпечаток списка устройств

  const reload = h("button", { class: "btn", type: "button", svg: ICONS.refresh });
  reload.append("Обновить");
  const search = h("input", { class: "input", type: "search", placeholder: "Поиск по имени, IP или MAC", style: "max-width:320px" });
  const counter = h("span", { class: "small muted" });
  const list = h("div", {});
  const bar = saveBar(save, () => load());
  root.append(
    pageHead("Устройства", "Устройства в сети. Задайте понятные имена и выберите, как шлюз обрабатывает трафик каждого.", reload),
    h("div", { class: "notice info", style: "margin-bottom:14px" },
      "Режим устройства работает, только если оно ходит в интернет через шлюз. Для режимов «Всё через VPN» и «Напрямую» "
      + "шлюз запоминает IP устройства — включите DHCP шлюза на вкладке «Сеть» или закрепите этот адрес в роутере."),
    h("div", { class: "row", style: "margin-bottom:12px" }, search, h("span", { class: "spacer" }), counter),
    list);
  document.body.append(bar.el);

  const changed = () => bar.show(!same(payload(rows), saved));

  async function save() {
    const result = await api("PUT", "devices", { devices: payload(rows), version });
    version = result.version;
    rows = toRows(result.devices);
    saved = payload(rows);
    paint();
    toast("Устройства сохранены");
  }

  function deviceRow(row) {
    const pinBox = h("input", { type: "checkbox", role: "switch", checked: row.pin || row.mode !== "rules",
      disabled: row.mode !== "rules" });
    pinBox.addEventListener("change", () => { row.pin = pinBox.checked; changed(); });
    const name = h("input", { class: "input", value: row.name, placeholder: row.hostname || "Без имени", maxlength: "64",
      "aria-label": `Имя устройства ${row.mac}` });
    name.addEventListener("input", () => { row.name = name.value.trim(); changed(); });
    const info = [row.ip || "нет IP", row.mac];
    if (row.hostname && row.hostname !== row.name) info.push(row.hostname);
    if (row.pinnedIp && row.pinnedIp !== row.ip) info.push(`закреплён ${row.pinnedIp}`);
    return h("div", { class: "device" },
      h("span", { class: `online ${row.online ? "on" : ""}`, title: row.online ? "в сети" : "не в сети" }),
      h("div", { style: "min-width:0" }, name, h("div", { class: "device-info mono" }, info.join(" · "))),
      h("div", { class: "device-controls" },
        segmented(MODES, row.mode, (value) => {
          row.mode = value;
          pinBox.disabled = value !== "rules";
          pinBox.checked = row.pin || value !== "rules";
          changed();
        }),
        h("label", { class: "switch small", title: "Шлюз будет выдавать устройству один и тот же IP" }, pinBox,
          h("span", {}, "Закрепить IP"))));
  }

  function paint() {
    const query = filter.toLowerCase();
    const visible = rows.filter((r) => !query
      || [r.name, r.hostname, r.ip, r.mac].some((value) => (value || "").toLowerCase().includes(query)));
    counter.textContent = `${rows.filter((r) => r.online).length} в сети · всего ${rows.length}`;
    list.replaceChildren(...(visible.length ? visible.map(deviceRow)
      : [h("div", { class: "card empty" }, h("strong", {}, rows.length ? "Ничего не найдено" : "Устройств пока нет"),
        rows.length ? "Измените запрос." : "Шлюз видит устройства, которые недавно обращались к нему или к роутеру.")]));
    changed();
  }

  async function load() {
    try {
      const data = await api("GET", "devices");
      version = data.version;
      rows = toRows(data.devices);
      saved = payload(rows);
      paint();
    } catch (error) {
      list.replaceChildren(h("div", { class: "notice bad" }, error.message));
    }
  }

  search.addEventListener("input", () => { filter = search.value.trim(); paint(); });
  reload.addEventListener("click", () => busy(reload, load));
  load();
  return () => bar.el.remove();
}
