// Маршрутизация: готовые списки, свои списки по группам, основной маршрут, проверка сайта.
import { ROUTES, api, busy, clone, h, pageHead, routeChip, same, saveBar, segmented, toast } from "../lib.js";
import { ICONS } from "../icons.js";

const LIST_OPTIONS = [
  { value: "off", label: "Выкл" },
  { value: "proxy", label: "VPN", tone: "proxy", hint: "Через VPN-сервер" },
  { value: "warp", label: "WARP", tone: "warp", hint: "Через Cloudflare WARP (бесплатный WireGuard)" },
  { value: "zapret", label: "zapret", tone: "zapret", hint: "Напрямую с обходом DPI через zapret2" },
  { value: "byedpi", label: "ByeDPI", tone: "byedpi", hint: "Напрямую с обходом замедления через ByeDPI" },
  { value: "direct", label: "Напрямую", tone: "direct", hint: "Всегда без VPN" },
  { value: "block", label: "Блок", tone: "block", hint: "Не открывать вовсе" },
];
const GROUP_HINTS = {
  proxy: "Сайты, которые всегда открываются через VPN.",
  warp: "Сайты, которые идут через Cloudflare WARP: зарубежный адрес без своего VPN-сервера.",
  zapret: "Сайты, которые открываются напрямую, а zapret обманывает фильтр провайдера.",
  byedpi: "Сайты, которые открываются напрямую, но с обходом замедления через ByeDPI.",
  direct: "Сайты, которые никогда не идут через VPN — банки, Госуслуги, локальные сервисы.",
  block: "Сайты, которые шлюз не откроет — реклама, трекеры.",
};
const SYNTAX_HELP = "По одному в строке: example.com (вместе с поддоменами), full:api.example.com (только этот адрес), "
  + "keyword:google, regexp:^ads\\., IP или подсеть 1.2.3.0/24. Строки с # — комментарии.";

/** Слова через пробел, без знаков: поиск идёт по началу слова. */
const words = (text) => ` ${text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim()} `;

function countLines(text) {
  return text.split("\n").filter((line) => line.trim() && !line.trim().startsWith("#")).length;
}

