// Общие помощники панели: элементы, запросы к API, уведомления, форматирование.

const PROPS = new Set(["value", "checked", "disabled", "selected", "indeterminate"]);

/** Создаёт элемент. Текст всегда вставляется как текст (защита от чужих данных из подписок). */
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "svg") el.innerHTML = value; // только константы из icons.js
    else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2).toLowerCase(), value);
    else if (PROPS.has(key)) el[key] = value;
    else el.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : String(child));
  }
  return el;
}

/** Запрос к API шлюза. Путь относительный — так панель работает через Ingress Home Assistant. */
export async function api(method, path, body) {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(`api/${path}`, options);
  } catch {
    throw new Error("нет связи с дополнением");
  }
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error(`сервер ответил ${response.status}`);
  }
  if (!response.ok || data.ok === false) throw new Error(data.error || `ошибка ${response.status}`);
  return data;
}

const TOAST_MS = 4200;

export function toast(message, kind = "ok") {
  const box = document.getElementById("toasts");
  const item = h("div", { class: `toast ${kind === "error" ? "error" : ""}` }, message);
  box.append(item);
  setTimeout(() => {
    item.classList.add("leaving");
    item.addEventListener("animationend", () => item.remove(), { once: true });
  }, kind === "error" ? TOAST_MS * 1.6 : TOAST_MS);
}

/** Выполняет действие с блокировкой кнопки и показом ошибки. Возвращает результат или undefined. */
export async function busy(button, action, success) {
  const content = [...button.childNodes];
  button.disabled = true;
  button.replaceChildren(h("span", { class: "spinner", "aria-hidden": "true" }), button.textContent.trim());
  try {
    const result = await action();
    if (success) toast(typeof success === "function" ? success(result) : success);
    return result;
  } catch (error) {
    toast(error.message, "error");
    return undefined;
  } finally {
    button.disabled = false;
    button.replaceChildren(...content);
  }
}

/** Сегментный переключатель. options: [{value, label, tone, hint}]. */
export function segmented(options, value, onChange, extraClass = "") {
  const root = h("div", { class: `seg ${extraClass}`, role: "radiogroup" });
  const paint = (current) => {
    for (const button of root.children) button.setAttribute("aria-checked", String(button.dataset.value === current));
  };
  for (const option of options) {
    root.append(h("button", {
      type: "button", role: "radio", "data-value": option.value, "data-tone": option.tone || "",
      title: option.hint || null,
      onclick: () => { paint(option.value); onChange(option.value); },
    }, option.label));
  }
  paint(value);
  return root;
}

export function toggle(label, checked, onChange) {
  const input = h("input", { type: "checkbox", role: "switch", checked, onchange: () => onChange(input.checked) });
  return h("label", { class: "switch" }, input, h("span", {}, label));
}

export function field(label, control, hint) {
  return h("label", { class: "field" }, h("span", {}, label), control, hint ? h("small", {}, hint) : null);
}

/** Плашка «Есть изменения» внизу экрана. */
export function saveBar(onSave, onReset) {
  const save = h("button", { class: "btn btn-primary btn-sm", type: "button" }, "Сохранить и применить");
  const bar = h("div", { class: "savebar", role: "region", "aria-label": "Несохранённые изменения" },
    h("span", { class: "small" }, "Есть несохранённые изменения"),
    h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: onReset }, "Отменить"),
    save);
  save.addEventListener("click", () => busy(save, onSave));
  return { el: bar, show: (visible) => bar.classList.toggle("show", visible) };
}

export function pageHead(title, description, ...actions) {
  return h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, title), description ? h("p", {}, description) : null),
    actions.length ? h("div", { class: "row" }, ...actions) : null);
}

export const clone = (value) => JSON.parse(JSON.stringify(value));
export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export function formatBytes(bytes) {
  if (bytes === null || bytes === undefined) return "—";
  const units = ["Б", "КБ", "МБ", "ГБ", "ТБ"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit += 1; }
  return `${value.toFixed(value < 10 && unit ? 1 : 0)} ${units[unit]}`;
}

export const formatSpeed = (bytesPerSecond) => `${formatBytes(Math.max(0, bytesPerSecond))}/с`;

export function formatAgo(timestamp) {
  if (!timestamp) return "никогда";
  const seconds = Math.max(0, Date.now() / 1000 - timestamp);
  if (seconds < 60) return "только что";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} мин назад`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} ч назад`;
  return `${Math.floor(seconds / 86400)} дн назад`;
}

export function formatDate(timestamp) {
  return new Date(timestamp * 1000).toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" });
}

export const ROUTES = {
  proxy: { label: "VPN", long: "Через VPN", tone: "proxy" },
  warp: { label: "WARP", long: "Через WARP", tone: "warp" },
  zapret: { label: "zapret", long: "Через zapret", tone: "zapret" },
  byedpi: { label: "ByeDPI", long: "Через ByeDPI", tone: "byedpi" },
  direct: { label: "Напрямую", long: "Напрямую", tone: "direct" },
  block: { label: "Блок", long: "Заблокировано", tone: "block" },
};

export function routeChip(route) {
  const info = ROUTES[route] || { long: route, tone: "" };
  return h("span", { class: `chip dot tone-${info.tone}` }, info.long);
}
