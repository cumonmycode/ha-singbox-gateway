// Обход блокировок: zapret с профилями по сайтам, подбор стратегии, Cloudflare WARP, ByeDPI.
import { api, busy, clone, field, h, pageHead, same, saveBar, segmented, toast, toggle } from "../lib.js";
import { ICONS } from "../icons.js";

const SEARCH_POLL_MS = 1500;
const MAX_PROFILES = 16;
const BYEDPI_PRESETS = [
  { label: "Стандарт (рекомендуется)", args: "--disorder 1 --split 3+s --tlsrec 1+s --auto=torst --timeout 3" },
  { label: "Перестановка пакетов", args: "--disorder 1 --auto=torst --tlsrec 1+s" },
  { label: "Фейковый пакет", args: "--fake -1 --ttl 8 --auto=torst --tlsrec 3+s" },
  { label: "Срочные данные (OOB)", args: "--oob 1 --split 1+s --auto=torst" },
];
const VERDICTS = {
  ok: ["ok", "открывается и без обхода"],
  dpi: ["warn", "мешает DPI — zapret может помочь"],
  ip: ["bad", "заблокирован по IP — поможет только VPN или WARP"],
  dns: ["bad", "адрес не находится (DNS)"],
};

function textInput(value, onInput, attrs = {}) {
  const el = h(attrs.rows ? "textarea" : "input", { class: "input", spellcheck: "false", ...attrs });
  el.value = value ?? "";
  el.addEventListener("input", () => onInput(el.value));
  return el;
}

function iconButton(icon, label, onClick, extra = "") {
  const button = h("button", { class: `btn ${extra}`, type: "button", svg: ICONS[icon] });
  button.append(label);
  button.addEventListener("click", () => onClick(button));
  return button;
}

