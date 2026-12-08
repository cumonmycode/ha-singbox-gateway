// Сеть: DHCP, DNS, резерв на случай отказа VPN и обновление подписок. ByeDPI — на вкладке «Обход».
import { api, clone, field, h, pageHead, same, saveBar, toast, toggle } from "../lib.js";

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
  let versions = {}; // отпечатки разделов: сервер отклонит сохранение поверх чужих правок
  const body = h("div", {});
  const bar = saveBar(save, () => { draft = clone(saved); paint(); });
  root.append(pageHead("Сеть", "Как устройства подключаются к шлюзу и какие DNS он использует."), body);
  document.body.append(bar.el);

  const changed = () => bar.show(!same(draft, saved));

  async function save() {
    ({ versions } = await api("PUT", "settings", { ...draft, versions }));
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
      h("strong", {}, "Перед включением "), "выключите DHCP-сервер в настройках роутера (обычно раздел LAN или DHCP), "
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

  function fallbackCard() {
    return h("div", { class: "card" },
      h("div", { class: "card-head" },
        h("div", {}, h("h2", {}, "Если VPN не отвечает"),
          h("div", { class: "card-sub" }, "Шлюз проверяет серверы каждые полминуты. Если VPN молчит дольше минуты, "
            + "сайты из VPN-списков временно идут напрямую — интернет не пропадает, просто без обхода. "
            + "Как только VPN снова ответит, всё вернётся само. Выключите, если трафик не должен уходить мимо VPN.")),
        toggle("Пускать напрямую", draft.vpn_fallback, (on) => { draft.vpn_fallback = on; changed(); })));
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
    body.replaceChildren(h("div", { class: "stack" }, dhcpCard(), dnsCard(), fallbackCard(), refreshCard()));
    changed();
  }

  Promise.all([api("GET", "settings"), api("GET", "status").catch(() => null)])
    .then(([settings, currentStatus]) => {
      status = currentStatus;
      versions = settings.versions;
      saved = { network: settings.network, refresh_hours: settings.refresh_hours,
        vpn_fallback: settings.vpn_fallback !== false };
      draft = clone(saved);
      paint();
    })
    .catch((error) => body.replaceChildren(h("div", { class: "notice bad" }, error.message)));
  return () => bar.el.remove();
}
