"""Соединения в реальном времени: кто, куда и каким маршрутом, по данным Clash API sing-box."""
import re
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional

from .clash import ClashClient
from .rulesets import CATALOG

Json = Dict[str, Any]

HISTORY_SIZE = 300
HISTORY_SHOWN = 150
BYPASS_TAGS = ("zapret", "byedpi", "warp", "direct", "block")
LIST_RE = re.compile(r"list-([a-z0-9_]+)")


def route_of(chains: List[str]) -> str:
    """Маршрут по цепочке outbound: обход, напрямую или VPN (любой сервер подписки)."""
    for tag in BYPASS_TAGS:
        if tag in chains:
            return tag
    return "proxy" if chains else "direct"


def describe_rule(rule: str, payload: str) -> str:
    """«rule_set=[list-youtube]» → «список «YouTube»»; final → «по умолчанию»."""
    if not rule or rule.lower() == "final":
        return "по умолчанию"
    names = LIST_RE.findall(f"{rule} {payload}")
    titles = [CATALOG[n][0] for n in names if n in CATALOG]
    if titles:
        return "список «" + "», «".join(dict.fromkeys(titles)) + "»"
    if "source_ip_cidr" in rule:
        return "режим устройства"
    if "domain" in rule or "ip_cidr" in rule:
        return "ваш список"
    return rule.split("=>")[0].strip()[:80]


def _row(conn: Json, names: Dict[str, str]) -> Json:
    meta = conn.get("metadata") or {}
    chains = conn.get("chains") or []
    route = route_of(chains)
    source = meta.get("sourceIP", "")
    return {
        "id": conn.get("id", ""), "host": meta.get("host") or meta.get("destinationIP", ""),
        "ip": meta.get("destinationIP", ""), "port": meta.get("destinationPort", ""),
        "network": meta.get("network", ""), "source": source, "device": names.get(source, ""),
        "route": route, "server": chains[0] if route == "proxy" and chains else None,
        "rule": describe_rule(conn.get("rule", ""), conn.get("rulePayload", "")),
        "upload": conn.get("upload", 0), "download": conn.get("download", 0), "start": conn.get("start", ""),
    }


class ConnectionTracker:
    """Снимки соединений; закрытые с прошлого снимка уходят в историю."""

    def __init__(self, clash: ClashClient, device_names: Callable[[], Dict[str, str]]) -> None:
        self._clash = clash
        self._device_names = device_names
        self._lock = threading.Lock()
        self._previous: Dict[str, Json] = {}
        self._history: Deque[Json] = deque(maxlen=HISTORY_SIZE)

    def snapshot(self) -> Optional[Json]:
        raw = self._clash.connections()
        if raw is None:
            return None
        names = self._device_names()
        rows = [_row(conn, names) for conn in raw.get("connections") or []]
        now = time.time()
        with self._lock:
            current = {row["id"]: row for row in rows}
            closed_now = [{**row, "closed_at": now} for cid, row in self._previous.items() if cid not in current]
            self._history.extendleft(closed_now)
            self._previous = current
            closed = list(self._history)[:HISTORY_SHOWN]
        return {"connections": rows, "closed": closed, "time": now,
                "upload_total": raw.get("uploadTotal", 0), "download_total": raw.get("downloadTotal", 0)}

    def close(self, conn_id: str) -> bool:
        return self._clash.close_connection(conn_id)
