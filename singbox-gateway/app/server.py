"""HTTP-сервер для панели в Home Assistant (Ingress): статика и JSON API."""
import json
import mimetypes
import os
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

from . import state as state_mod
from .rulesets import CATALOG
from .service import ApplyError, Gateway
from .subscriptions import SubscriptionError

Json = Dict[str, Any]

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
INGRESS_IPS = ("172.30.32.2",)
MAX_BODY = 1024 * 1024
USER_ERRORS = (ValueError, KeyError, SubscriptionError, ApplyError)


def _catalog() -> list:
    return [{"name": n, "title": t, "description": d, "section": s} for n, (t, d, s) in CATALOG.items()]


SETTINGS_PARTS = ("network", "byedpi", "refresh_hours", "vpn_fallback")
SETTINGS_TITLES = {"network": "Сеть", "byedpi": "ByeDPI", "refresh_hours": "Обновление подписок",
                   "vpn_fallback": "Резерв VPN"}


def _guarded(section: str, expected: Optional[str], title: str, value: Json) -> Callable[[Json], None]:
    """Замена раздела состояния с проверкой версии — под той же блокировкой, что и запись."""
    def mutate(s: Json) -> None:
        state_mod.check_version(s[section], expected, title)
        s[section] = value
    return mutate


def build_routes(gw: Gateway) -> Dict[Tuple[str, str], Callable[..., Any]]:
    """(метод, путь) → обработчик(body, query, arg). arg — часть пути после последнего «/»."""

    def settings_view() -> Json:
        parts = {part: gw.state[part] for part in SETTINGS_PARTS}
        return {**parts, "versions": {part: state_mod.version(value) for part, value in parts.items()}}

    def settings_put(body: Json, *_: Any) -> Json:
        """Сохраняет только переданные части: сеть, ByeDPI, период обновления подписок, резерв VPN."""
        changes: Json = {}
        if "network" in body:
            changes["network"] = state_mod.validate_network(body.get("network") or {})
        if "byedpi" in body:
            changes["byedpi"] = state_mod.validate_byedpi(body.get("byedpi") or {})
        if "refresh_hours" in body:
            hours = int(body.get("refresh_hours") or 12)
            if not 1 <= hours <= 168:
                raise ValueError("обновление подписок: от 1 до 168 часов")
            changes["refresh_hours"] = hours
        if "vpn_fallback" in body:
            changes["vpn_fallback"] = bool(body.get("vpn_fallback"))
        versions = body.get("versions") or {}

        def mutate(s: Json) -> None:
            for part in changes:
                state_mod.check_version(s[part], versions.get(part), SETTINGS_TITLES[part])
            s.update(changes)

        if changes:
            # Резерв VPN действует без перезапуска sing-box: его читает фоновая проверка.
            gw.update(mutate, apply=set(changes) != {"vpn_fallback"})
        return {"saved": True, "versions": settings_view()["versions"]}

    def devices_put(body: Json, *_: Any) -> Json:
        devices = state_mod.validate_devices(body.get("devices") or {})
        gw.update(_guarded("devices", body.get("version"), "Устройства", devices))
        return {"devices": gw.devices_view(), "version": state_mod.version(gw.state["devices"])}

    def routing_put(body: Json, *_: Any) -> Json:
        routing = state_mod.validate_routing(body)
        gw.update(_guarded("routing", body.get("version"), "Маршрутизация", routing))
        return {"warnings": gw.warnings, "version": state_mod.version(gw.state["routing"])}

    return {
        ("GET", "status"): lambda *_: gw.status(),
        ("GET", "servers"): lambda *_: gw.servers_view(),
        ("POST", "subscriptions"): lambda b, *_: (gw.add_subscription(b.get("name", ""), b.get("url", "")),
                                                 gw.servers_view())[1],
        ("POST", "subscriptions/refresh"): lambda b, q, arg: (gw.refresh_subscription(arg), gw.servers_view())[1],
        ("DELETE", "subscriptions"): lambda b, q, arg: (gw.remove_subscription(arg), gw.servers_view())[1],
        ("PUT", "manual"): lambda b, *_: {"errors": gw.set_manual(str(b.get("text", ""))),
                                          **gw.servers_view()},
        ("POST", "select"): lambda b, *_: (gw.select(str(b.get("tag", ""))), gw.servers_view())[1],
        ("POST", "delays"): lambda *_: {"delays": gw.test_delays()},
        ("GET", "routing"): lambda *_: {**gw.state["routing"], "catalog": _catalog(),
                                        "version": state_mod.version(gw.state["routing"])},
        ("PUT", "routing"): routing_put,
        ("GET", "devices"): lambda *_: {"devices": gw.devices_view(),
                                        "version": state_mod.version(gw.state["devices"])},
        ("PUT", "devices"): devices_put,
        ("GET", "settings"): lambda *_: settings_view(),
        ("PUT", "settings"): settings_put,
        ("GET", "check"): lambda b, q, _: gw.check(q.get("host", [""])[0]),
        ("POST", "byedpi-test"): lambda *_: {"results": gw.byedpi_test()},
        ("GET", "zapret"): lambda *_: gw.zapret_view(),
        ("PUT", "zapret"): lambda b, *_: gw.set_zapret(b),
        ("GET", "zapret/search"): lambda *_: gw.search.status(),
        ("POST", "zapret/search"): lambda b, *_: gw.search_start(b),
        ("POST", "zapret/search/stop"): lambda *_: (gw.search.stop(), gw.search.status())[1],
        ("GET", "warp"): lambda *_: gw.warp_view(),
        ("PUT", "warp"): lambda b, *_: gw.set_warp(b),
        ("POST", "warp/register"): lambda *_: gw.warp_register(),
        ("POST", "warp/import"): lambda b, *_: gw.warp_import(str(b.get("text", ""))),
        ("POST", "warp/test"): lambda *_: gw.warp_test(),
        ("GET", "connections"): lambda *_: gw.connections_view(),
        ("DELETE", "connections"): lambda b, q, arg: gw.close_connection(arg),
        ("GET", "logs"): lambda b, q, _: {"lines": gw.log.since(int(q.get("since", ["0"])[0] or 0))},
        ("POST", "apply"): lambda *_: (gw.apply(), gw.status())[1],
    }