export function render(root) {
  let saved = null;
  let draft = null;
  let defaults = { tls: "", quic: "" };
  let zapretRunning = false;
  let zapretVersion = null; // отпечатки разделов: сервер отклонит сохранение поверх чужих правок
  let settingsVersions = {};
  let warpInfo = null;
  let search = { running: false };
  let pollTimer = null;
  let searchDomains = "";
  let thorough = false;

  const body = h("div", {});
  const searchBox = h("div", {});
  const warpBox = h("div", {});
  const bar = saveBar(save, () => { draft = clone(saved); paint(); });
  root.append(pageHead("Обход блокировок",
    "Как открыть сайты без своего VPN-сервера: zapret, Cloudflare WARP и ByeDPI. "
    + "Какие сайты каким способом идут — на вкладке «Маршрутизация»."), body);
  document.body.append(bar.el);

  const changed = () => bar.show(!same(draft, saved));

  async function save() {
    if (!same(draft.zapret, saved.zapret)) {
      const answer = await api("PUT", "zapret", { ...draft.zapret, version: zapretVersion });
      zapretRunning = answer.running;
      zapretVersion = answer.version;
    }
    if (!same(draft.byedpi, saved.byedpi)) {
      ({ versions: settingsVersions } = await api("PUT", "settings", { byedpi: draft.byedpi, versions: settingsVersions }));
    }
    saved = clone(draft);
    paint();
    toast("Настройки обхода применены");
  }

  // --- zapret ------------------------------------------------------------------------------
  function strategyField(label, key, target, hint) {
    return field(label, textInput(target[key], (v) => { target[key] = v.trim(); changed(); },
      { class: "input mono", rows: "2" }), hint);
  }

  function profileCard(profile, index) {
    const remove = h("button", { class: "btn btn-ghost btn-sm btn-danger", type: "button", svg: ICONS.trash,
      title: "Удалить профиль", "aria-label": "Удалить профиль",
      onclick: () => { draft.zapret.profiles.splice(index, 1); paint(); } });
    return h("div", { class: "profile" },
      h("div", { class: "profile-head" },
        textInput(profile.name, (v) => { profile.name = v; changed(); }, { "aria-label": "Название профиля" }),
        remove),
      h("div", { class: "grid grid-2", style: "margin-top:10px" },
        field("Сайты", textInput(profile.domains, (v) => { profile.domains = v; changed(); },
          { class: "input mono", rows: "3", placeholder: "discord.com\ndiscord.gg" }), "С поддоменами, по одному в строке."),
        h("div", { class: "stack" },
          strategyField("Стратегия TLS (TCP 443)", "tls", profile),
          strategyField("Стратегия QUIC (UDP 443)", "quic", profile, "Пусто — для этих сайтов QUIC не трогается."))));
  }

  function zapretCard() {
    const z = draft.zapret;
    const state = !saved.zapret.enabled ? h("span", { class: "chip" }, "Выключен")
      : zapretRunning ? h("span", { class: "chip dot ok" }, "Работает") : h("span", { class: "chip dot warn" }, "Не запущен");
    const reset = iconButton("refresh", "Стратегии по умолчанию", () => {
      z.tls = defaults.tls;
      z.quic = defaults.quic;
      paint();
    }, "btn-ghost btn-sm");
    const add = iconButton("plus", "Профиль для сайтов", () => {
      z.profiles.push({ name: `Профиль ${z.profiles.length + 1}`, domains: "", tls: z.tls, quic: "" });
      paint();
    }, "btn-sm");
    add.disabled = z.profiles.length >= MAX_PROFILES;
    return h("div", { class: "card" },
      h("div", { class: "card-head" },
        h("div", {}, h("h2", {}, "zapret2 ", state),
          h("div", { class: "card-sub" }, "Сайты из группы «zapret» идут напрямую, а nfqws2 подмешивает поддельные "
            + "и нарезанные пакеты, чтобы фильтр провайдера не узнал адрес сайта. Сайты, заблокированные по IP, так не открыть.")),
        toggle("Включён", z.enabled, (on) => { z.enabled = on; changed(); })),
      h("div", { class: "grid grid-2", style: "margin-top:14px" },
        strategyField("Общая стратегия TLS", "tls", z, "Для всех сайтов группы, кроме профилей ниже."),
        strategyField("Общая стратегия QUIC", "quic", z, "Пусто — QUIC без изменений.")),
      h("div", { class: "row", style: "margin-top:10px" }, reset, h("span", { class: "spacer" }), add),
      z.profiles.length ? h("div", { style: "margin-top:12px" },
        h("div", { class: "small muted", style: "margin-bottom:8px" },
          "Профили проверяются сверху вниз: первый, где есть сайт, задаёт его стратегию."),
        z.profiles.map(profileCard)) : null);
  }

  // --- подбор --------------------------------------------------------------------------------
  function applyResult(result, asProfile) {
    if (asProfile) {
      if (draft.zapret.profiles.length >= MAX_PROFILES) { toast("профилей не больше 16", "error"); return; }
      draft.zapret.profiles.push({ name: result.name, domains: result.sites.join("\n"), tls: result.strategy, quic: "" });
    } else {
      draft.zapret.tls = result.strategy;
    }
    draft.zapret.enabled = true;
    paint();
    toast("Стратегия подставлена — нажмите «Сохранить и применить»");
  }

  function searchResults() {
    const total = (search.domains || []).filter((d) => (search.baseline || {})[d] === "dpi").length;
    return (search.results || []).map((result) => h("div", { class: "result" },
      h("div", {}, h("strong", {}, result.name), " ",
        h("span", { class: `chip ${result.passed === total ? "ok" : "warn"}` }, `${result.passed}/${total} сайтов`), " ",
        h("span", { class: "small muted" }, `${result.ms} мс · ${result.sites.join(", ")}`)),
      h("div", { class: "row" },
        h("button", { class: "btn btn-sm", type: "button", onclick: () => applyResult(result, false) }, "В общую"),
        h("button", { class: "btn btn-sm", type: "button", onclick: () => applyResult(result, true) }, "В профиль")),
      h("code", {}, result.strategy)));
  }

  function searchSummary() {
    const text = (value) => h("div", { class: "small muted", style: "margin-top:8px" }, value);
    if (search.running) return text(`Проверяется: ${search.current || "…"} · ${search.done || 0} из ${search.total}`);
    if (!search.finished_at) return "";
    if (search.error) return text(`Подбор прерван: ${search.error}`);
    if ((search.results || []).length) return text(`Готово, рабочих стратегий: ${search.results.length}.`);
    if (Object.values(search.baseline || {}).includes("dpi")) {
      return text("Ни одна стратегия не помогла. Для этих сайтов используйте VPN или WARP.");
    }
    return "";
  }

  function paintSearch() {
    const baseline = Object.entries(search.baseline || {}).map(([domain, verdict]) => {
      const [tone, label] = VERDICTS[verdict] || ["", verdict];
      return h("div", { class: "row small" }, h("span", { class: "mono" }, domain), h("span", { class: `chip dot ${tone}` }, label));
    });
    const percent = search.total ? Math.round((100 * (search.done || 0)) / search.total) : 0;
    searchBox.replaceChildren(
      baseline.length ? h("div", { class: "stack", style: "margin-top:12px" }, baseline) : "",
      search.running ? h("div", { class: "progress" }, h("i", { style: `width:${percent}%` })) : "",
      searchSummary(),
      (search.results || []).length ? h("div", { style: "margin-top:12px" }, searchResults()) : "");
  }

  async function pollSearch() {
    try {
      search = await api("GET", "zapret/search");
    } catch (error) {
      toast(error.message, "error");
      stopPolling();
      return;
    }
    paintSearch();
    if (!search.running) {
      stopPolling();
      paintSearchButtons();
    }
  }

  function startPolling() {
    stopPolling();
    pollTimer = setInterval(() => { if (!document.hidden) pollSearch(); }, SEARCH_POLL_MS);
  }

  function stopPolling() {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = null;
  }

  const searchButtons = h("div", { class: "row", style: "margin-top:12px" });

  function paintSearchButtons() {
    const start = iconButton("play", "Подобрать", (button) => busy(button, async () => {
      search = await api("POST", "zapret/search", { domains: searchDomains, thorough });
      paintSearch();
      paintSearchButtons();
      startPolling();
    }), "btn-primary");
    const stop = iconButton("pause", "Остановить", (button) => busy(button, async () => {
      search = await api("POST", "zapret/search/stop", {});
      paintSearch();
    }));
    searchButtons.replaceChildren(search.running ? stop : start,
      segmented([
        { value: "quick", label: "Быстро", hint: "До трёх стратегий, которые открывают все сайты" },
        { value: "all", label: "Все варианты", hint: "Проверить все стратегии (10–25 минут)" },
      ], thorough ? "all" : "quick", (value) => { thorough = value === "all"; }));
  }

  function searchCard() {
    const domains = textInput(searchDomains, (v) => { searchDomains = v; },
      { class: "input mono", rows: "3", placeholder: "discord.com\ni.ytimg.com" });
    paintSearchButtons();
    paintSearch();
    return h("div", { class: "card" },
      h("h2", {}, "Подбор стратегии"),
      h("div", { class: "card-sub" }, "Шлюз пробует десятки стратегий nfqws2 на указанных сайтах — в стороне от "
        + "рабочего трафика, ничего не отключая. Если провайдер поменял фильтр, просто запустите подбор снова."),
      h("div", { style: "margin-top:12px" }, field("Сайты для проверки, до пяти", domains,
        "Берите адреса, которые не открываются напрямую: для YouTube — i.ytimg.com и адрес видеосервера.")),
      searchButtons, searchBox);
  }

  // --- WARP ------------------------------------------------------------------------------------
  async function setWarp(changes) {
    try {
      warpInfo = await api("PUT", "warp", changes);
    } catch (error) {
      toast(error.message, "error");
    }
    paintWarp();
  }

  function warpSwitches(w) {
    const test = iconButton("play", "Проверить", (button) => busy(button, async () => {
      const answer = await api("POST", "warp/test", {});
      if (!answer.delay) throw new Error("WARP не отвечает — попробуйте маскировку или другой адрес сервера");
      return answer.delay;
    }, (delay) => `WARP отвечает за ${delay} мс`), "btn-sm");
    test.disabled = !w.enabled;
    return h("div", { class: "row", style: "margin-top:12px;gap:22px" },
      toggle("Включён", w.enabled, (on) => setWarp({ enabled: on })),
      toggle("Маскировать от DPI", w.mask, (on) => setWarp({ mask: on })),
      test);
  }

  function paintWarp() {
    const w = warpInfo;
    const register = iconButton("bolt", w.configured ? "Зарегистрировать заново" : "Получить WARP бесплатно",
      (button) => busy(button, async () => {
        warpInfo = await api("POST", "warp/register", {});
        paintWarp();
      }, "WARP подключён"), w.configured ? "btn-sm" : "btn-primary");
    const conf = h("textarea", { class: "input mono", rows: "8", spellcheck: "false",
      placeholder: "[Interface]\nPrivateKey = …\nAddress = 172.16.0.2/32\n\n[Peer]\nPublicKey = …\nEndpoint = engage.cloudflareclient.com:2408" });
    const importButton = iconButton("plus", "Подключить конфиг", (button) => busy(button, async () => {
      warpInfo = await api("POST", "warp/import", { text: conf.value });
      paintWarp();
    }, "Конфиг WireGuard подключён"), "btn-sm");
    warpBox.replaceChildren(
      h("div", { class: "card-head" },
        h("div", {}, h("h2", {}, "Cloudflare WARP ",
          w.configured ? h("span", { class: `chip dot ${w.enabled ? "ok" : ""}` }, w.enabled ? "Включён" : "Выключен") : ""),
        h("div", { class: "card-sub" }, "Бесплатный WireGuard от Cloudflare: сайты из группы «WARP» получают зарубежный "
          + "адрес без своего VPN-сервера. Маскировка прячет рукопожатие WireGuard от фильтра (нужен включённый zapret)."))),
      w.configured ? h("div", { class: "small muted", style: "margin-top:10px" },
        `Сервер ${w.endpoint} · адрес ${w.address_v4}${w.account_id ? " · устройство WARP" : " · свой конфиг"}`) : "",
      w.configured ? warpSwitches(w) : "",
      h("div", { class: "row", style: "margin-top:12px" }, register),
      h("details", { style: "margin-top:12px" },
        h("summary", { class: "small", style: "cursor:pointer" }, "Свой конфиг WireGuard (wgcf, WARP+ или свой сервер)"),
        h("div", { class: "stack", style: "margin-top:10px" }, conf, h("div", { class: "row" }, importButton))));
  }

  function warpCard() {
    paintWarp();
    return h("div", { class: "card" }, warpBox);
  }

  // --- ByeDPI ------------------------------------------------------------------------------------
  function byedpiCard() {
    const preset = h("select", { class: "input", "aria-label": "Готовая стратегия" },
      BYEDPI_PRESETS.map((p) => h("option", { value: p.args }, p.label)), h("option", { value: "" }, "Своя"));
    const paintPreset = () => {
      preset.value = BYEDPI_PRESETS.some((p) => p.args === draft.byedpi.args) ? draft.byedpi.args : "";
    };
    const args = textInput(draft.byedpi.args, (v) => { draft.byedpi.args = v.trim(); changed(); paintPreset(); },
      { class: "input mono" });
    preset.addEventListener("change", () => {
      if (!preset.value) return;
      draft.byedpi.args = preset.value;
      args.value = preset.value;
      changed();
    });
    paintPreset();
    const results = h("div", { class: "stack", style: "margin-top:12px" });
    const test = iconButton("play", "Проверить YouTube", (button) => busy(button, async () => {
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
          h("div", { class: "card-sub" }, "Второй способ обхода DPI: локальный SOCKS-прокси, который нарезает "
            + "соединения сайтов из группы «ByeDPI». Пригодится, если zapret не справляется.")),
        toggle("Включён", draft.byedpi.enabled, (on) => { draft.byedpi.enabled = on; changed(); })),
      h("div", { class: "grid grid-2", style: "margin-top:14px" },
        field("Стратегия", preset, "Если сайт не грузится — попробуйте другую."),
        field("Параметры ciadpi", args)),
      h("div", { class: "row", style: "margin-top:12px" }, test),
      results);
  }

  function paint() {
    body.replaceChildren(h("div", { class: "stack" }, zapretCard(), searchCard(), warpCard(), byedpiCard()));
    changed();
  }

  Promise.all([api("GET", "zapret"), api("GET", "settings"), api("GET", "warp"), api("GET", "zapret/search")])
    .then(([zapret, settings, warp, searchStatus]) => {
      defaults = zapret.defaults;
      zapretRunning = zapret.running;
      zapretVersion = zapret.version;
      settingsVersions = settings.versions;
      warpInfo = warp;
      search = searchStatus;
      searchDomains = (search.domains || []).join("\n");
      thorough = Boolean(search.thorough);
      saved = {
        zapret: { enabled: zapret.enabled, tls: zapret.tls, quic: zapret.quic, profiles: zapret.profiles },
        byedpi: settings.byedpi,
      };
      draft = clone(saved);
      paint();
      if (search.running) startPolling();
    })
    .catch((error) => body.replaceChildren(h("div", { class: "notice bad" }, error.message)));
  return () => { stopPolling(); bar.el.remove(); };
}
