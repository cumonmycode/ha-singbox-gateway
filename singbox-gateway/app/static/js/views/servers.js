// Серверы: подписки, свои ссылки, выбор сервера и проверка задержки.
import { api, busy, field, formatAgo, formatBytes, formatDate, h, pageHead, toast } from "../lib.js";
import { ICONS } from "../icons.js";

const DELAY_GOOD_MS = 300;
const DELAY_MID_MS = 800;
const CONFIRM_MS = 3000;

function iconButton(icon, label, extra = "", onclick = null) {
  const button = h("button", { class: `btn btn-sm ${extra}`, type: "button", svg: ICONS[icon], onclick });
  button.append(label);
  return button;
}

function delayBadge(delay, tested) {
  if (delay === null || delay === undefined) {
    return h("span", { class: `delay ${tested ? "dead" : ""}` }, tested ? "нет ответа" : "—");
  }
  let tone = "slow";
  if (delay < DELAY_GOOD_MS) tone = "good";
  else if (delay < DELAY_MID_MS) tone = "mid";
  return h("span", { class: `delay ${tone}` }, `${delay} мс`);
}

function usage(info) {
  if (!info) return null;
  const used = (info.upload || 0) + (info.download || 0);
  const parts = [info.total ? `${formatBytes(used)} из ${formatBytes(info.total)}` : `использовано ${formatBytes(used)}`];
  if (info.expire) {
    const days = Math.ceil((info.expire - Date.now() / 1000) / 86400);
    parts.push(days > 0 ? `до ${formatDate(info.expire)} (${days} дн)` : "срок истёк");
  }
  const meter = info.total
    ? h("div", { class: "meter", title: "Использовано трафика" },
      h("i", { style: `width:${Math.min(100, (used / info.total) * 100).toFixed(1)}%` }))
    : null;
  return { parts, meter };
}

/** Кнопка, которая просит подтвердить вторым нажатием (без системных диалогов). */
function confirmButton(label, confirmLabel, action) {
  const button = iconButton("trash", label, "btn-ghost btn-danger");
  let armed = false;
  button.addEventListener("click", () => {
    if (!armed) {
      armed = true;
      button.lastChild.textContent = confirmLabel;
      setTimeout(() => { armed = false; button.lastChild.textContent = label; }, CONFIRM_MS);
      return;
    }
    busy(button, action);
  });
  return button;
}

