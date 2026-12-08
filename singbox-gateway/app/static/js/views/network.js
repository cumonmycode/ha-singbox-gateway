// Сеть: DHCP, DNS, ByeDPI и обновление подписок.
import { api, busy, clone, field, h, pageHead, same, saveBar, toast, toggle } from "../lib.js";
import { ICONS } from "../icons.js";

const BYEDPI_PRESETS = [
  { label: "Стандарт (рекомендуется)", args: "--disorder 1 --split 3+s --tlsrec 1+s --auto=torst --timeout 3" },
  { label: "Перестановка пакетов", args: "--disorder 1 --auto=torst --tlsrec 1+s" },
  { label: "Фейковый пакет", args: "--fake -1 --ttl 8 --auto=torst --tlsrec 3+s" },
  { label: "Срочные данные (OOB)", args: "--oob 1 --split 1+s --auto=torst" },
];
const DNS_HINTS = ["1.1.1.1", "1.0.0.1", "8.8.8.8", "9.9.9.9"];
const DHCP_FIRST = 100;
const DHCP_LAST = 199;

function input(value, onInput, attrs = {}) {
  const el = h("input", { class: "input", value: value ?? "", ...attrs });
  el.addEventListener("input", () => onInput(el.value.trim()));
  return el;
}

function subnetHost(ip, last) {
  return ip ? ip.split(".").slice(0, 3).concat(String(last)).join(".") : "";
}