export function render(root) {
  let saved = null;
  let draft = null;
  let catalog = [];
  let version = null; // отпечаток маршрутизации: сервер отклонит сохранение поверх чужих правок
  let activeGroup = "proxy";
  let listQuery = "";
  let onlyEnabled = false;

  const body = h("div", {});
  const bar = saveBar(save, () => { draft = clone(saved); paint(); });
  root.append(pageHead("Маршрутизация",
    "Решите, что идёт через VPN, WARP, zapret или ByeDPI, а что — напрямую. "
    + "Порядок проверки: блок → напрямую → ByeDPI → zapret → WARP → VPN."),
  body);
  document.body.append(bar.el);

  const changed = () => bar.show(!same(draft, saved));

  async function save() {
    const result = await api("PUT", "routing", { ...draft, version });
    version = result.version;
    saved = clone(draft);
    changed();
    if (result.warnings && result.warnings.length) toast(`Применено с замечаниями: ${result.warnings.join("; ")}`, "error");
    else toast("Маршрутизация применена");
  }

  function finalCard() {
    return h("div", { class: "card route-final" },
      h("div", {},
        h("h2", {}, "Всё остальное"),
        h("div", { class: "card-sub" }, "Куда идут сайты, которые не попали ни в один список ниже.")),
      segmented([
        { value: "direct", label: "Напрямую", tone: "direct" },
        { value: "proxy", label: "Через VPN", tone: "proxy" },
      ], draft.final, (value) => { draft.final = value; changed(); }, "seg-lg"));
  }

  function listCard(item) {
    const group = draft.lists[item.name] || "off";
    const card = h("div", { class: "list-card", "data-group": group, "data-name": item.name,
      "data-text": words(`${item.title} ${item.description} ${item.section} ${item.name.replace(/_/g, " ")}`) },
      h("div", {}, h("div", { class: "list-title" }, item.title), h("div", { class: "list-desc" }, item.description)),
      segmented(LIST_OPTIONS, group, (value) => {
        if (value === "off") delete draft.lists[item.name];
        else draft.lists[item.name] = value;
        card.dataset.group = value;
        changed();
        applyFilter();
      }));
    return card;
  }

  function catalogSections() {
    const sections = [];
    for (const item of catalog) {
      let section = sections.find((s) => s.title === item.section);
      if (!section) { section = { title: item.section, items: [] }; sections.push(section); }
      section.items.push(item);
    }
    return sections.map((section) => h("section", { class: "catalog-section" },
      h("div", { class: "section-title" }, section.title),
      h("div", { class: "list-grid" }, section.items.map(listCard))));
  }

  function filterBar() {
    const search = h("input", { class: "input", type: "search", placeholder: "Найти список: chatgpt, reddit, twitch…",
      "aria-label": "Поиск по спискам", autocomplete: "off", spellcheck: "false", value: listQuery });
    search.addEventListener("input", () => { listQuery = words(search.value).trimEnd(); applyFilter(); });
    return h("div", { class: "conn-toolbar", style: "margin-top:22px" }, search,
      segmented([{ value: "all", label: "Все списки" }, { value: "on", label: "Включённые" }], onlyEnabled ? "on" : "all",
        (value) => { onlyEnabled = value === "on"; applyFilter(); }));
  }

  /** Прячет списки, не подходящие под поиск, и пустые разделы. */
  function applyFilter() {
    for (const section of body.querySelectorAll(".catalog-section")) {
      let visible = 0;
      for (const card of section.querySelectorAll(".list-card")) {
        const show = (!listQuery.trim() || card.dataset.text.includes(listQuery))
          && (!onlyEnabled || card.dataset.group !== "off");
        card.classList.toggle("hidden", !show);
        visible += show ? 1 : 0;
      }
      section.classList.toggle("hidden", visible === 0);
    }
  }

  function customCard() {
    const tabs = h("div", { class: "group-tabs", role: "tablist" });
    const area = h("textarea", { class: "input", rows: "9", spellcheck: "false", "aria-label": "Свой список" });
    const hint = h("div", { class: "small muted", style: "margin-top:6px" });
    const paintTabs = () => {
      tabs.replaceChildren(...Object.entries(ROUTES).map(([group, info]) => h("button", {
        class: "group-tab", type: "button", role: "tab", "data-tone": info.tone,
        "aria-selected": String(group === activeGroup),
        onclick: () => { activeGroup = group; paintTabs(); },
      }, info.long, h("span", { class: "count" }, String(countLines(draft.custom[group] || ""))))));
      area.value = draft.custom[activeGroup] || "";
      area.placeholder = activeGroup === "block" ? "ads.example.com" : "example.com\nfull:api.example.com\n1.2.3.0/24";
      hint.textContent = GROUP_HINTS[activeGroup];
    };
    area.addEventListener("input", () => {
      draft.custom[activeGroup] = area.value;
      const count = tabs.querySelector('[aria-selected="true"] .count');
      if (count) count.textContent = String(countLines(area.value));
      changed();
    });
    paintTabs();
    return h("div", { class: "card" },
      h("h2", {}, "Свои списки"),
      h("div", { class: "card-sub" }, SYNTAX_HELP),
      tabs, area, hint);
  }

  function checkCard() {
    const input = h("input", { class: "input", placeholder: "youtube.com или 1.2.3.4", autocomplete: "off", spellcheck: "false" });
    const button = h("button", { class: "btn", type: "submit", svg: ICONS.search });
    button.append("Проверить");
    const result = h("div", { class: "check-result" });
    const form = h("form", { class: "card" },
      h("h2", {}, "Куда пойдёт сайт?"),
      h("div", { class: "card-sub" }, "Проверка идёт по сохранённым правилам."),
      h("div", { class: "row", style: "margin-top:12px;flex-wrap:nowrap" }, input, button),
      result);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const host = input.value.trim();
      if (!host) { input.focus(); return; }
      busy(button, async () => {
        const answer = await api("GET", `check?host=${encodeURIComponent(host)}`);
        result.replaceChildren(h("span", { class: "mono" }, answer.host), "→", routeChip(answer.route),
          h("span", { class: "muted" }, answer.reason));
      });
    });
    return form;
  }

  function paint() {
    body.replaceChildren(
      finalCard(),
      filterBar(),
      ...catalogSections(),
      h("div", { class: "section-title" }, "Тонкая настройка"),
      h("div", { class: "grid grid-2", style: "align-items:start" }, customCard(), checkCard()));
    applyFilter();
    changed();
  }

  api("GET", "routing")
    .then((data) => {
      catalog = data.catalog;
      version = data.version;
      saved = { final: data.final, lists: data.lists, custom: data.custom };
      draft = clone(saved);
      paint();
    })
    .catch((error) => body.replaceChildren(h("div", { class: "notice bad" }, error.message)));
  return () => bar.el.remove();
}