export function render(root) {
  let view = null;
  let tested = false;

  const pingButton = iconButton("bolt", "Проверить пинг");
  const addButton = iconButton("plus", "Добавить подписку", "btn-primary");
  const body = h("div", {});
  const manualCard = buildManualCard();
  const addCard = buildAddCard();
  root.append(
    pageHead("Серверы", "Подписки и отдельные ссылки. Выберите сервер вручную или оставьте автовыбор самого быстрого.",
      pingButton, addButton),
    addCard.el, manualCard.el, body);

  addButton.addEventListener("click", () => addCard.open());
  pingButton.addEventListener("click", () => busy(pingButton, async () => {
    const { delays } = await api("POST", "delays", {});
    tested = true;
    for (const group of view.groups) for (const server of group.servers) server.delay = delays[server.tag] ?? null;
    paint();
  }));

  function buildAddCard() {
    const name = h("input", { class: "input", placeholder: "Например, «Основной VPN»", maxlength: "64" });
    const url = h("input", { class: "input mono", placeholder: "https://…", inputmode: "url", autocomplete: "off" });
    const save = h("button", { class: "btn btn-primary", type: "submit" }, "Добавить");
    const el = h("form", { class: "card hidden", style: "margin-bottom:14px" },
      h("h2", {}, "Новая подписка"),
      h("div", { class: "card-sub" }, "Ссылку даёт ваш VPN-сервис. Подходят списки ссылок, base64 и конфиги sing-box."),
      h("div", { class: "grid grid-2", style: "margin-top:14px" },
        field("Название", name, "Можно не заполнять — возьмём из подписки"),
        field("Ссылка на подписку", url)),
      h("div", { class: "row", style: "margin-top:14px" }, save,
        h("button", { class: "btn btn-ghost", type: "button", onclick: () => el.classList.add("hidden") }, "Отмена"),
        h("span", { class: "spacer" }),
        h("button", { class: "btn btn-ghost", type: "button",
          onclick: () => { el.classList.add("hidden"); manualCard.open(); } }, "У меня отдельные ссылки vless://, hy2://…")));
    el.addEventListener("submit", (event) => {
      event.preventDefault();
      if (!url.value.trim()) { url.focus(); return; }
      busy(save, async () => {
        view = await api("POST", "subscriptions", { name: name.value, url: url.value });
        name.value = "";
        url.value = "";
        el.classList.add("hidden");
        paint();
      }, "Подписка добавлена");
    });
    return { el, open: () => { el.classList.remove("hidden"); url.focus(); } };
  }

  function buildManualCard() {
    const text = h("textarea", { class: "input", rows: "7", spellcheck: "false",
      placeholder: "vless://…#Нидерланды\nhysteria2://…#Финляндия\nПо одной ссылке в строке. Имя сервера — после #." });
    const save = h("button", { class: "btn btn-primary", type: "button" }, "Сохранить");
    const el = h("div", { class: "card hidden", style: "margin-bottom:14px" },
      h("h2", {}, "Мои серверы"),
      h("div", { class: "card-sub" }, "Поддерживаются vless (Reality, TLS), vmess, trojan, shadowsocks и hysteria2."),
      h("div", { style: "margin-top:12px" }, text),
      h("div", { class: "row", style: "margin-top:12px" }, save,
        h("button", { class: "btn btn-ghost", type: "button", onclick: () => el.classList.add("hidden") }, "Закрыть")));
    save.addEventListener("click", () => busy(save, async () => {
      const result = await api("PUT", "manual", { text: text.value });
      view = await api("GET", "servers");
      el.classList.add("hidden");
      paint();
      if (result.errors && result.errors.length) toast(`Часть строк пропущена: ${result.errors.length}`, "error");
      else toast("Серверы сохранены");
    }));
    return {
      el,
      open: () => {
        const manual = view && view.groups.find((g) => g.kind === "manual");
        text.value = manual ? manual.links || "" : "";
        el.classList.remove("hidden");
        text.focus();
      },
    };
  }

  async function select(tag) {
    try {
      view = await api("POST", "select", { tag });
      paint();
      toast(tag === "auto" ? "Включён автовыбор сервера" : `Выбран сервер «${tag}»`);
    } catch (error) {
      toast(error.message, "error");
      paint();
    }
  }

  function serverRow(tag, title, subtitle, side) {
    const checked = view.selected === tag;
    const input = h("input", { type: "radio", name: "server", value: tag, checked, "aria-label": title });
    input.addEventListener("change", () => select(tag));
    return h("label", { class: `server ${checked ? "selected" : ""}` },
      input,
      h("div", { style: "min-width:0" }, h("div", { class: "server-name" }, title), h("div", { class: "server-host" }, subtitle)),
      h("div", { class: "server-side" }, side));
  }

  function autoCard() {
    const total = view.groups.reduce((sum, g) => sum + g.servers.length, 0);
    const now = view.auto_now ? `сейчас: ${view.auto_now}` : "проверяет серверы раз в 5 минут";
    return h("div", { class: "card" },
      h("div", { class: "server-list", style: "margin-top:0" },
        serverRow("auto", "Авто — самый быстрый", `${now} · из ${total} серверов`,
          view.selected === "auto" ? h("span", { class: "now-tag" }, "включён") : null)));
  }

  function groupActions(group) {
    const actions = [];
    if (group.kind === "url") {
      const refresh = iconButton("refresh", "Обновить", "btn-ghost");
      refresh.addEventListener("click", () => busy(refresh, async () => {
        view = await api("POST", `subscriptions/${encodeURIComponent(group.id)}/refresh`, {});
        paint();
      }, "Подписка обновлена"));
      actions.push(refresh);
    } else {
      actions.push(iconButton("edit", "Изменить", "btn-ghost", () => manualCard.open()));
    }
    actions.push(confirmButton("Удалить", "Точно удалить?", async () => {
      if (group.kind === "manual") await api("PUT", "manual", { text: "" });
      else await api("DELETE", `subscriptions/${encodeURIComponent(group.id)}`);
      view = await api("GET", "servers");
      paint();
      toast("Удалено");
    }));
    return actions;
  }

  function groupCard(group) {
    const info = usage(group.userinfo);
    const meta = [`${group.servers.length} серверов`, `обновлено ${formatAgo(group.updated_at)}`, ...(info ? info.parts : [])];
    const isNow = (tag) => view.active === tag || (view.active === "auto" && view.auto_now === tag);
    return h("div", { class: "card" },
      h("div", { class: "card-head" },
        h("div", { style: "min-width:0" },
          h("div", { class: "row" }, h("h2", {}, group.name),
            h("span", { class: "badge" }, group.kind === "url" ? "подписка" : "ссылки")),
          h("div", { class: "sub-meta" }, meta.map((m) => h("span", {}, m)))),
        h("div", { class: "row" }, groupActions(group))),
      info ? info.meter : null,
      group.error ? h("div", { class: "notice bad", style: "margin-top:12px" }, `Не удалось обновить: ${group.error}`) : null,
      group.errors && group.errors.length
        ? h("details", { class: "errors" }, h("summary", {}, `Пропущено строк: ${group.errors.length}`),
          h("ul", {}, group.errors.map((e) => h("li", {}, e))))
        : null,
      group.servers.length
        ? h("div", { class: "server-list" }, group.servers.map((s) =>
          serverRow(s.tag, s.tag, `${s.type} · ${s.server}:${s.port}`,
            [isNow(s.tag) ? h("span", { class: "now-tag" }, "сейчас") : null, delayBadge(s.delay, tested)])))
        : h("div", { class: "empty" }, "В подписке нет поддерживаемых серверов"));
  }

  function paint() {
    if (!view.groups.length) {
      pingButton.disabled = true;
      body.replaceChildren(h("div", { class: "card empty" },
        h("strong", {}, "Серверов пока нет"),
        "Добавьте ссылку на подписку от VPN-сервиса или вставьте отдельные ссылки.",
        h("div", { class: "row", style: "justify-content:center;margin-top:16px" },
          h("button", { class: "btn btn-primary", type: "button", onclick: () => addCard.open() }, "Добавить подписку"),
          h("button", { class: "btn", type: "button", onclick: () => manualCard.open() }, "Вставить ссылки"))));
      return;
    }
    pingButton.disabled = false;
    const hasManual = view.groups.some((g) => g.kind === "manual");
    const extra = hasManual ? [] : [h("div", { style: "margin-top:14px" },
      iconButton("plus", "Добавить отдельные ссылки", "btn-ghost", () => manualCard.open()))];
    body.replaceChildren(autoCard(), ...view.groups.map(groupCard), ...extra);
  }

  api("GET", "servers")
    .then((data) => { view = data; paint(); })
    .catch((error) => body.replaceChildren(h("div", { class: "notice bad" }, error.message)));
  return null;
}
