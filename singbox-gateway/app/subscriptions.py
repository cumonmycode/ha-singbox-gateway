"""Загрузка и разбор подписок: base64-список ссылок, обычный список или JSON sing-box."""
import json
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from .links import LinkError, b64decode, parse_links

Json = Dict[str, Any]

USER_AGENT = "v2rayN/7.10"
FETCH_TIMEOUT = 20
MAX_BODY = 5 * 1024 * 1024
SERVER_TYPES = frozenset({"vless", "vmess", "trojan", "shadowsocks", "hysteria2", "tuic", "hysteria"})


class SubscriptionError(RuntimeError):
    """Подписку не удалось загрузить или разобрать."""


def parse_userinfo(header: Optional[str]) -> Optional[Json]:
    """Заголовок subscription-userinfo: upload=1; download=2; total=3; expire=4."""
    if not header:
        return None
    info: Json = {}
    for part in header.split(";"):
        key, _, value = part.strip().partition("=")
        if key in ("upload", "download", "total", "expire") and value.strip().isdigit():
            info[key] = int(value.strip())
    return info or None


def _profile_title(header: Optional[str]) -> str:
    if not header:
        return ""
    if header.startswith("base64:"):
        try:
            return b64decode(header[len("base64:"):]).strip()
        except LinkError:
            return ""
    return header.strip()


def _from_singbox_json(text: str) -> Optional[List[Json]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("outbounds"), list):
        return None
    return [o for o in data["outbounds"] if isinstance(o, dict) and o.get("type") in SERVER_TYPES]


def decode_body(text: str) -> Tuple[List[Json], List[str]]:
    """Возвращает (серверы, ошибки разбора отдельных строк)."""
    text = text.strip()
    servers = _from_singbox_json(text)
    if servers is not None:
        return servers, []
    if "://" not in text.split("\n", 1)[0]:
        try:
            text = b64decode(text)
        except LinkError as exc:
            raise SubscriptionError("ответ сервера — не список ссылок и не base64") from exc
    return parse_links(text)


def fetch(url: str) -> Json:
    """Скачивает подписку. Возвращает servers, errors, userinfo, title."""
    if not url.startswith(("http://", "https://")):
        raise SubscriptionError("адрес подписки должен начинаться с http:// или https://")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as response:
            body = response.read(MAX_BODY).decode("utf-8", errors="replace")
            headers = response.headers
    except OSError as exc:
        raise SubscriptionError(f"не удалось скачать подписку: {exc}") from exc
    servers, errors = decode_body(body)
    if not servers:
        raise SubscriptionError("в подписке нет поддерживаемых серверов" + (f" ({errors[0]})" if errors else ""))
    return {
        "servers": servers,
        "errors": errors,
        "userinfo": parse_userinfo(headers.get("subscription-userinfo")),
        "title": _profile_title(headers.get("profile-title")),
    }
