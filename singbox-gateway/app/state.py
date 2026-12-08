"""Состояние шлюза в /data/state.json: подписки, выбор сервера, маршрутизация, устройства, сеть.

Схема:
  subscriptions: [{id, name, kind: "url"|"manual", url, links, servers: [outbound],
                   userinfo: {upload, download, total, expire}, updated_at, error, errors}]
  selected: "auto" | тег сервера
  routing: {final: "direct"|"proxy",
            lists: {имя_списка: "proxy"|"byedpi"|"direct"|"block"},
            custom: {группа: "домены и IP, по одному в строке"}}
  devices: {MAC: {name, ip, mode: "rules"|"proxy"|"direct"}}
  network: {dhcp_enabled, dhcp_start, dhcp_end, direct_dns, remote_dns}
  byedpi: {enabled, args}
  refresh_hours: часы между обновлениями подписок
"""
import copy
import ipaddress
import json
import os
import re
import tempfile
from typing import Any, Dict, List, Tuple

from .links import display_name
from .rulesets import CATALOG

Json = Dict[str, Any]

GROUPS = ("proxy", "byedpi", "direct", "block")
DEVICE_MODES = ("rules", "proxy", "direct")
FINAL_ROUTES = ("direct", "proxy")
DEFAULT_BYEDPI_ARGS = "--disorder 1 --split 3+s --tlsrec 1+s --auto=torst --timeout 3"
MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
MAX_NAME = 64

DEFAULT_STATE: Json = {
    "subscriptions": [],
    "selected": "auto",
    "routing": {
        "final": "direct",
        "lists": {"russia_inside": "proxy", "geoblock": "proxy", "youtube": "byedpi"},
        "custom": {group: "" for group in GROUPS},
    },
    "devices": {},
    "network": {"dhcp_enabled": False, "dhcp_start": "", "dhcp_end": "",
                "direct_dns": "", "remote_dns": "1.1.1.1"},
    "byedpi": {"enabled": True, "args": DEFAULT_BYEDPI_ARGS},
    "refresh_hours": 12,
}


def _merge(defaults: Json, loaded: Json) -> Json:
    result = copy.deepcopy(defaults)
    for key, value in loaded.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict) and key not in ("lists", "devices"):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


def load(path: str) -> Json:
    if not os.path.exists(path):
        return copy.deepcopy(DEFAULT_STATE)
    with open(path, encoding="utf-8") as handle:
        return _decode_names(_merge(DEFAULT_STATE, json.load(handle)))


def _decode_names(state: Json) -> Json:
    """Чинит имена, сохранённые версиями до 0.2.4 без полного раскодирования."""
    subscriptions = [
        {**sub, "servers": [{**server, "tag": display_name(server["tag"])} if server.get("tag") else server
                            for server in sub.get("servers", [])]}
        for sub in state["subscriptions"]
    ]
    return {**state, "subscriptions": subscriptions, "selected": display_name(state.get("selected")) or "auto"}


def save(path: str, state: Json) -> None:
    """Атомарная запись: сначала во временный файл, затем переименование."""
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".state-")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def all_servers(state: Json) -> List[Tuple[str, Json]]:
    """Все серверы всех подписок с уникальными тегами: [(id подписки, outbound)]."""
    seen = {"direct", "byedpi", "proxy", "auto", "block"}
    result = []
    for sub in state["subscriptions"]:
        for server in sub.get("servers", []):
            base = str(server.get("tag") or server.get("server") or "server")[:MAX_NAME]
            tag, n = base, 2
            while tag in seen:
                tag, n = f"{base} ({n})", n + 1
            seen.add(tag)
            result.append((sub["id"], {**server, "tag": tag}))
    return result


def _clean_text(value: Any) -> str:
    lines = [line.strip() for line in str(value or "").splitlines()]
    return "\n".join(line for line in lines if line)


def validate_routing(payload: Json) -> Json:
    final = payload.get("final", "direct")
    if final not in FINAL_ROUTES:
        raise ValueError("final: допустимо direct или proxy")
    lists = {}
    for name, group in (payload.get("lists") or {}).items():
        if name not in CATALOG:
            raise ValueError(f"неизвестный список {name}")
        if group not in GROUPS:
            raise ValueError(f"список {name}: неизвестная группа {group}")
        lists[name] = group
    custom = {group: _clean_text((payload.get("custom") or {}).get(group)) for group in GROUPS}
    return {"final": final, "lists": lists, "custom": custom}


def _optional_ip(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if text:
        try:
            ipaddress.ip_address(text)
        except ValueError as exc:
            raise ValueError(f"{field}: «{text}» — не IP-адрес") from exc
    return text


def validate_network(payload: Json) -> Json:
    dhcp_enabled = bool(payload.get("dhcp_enabled"))
    start = _optional_ip(payload.get("dhcp_start"), "Начало диапазона DHCP")
    end = _optional_ip(payload.get("dhcp_end"), "Конец диапазона DHCP")
    if dhcp_enabled and not (start and end):
        raise ValueError("для DHCP укажите начало и конец диапазона")
    remote_dns = str(payload.get("remote_dns") or "1.1.1.1").strip()
    return {
        "dhcp_enabled": dhcp_enabled, "dhcp_start": start, "dhcp_end": end,
        "direct_dns": _optional_ip(payload.get("direct_dns"), "Обычный DNS"),
        "remote_dns": _optional_ip(remote_dns, "DNS через VPN"),
    }


def validate_devices(payload: Json) -> Json:
    devices = {}
    for mac, device in (payload or {}).items():
        mac = str(mac).lower()
        if not MAC_RE.match(mac):
            raise ValueError(f"неверный MAC-адрес {mac}")
        mode = device.get("mode", "rules")
        if mode not in DEVICE_MODES:
            raise ValueError(f"{mac}: неизвестный режим {mode}")
        devices[mac] = {
            "name": str(device.get("name") or "")[:MAX_NAME],
            "ip": _optional_ip(device.get("ip"), f"IP устройства {mac}"),
            "mode": mode,
        }
    return devices


def validate_byedpi(payload: Json) -> Json:
    args = str(payload.get("args") or "").strip() or DEFAULT_BYEDPI_ARGS
    if any(ch in args for ch in ";&|`$<>\n"):
        raise ValueError("параметры ByeDPI содержат недопустимые символы")
    return {"enabled": bool(payload.get("enabled")), "args": args}