export function render(root) {
  let saved = null;
  let draft = null;
  let status = null;
  const body = h("div", {});
  const bar = saveBar(save, () => { draft = clone(saved); paint(); });
  root.append(pageHead("Сеть", "Как устройства подключаются к шлюзу, какие DNS он использует и как работает ByeDPI."), body);
  document.body.append(bar.el);

  const changed = () => bar.show(!same(draft, saved));

  async function save() {
    await api("PUT", "settings", draft);
    saved = clone(draft);
    changed();
    toast("Настройки сети применены");
  }

  function dhcpCard() {
    const ip = status ? status.network.ip : "";
    const range = h("div", { class: "grid grid-2", style: "margin-top:14px" },
      field("Начало диапазона", input(draft.network.dhcp_start, (v) => { draft.network.dhcp_start = v; changed(); },
        { placeholder: subnetHost(ip, DHCP_FIRST), inputmode: "decimal" })),
      field("Конец диапазона", input(draft.network.dhcp_end, (v) => { draft.network.dhcp_end = v; changed(); },
        { placeholder: subnetHost(ip, DHCP_LAST), inputmode: "decimal" })));
    const warning = h("div", { class: "notice warn", style: "margin-top:14px" },
      h("strong", {}, "Перед включением "), "выключите DHCP-сервер в настройках роутера Huawei (раздел LAN / DHCP), "
      + "иначе в сети будет два сервера и устройства получат случайные настройки. Диапазон — в той же подсети, "
      + "без пересечения с закреплёнными адресами.");
    range.classList.toggle("hidden", !draft.network.dhcp_enabled);
    warning.classList.toggle("hidden", !draft.network.dhcp_enabled);
    return h("div", { class: "card" },
      h("div", { class: "card-head" },
        h("div", {}, h("h2", {}, "DHCP шлюза"),
          h("div", { class: "card-sub" }, `Шлюз сам раздаёт адреса и указывает себя (${ip || "…"}) шлюзом и DNS. `
            + "Так все устройства в доме идут через него без ручной настройки.")),
        toggle("Включён", draft.network.dhcp_enabled, (on) => {
          draft.network.dhcp_enabled = on;
          if (on && !draft.network.dhcp_start) draft.network.dhcp_start = subnetHost(ip, DHCP_FIRST);
          if (on && !draft.network.dhcp_end) draft.network.dhcp_end = subnetHost(ip, DHCP_LAST);
          paint();
        })),
      range, warning);
  }

  function dnsCard() {
    return h("div", { class: "card" },
      h("h2", {}, "DNS"),
      h("div", { class: "card-sub" },
        "Обычные сайты узнают адреса у роутера, а сайты из VPN-списков — через зашифрованный DNS внутри VPN."),
      h("datalist", { id: "dns-hints" }, DNS_HINTS.map((value) => h("option", { value }))),
      h("div", { class: "grid grid-2", style: "margin-top:14px" },
        field("Обычный DNS", input(draft.network.direct_dns, (v) => { draft.network.direct_dns = v; changed(); },
          { placeholder: status ? status.network.gateway : "роутер", list: "dns-hints" }), "Пусто — DNS роутера."),
        field("DNS через VPN (DoH)", input(draft.network.remote_dns, (v) => { draft.network.remote_dns = v; changed(); },
          { placeholder: "1.1.1.1", list: "dns-hints" }), "IP-адрес сервера с поддержкой DNS-over-HTTPS.")));
  }

  function byedpiCard() {
    const preset = h("select", { class: "input", "aria-label": "Готовая стратегия" },
      BYEDPI_PRESETS.map((p) => h("option", { value: p.args }, p.label)),
      h("option", { value: "" }, "Своя"));
    const paintPreset = () => {
      preset.value = BYEDPI_PRESETS.some((p) => p.args === draft.byedpi.args) ? draft.byedpi.args : "";
    };
    const args = input(draft.byedpi.args, (v) => { draft.byedpi.args = v; changed(); paintPreset(); },
      { class: "input mono", spellcheck: "false" });
    preset.addEventListener("change", () => {
      if (!preset.value) return;
      draft.byedpi.args = preset.value;
      args.value = preset.value;
      changed();
    });
    paintPreset();

    const results = h("div", { class: "stack", style: "margin-top:12px" });
    const test = h("button", { class: "btn", type: "button", svg: ICONS.play });
    test.append("Проверить YouTube");
    test.addEventListener("click", () => busy(test, async () => {
      if (!same(draft.byedpi, saved.byedpi)) throw new Error("сначала сохраните настройки ByeDPI");
      const answer = await api("POST", "byedpi-test", {});
      results.replaceChildren(...answer.results.map((r) => h("div", { class: "row small" },
        h("span", { class: `chip dot ${r.ok ? "ok" : "bad"}` }, r.ok ? "открывается" : "не открывается"),
        h("span", { class: "mono" }, r.url),
        h("span", { class: "muted" }, r.ms ? `${r.ms} мс` : "", r.code && r.code !== "000" ? ` · код ${r.code}` : ""))));
    }));

    return h("div", { class: "card" },
      h("div", { class: "card-head" },
        h("div", {}, h("h2", {}, "ByeDPI"),
          h("div", { class: "card-sub" }, "Обход замедления без VPN: сайты из группы «ByeDPI» открываются напрямую, "
            + "а пакеты нарезаются так, чтобы фильтр провайдера их не узнал.")),
        toggle("Включён", draft.byedpi.enabled, (on) => { draft.byedpi.enabled = on; changed(); })),
      h("div", { class: "grid grid-2", style: "margin-top:14px" },
        field("Стратегия", preset, "Если YouTube не грузится — попробуйте другую."),
        field("Параметры ciadpi", args)),
      h("div", { class: "row", style: "margin-top:12px" }, test),
      results);
  }

  function refreshCard() {
    return h("div", { class: "card" },
      h("h2", {}, "Подписки и списки"),
      h("div", { class: "card-sub" }, "Подписки обновляются по расписанию, списки сайтов — раз в сутки."),
      h("div", { class: "grid grid-3", style: "margin-top:14px" },
        field("Обновлять подписки, часов", input(String(draft.refresh_hours), (v) => {
          draft.refresh_hours = Number(v) || 0;
          changed();
        }, { type: "number", min: "1", max: "168", inputmode: "numeric" }), "От 1 до 168.")));
  }

  function paint() {
    body.replaceChildren(h("div", { class: "stack" }, dhcpCard(), dnsCard(), byedpiCard(), refreshCard()));
    changed();
  }

  Promise.all([api("GET", "settings"), api("GET", "status").catch(() => null)])
    .then(([settings, currentStatus]) => {
      status = currentStatus;
      saved = { network: settings.network, byedpi: settings.byedpi, refresh_hours: settings.refresh_hours };
      draft = clone(saved);
      paint();
    })
    .catch((error) => body.replaceChildren(h("div", { class: "notice bad" }, error.message)));
  return () => bar.el.remove();
}