def _resolve(routes: Dict, method: str, path: str) -> Tuple[Optional[Callable], str]:
    """Ищет обработчик: сначала точный путь, затем путь без последнего сегмента (аргумент)."""
    if (method, path) in routes:
        return routes[(method, path)], ""
    head, _, arg = path.rpartition("/")
    # /subscriptions/<id>/refresh → ключ subscriptions/refresh
    if arg == "refresh" and "/" in head:
        base, _, sub_id = head.rpartition("/")
        return routes.get((method, f"{base}/refresh")), unquote(sub_id)
    return routes.get((method, head)), unquote(arg)


def make_handler(gw: Gateway, dev: bool) -> type:
    routes = build_routes(gw)

    class Handler(BaseHTTPRequestHandler):
        server_version = "SingboxGateway"

        def log_message(self, fmt: str, *args: Any) -> None:  # тихий журнал запросов
            return

        def _allowed(self) -> bool:
            client = self.client_address[0]
            return client in INGRESS_IPS or (dev and client in ("127.0.0.1", "::1"))

        def _send(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, payload: Json) -> None:
            self._send(code, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _static(self, path: str) -> None:
            name = "index.html" if path in ("", "/") else path.lstrip("/")
            full = os.path.realpath(os.path.join(STATIC_DIR, name))
            if not full.startswith(os.path.realpath(STATIC_DIR) + os.sep) or not os.path.isfile(full):
                self._send(404, b"not found", "text/plain")
                return
            with open(full, "rb") as handle:
                body = handle.read()
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self._send(200, body, ctype)

        def _api(self, method: str, path: str, query: Json) -> None:
            handler, arg = _resolve(routes, method, path)
            if handler is None:
                self._json(404, {"ok": False, "error": "неизвестный запрос"})
                return
            body: Json = {}
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self._json(413, {"ok": False, "error": "слишком большой запрос"})
                return
            if length:
                try:
                    body = json.loads(self.rfile.read(length))
                except json.JSONDecodeError:
                    self._json(400, {"ok": False, "error": "некорректный JSON"})
                    return
            try:
                self._json(200, {"ok": True, **(handler(body, query, arg) or {})})
            except state_mod.Conflict as exc:
                self._json(409, {"ok": False, "conflict": True, "error": str(exc)})
            except USER_ERRORS as exc:
                message = exc.args[0] if exc.args else str(exc)
                self._json(400, {"ok": False, "error": str(message)})
            except Exception as exc:  # noqa: BLE001 — показываем ошибку в интерфейсе и журнале
                gw.log.add("gateway", "ошибка API: " + "".join(traceback.format_exception_only(type(exc), exc)))
                self._json(500, {"ok": False, "error": f"внутренняя ошибка: {exc}"})

        def _dispatch(self, method: str) -> None:
            if not self._allowed():
                self._send(403, b"forbidden", "text/plain")
                return
            parts = urlsplit(self.path)
            if parts.path.startswith("/api/"):
                self._api(method, parts.path[len("/api/"):].strip("/"), parse_qs(parts.query))
            elif method == "GET":
                self._static(parts.path)
            else:
                self._send(405, b"method not allowed", "text/plain")

        def do_GET(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._dispatch("POST")

        def do_PUT(self) -> None:  # noqa: N802
            self._dispatch("PUT")

        def do_DELETE(self) -> None:  # noqa: N802
            self._dispatch("DELETE")

    return Handler


def serve(gw: Gateway, port: int, dev: bool) -> ThreadingHTTPServer:
    host = "127.0.0.1" if dev else "0.0.0.0"
    server = ThreadingHTTPServer((host, port), make_handler(gw, dev))
    server.daemon_threads = True
    return server
