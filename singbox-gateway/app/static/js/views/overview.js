// Обзор: текущий сервер, скорость, службы, подсказки по подключению.
import { api, busy, formatBytes, formatSpeed, h, pageHead } from "../lib.js";
import { ICONS } from "../icons.js";

const POLL_MS = 2000;
const SERVICE_TITLES = {
  "sing-box": ["sing-box", "VPN-маршрутизация и DNS"],
  byedpi: ["ByeDPI", "Обход замедлений без VPN"],
  zapret: ["zapret", "Обход DPI без VPN"],
  dnsmasq: ["DHCP", "Раздача адресов устройствам"],
};

function serviceRow(name, info) {
  const [title, description] = SERVICE_TITLES[name] || [name, ""];
  let chip;
  if (!info.enabled) chip = h("span", { class: "chip" }, "Выключен");
  else if (info.running) chip = h("span", { class: "chip dot ok" }, "Работает");
  else chip = h("span", { class: "chip dot warn" }, "Запускается");
  return h("div", { class: "service" },
    h("div", {}, h("div", { style: "font-weight:620" }, title), h("div", { class: "small muted" }, description,
      info.restarts ? ` · перезапусков: ${info.restarts}` : "")),
    chip);
}

function connectHelp(status) {
  const ip = status.network.ip;
  return h("div", { class: "card" },
    h("h2", {}, "Как пустить устройство через шлюз"),
    h("p", { class: "card-sub" }, "Шлюз работает рядом с вашим роутером и не мешает остальным устройствам."),
    h("ol", { class: "steps" },
      h("li", {}, "В настройках Wi-Fi устройства выберите ручную настройку IP (или «Статический»)."),
      h("li", {}, "Маршрутизатор (шлюз): ", h("span", { class: "kbd" }, ip), ", DNS: ", h("span", { class: "kbd" }, ip), "."),
      h("li", {}, "Или включите DHCP шлюза на вкладке «Сеть» — тогда все устройства подключатся сами."),
    ));
}

function stat(value, label) {
  return h("div", { class: "stat" }, h("div", { class: "stat-value" }, value), h("div", { class: "stat-label" }, label));
}

export function render(root, ctx) {
  const restart = h("button", { class: "btn", type: "button", svg: ICONS.refresh });
  restart.append("Применить заново");
  const body = h("div", {});
  root.append(pageHead("Обзор", "Состояние шлюза и текущий VPN-сервер.", restart), body);

  let previous = null;

  function paint(status) {
    const traffic = status.traffic || { upload: 0, download: 0, connections: 0 };
    const now = Date.now();
    let down = 0;
    let up = 0;
    if (previous) {
      const seconds = (now - previous.time) / 1000 || 1;
      down = (traffic.download - previous.download) / seconds;
      up = (traffic.upload - previous.upload) / seconds;
    }
    previous = { time: now, download: traffic.download, upload: traffic.upload };

    const auto = status.active === "auto";
    const fallback = status.fallback && status.fallback.active;
    let serverName = "Нет серверов";
    if (status.servers) serverName = auto ? status.auto_now || "подбирается…" : status.active || status.selected;
    if (fallback) serverName = "Напрямую — VPN не отвечает";
    const hero = h("div", { class: "card hero-main" },
      h("div", { class: "hero-label" }, "VPN-трафик идёт через"),
      h("div", { class: "hero-value" }, serverName),
      h("div", { class: "row" },
        h("span", { class: `chip ${fallback ? "warn" : auto ? "tone-proxy" : ""}` },
          fallback ? "Резерв" : status.servers ? (auto ? "Автовыбор самого быстрого" : "Выбран вручную") : "Добавьте подписку"),
        h("button", { class: "btn btn-sm", type: "button", onclick: () => ctx.go("servers") },
          status.servers ? "Сменить сервер" : "Добавить")),
      h("div", { class: "stats" },
        stat(formatSpeed(down), "Загрузка"),
        stat(formatSpeed(up), "Отдача"),
        stat(String(traffic.connections), "Соединений"),
        stat(formatBytes(traffic.download + traffic.upload), "За сеанс")));

    const services = h("div", { class: "card" },
      h("h2", {}, "Службы"),
      h("div", { class: "card-sub" }, `${status.network.iface} · ${status.network.ip} · роутер ${status.network.gateway}`),
      h("div", { class: "services" }, Object.entries(status.services).map(([name, info]) => serviceRow(name, info))));

    const notices = [];
    if (status.last_error) {
      notices.push(h("div", { class: "notice bad" }, h("strong", {}, "Настройки не применились. "), status.last_error));
    }
    if (fallback) {
      const since = new Date(status.fallback.since * 1000).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
      notices.push(h("div", { class: "notice warn" }, h("strong", {}, `VPN не отвечает с ${since}. `),
        "Сайты из VPN-списков пока идут напрямую, без обхода. Шлюз проверяет серверы каждые полминуты "
        + "и вернётся на VPN сам."));
    }
    if (status.warnings && status.warnings.length) {
      notices.push(h("div", { class: "notice warn" }, h("strong", {}, "Обратите внимание"),
        h("ul", {}, status.warnings.map((w) => h("li", {}, w)))));
    }
    if (status.dev) {
      notices.push(h("div", { class: "notice info" },
        "Режим разработки: вместо TUN — прокси на 127.0.0.1:2080, DHCP и ByeDPI не запускаются."));
    }
    body.replaceChildren(h("div", {},
      h("div", { class: "hero" }, hero, services),
      notices.length ? h("div", { class: "stack", style: "margin-top:14px" }, notices) : null,
      h("div", { style: "margin-top:14px" }, connectHelp(status))));
  }

  async function load() {
    try {
      paint(await api("GET", "status"));
    } catch (error) {
      body.replaceChildren(h("div", { class: "notice bad" }, error.message));
    }
  }

  restart.addEventListener("click", () => busy(restart, async () => {
    await api("POST", "apply", {});
    await load();
    ctx.refreshStatus();
  }, "Настройки применены, sing-box перезапущен"));

  load();
  const timer = setInterval(() => { if (!document.hidden) load(); }, POLL_MS);
  return () => clearInterval(timer);
}
