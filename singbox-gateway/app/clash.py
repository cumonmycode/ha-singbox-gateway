"""Клиент Clash API sing-box: выбор сервера, пинг, трафик."""
import json
import urllib.error
import urllib.request
from typing import Any, Dict, Optional
from urllib.parse import quote, urlencode

Json = Dict[str, Any]

API_TIMEOUT = 5
DELAY_URL = "https://www.gstatic.com/generate_204"
DELAY_TIMEOUT_MS = 5000


class ClashClient:
    def __init__(self, address: str, secret: str) -> None:
        self.base = f"http://{address}"
        self.secret = secret

    def _request(self, method: str, path: str, body: Optional[Json] = None,
                 timeout: float = API_TIMEOUT) -> Optional[Json]:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Authorization": f"Bearer {self.secret}", "Content-Type": "application/json",
        })
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        except (urllib.error.URLError, OSError):
            return None
        return json.loads(raw) if raw else {}

    def selector(self, name: str = "proxy") -> Optional[Json]:
        return self._request("GET", f"/proxies/{quote(name, safe='')}")

    def select(self, tag: str, name: str = "proxy") -> bool:
        return self._request("PUT", f"/proxies/{quote(name, safe='')}", {"name": tag}) is not None

    def delay(self, tag: str) -> Optional[int]:
        query = urlencode({"url": DELAY_URL, "timeout": DELAY_TIMEOUT_MS})
        result = self._request("GET", f"/proxies/{quote(tag, safe='')}/delay?{query}",
                               timeout=DELAY_TIMEOUT_MS / 1000 + 2)
        if not result or not isinstance(result.get("delay"), int):
            return None
        return result["delay"] or None

    def connections(self) -> Optional[Json]:
        return self._request("GET", "/connections")

    def close_connection(self, conn_id: str) -> bool:
        return self._request("DELETE", f"/connections/{quote(conn_id, safe='')}") is not None

    def traffic(self) -> Optional[Json]:
        result = self.connections()
        if result is None:
            return None
        return {
            "upload": result.get("uploadTotal", 0),
            "download": result.get("downloadTotal", 0),
            "connections": len(result.get("connections") or []),
        }
