"""Разбор ссылок на серверы (vless, vmess, trojan, ss, hysteria2) в outbound sing-box."""
import base64
import binascii
import json
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

Json = Dict[str, Any]
Query = Dict[str, List[str]]

DEFAULT_FINGERPRINT = "chrome"
SUPPORTED_SCHEMES = ("vless", "vmess", "trojan", "ss", "hysteria2", "hy2")


MAX_UNQUOTE_ROUNDS = 3


class LinkError(ValueError):
    """Ссылку на сервер не удалось разобрать."""


def display_name(text: str) -> str:
    """Имя сервера из #фрагмента ссылки. Некоторые панели кодируют его дважды
    (%25F0…), поэтому раскодируем, пока что-то меняется."""
    name = str(text or "")
    for _ in range(MAX_UNQUOTE_ROUNDS):
        decoded = unquote(name)
        if decoded == name:
            break
        name = decoded
    return name.strip()


def b64decode(text: str) -> str:
    """Декодирует base64 (обычный и URL-safe, с паддингом и без)."""
    cleaned = "".join(text.strip().split())
    cleaned += "=" * (-len(cleaned) % 4)
    try:
        raw = base64.urlsafe_b64decode(cleaned.replace("+", "-").replace("/", "_"))
        return raw.decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise LinkError("не удалось декодировать base64") from exc


def _param(query: Query, key: str, default: str = "") -> str:
    return query.get(key, [default])[0]


def _is_true(value: str) -> bool:
    return value.lower() in ("1", "true", "yes")


def _endpoint(link: str) -> Tuple[Any, str, Optional[int], Query]:
    parts = urlsplit(link)
    try:
        port = parts.port
    except ValueError as exc:
        raise LinkError(f"неверный порт: {exc}") from exc
    if not parts.hostname:
        raise LinkError("нет адреса сервера")
    return parts, parts.hostname, port, parse_qs(parts.query)


def _tls(security: str, sni: str, fingerprint: str, alpn: str, insecure: bool,
         public_key: str = "", short_id: str = "") -> Optional[Json]:
    if security in ("", "none"):
        return None
    if security not in ("tls", "reality", "xtls"):
        raise LinkError(f"неизвестный security={security}")
    tls: Json = {"enabled": True, "server_name": sni}
    if security == "reality":
        if not public_key:
            raise LinkError("для REALITY нужен параметр pbk (публичный ключ)")
        tls["reality"] = {"enabled": True, "public_key": public_key, "short_id": short_id}
        fingerprint = fingerprint or DEFAULT_FINGERPRINT
    if fingerprint:
        tls["utls"] = {"enabled": True, "fingerprint": fingerprint}
    if alpn:
        tls["alpn"] = alpn.split(",")
    if insecure:
        tls["insecure"] = True
    return tls


def _transport(kind: str, path: str, host: str, service_name: str) -> Optional[Json]:
    path = path or "/"
    if kind in ("", "tcp", "raw"):
        return None
    if kind == "ws":
        transport: Json = {"type": "ws", "path": path}
        if host:
            transport["headers"] = {"Host": host}
        return transport
    if kind == "grpc":
        return {"type": "grpc", "service_name": service_name}
    if kind == "httpupgrade":
        transport = {"type": "httpupgrade", "path": path}
        if host:
            transport["host"] = host
        return transport
    if kind in ("http", "h2"):
        transport = {"type": "http", "path": path}
        if host:
            transport["host"] = host.split(",")
        return transport
    if kind in ("xhttp", "splithttp"):
        raise LinkError("транспорт xhttp не поддерживается sing-box")
    raise LinkError(f"неизвестный транспорт type={kind}")


def _query_tls(query: Query, host: str, default_security: str) -> Optional[Json]:
    return _tls(
        security=_param(query, "security", default_security),
        sni=_param(query, "sni") or _param(query, "peer") or host,
        fingerprint=_param(query, "fp"),
        alpn=_param(query, "alpn"),
        insecure=_is_true(_param(query, "allowInsecure")) or _is_true(_param(query, "insecure")),
        public_key=_param(query, "pbk"),
        short_id=_param(query, "sid"),
    )


def _query_transport(query: Query) -> Optional[Json]:
    return _transport(_param(query, "type", "tcp"), _param(query, "path"),
                      _param(query, "host"), _param(query, "serviceName"))


def _with_optional(outbound: Json, **fields: Any) -> Json:
    return {**outbound, **{k: v for k, v in fields.items() if v}}


def parse_vless(link: str) -> Json:
    parts, host, port, query = _endpoint(link)
    uuid = unquote(parts.username or "")
    if not uuid:
        raise LinkError("в ссылке VLESS нет UUID")
    base = {
        "type": "vless", "tag": display_name(parts.fragment) or f"vless-{host}",
        "server": host, "server_port": port or 443, "uuid": uuid, "packet_encoding": "xudp",
    }
    return _with_optional(base, flow=_param(query, "flow"),
                          tls=_query_tls(query, host, "none"), transport=_query_transport(query))


def parse_trojan(link: str) -> Json:
    parts, host, port, query = _endpoint(link)
    password = unquote(parts.username or "")
    if not password:
        raise LinkError("в ссылке Trojan нет пароля")
    base = {
        "type": "trojan", "tag": display_name(parts.fragment) or f"trojan-{host}",
        "server": host, "server_port": port or 443, "password": password,
    }
    return _with_optional(base, tls=_query_tls(query, host, "tls"), transport=_query_transport(query))


def parse_vmess(link: str) -> Json:
    try:
        data = json.loads(b64decode(link.split("://", 1)[1]))
    except (json.JSONDecodeError, LinkError) as exc:
        raise LinkError("ссылка VMess повреждена") from exc
    host = str(data.get("add", "")).strip()
    if not host or not data.get("id"):
        raise LinkError("в ссылке VMess нет адреса или UUID")
    base = {
        "type": "vmess", "tag": display_name(data.get("ps")) or f"vmess-{host}",
        "server": host, "server_port": int(data.get("port") or 443),
        "uuid": str(data["id"]), "security": str(data.get("scy") or "auto"),
        "alter_id": int(data.get("aid") or 0),
    }
    tls = _tls(str(data.get("tls") or ""), str(data.get("sni") or data.get("host") or host),
               str(data.get("fp") or ""), str(data.get("alpn") or ""), False)
    transport = _transport(str(data.get("net") or "tcp"), str(data.get("path") or ""),
                           str(data.get("host") or ""), str(data.get("path") or ""))
    return _with_optional(base, tls=tls, transport=transport)


def parse_shadowsocks(link: str) -> Json:
    body, _, fragment = link.split("://", 1)[1].partition("#")
    body = body.split("?", 1)[0].rstrip("/")
    if "@" not in body:
        body = b64decode(body)
    userinfo, _, endpoint = body.rpartition("@")
    if ":" not in userinfo:
        userinfo = b64decode(unquote(userinfo))
    method, _, password = unquote(userinfo).partition(":")
    host, _, port = endpoint.rpartition(":")
    if not method or not password or not host or not port.isdigit():
        raise LinkError("ссылка Shadowsocks повреждена")
    return {
        "type": "shadowsocks", "tag": display_name(fragment) or f"ss-{host}",
        "server": host.strip("[]"), "server_port": int(port), "method": method, "password": password,
    }


def parse_hysteria2(link: str) -> Json:
    parts, host, port, query = _endpoint(link)
    password = unquote(parts.username or "")
    if parts.password:
        password = f"{password}:{unquote(parts.password)}"
    if not password:
        raise LinkError("в ссылке Hysteria2 нет пароля")
    tls: Json = {"enabled": True, "server_name": _param(query, "sni") or host, "alpn": ["h3"]}
    if _is_true(_param(query, "insecure")):
        tls["insecure"] = True
    outbound: Json = {
        "type": "hysteria2", "tag": display_name(parts.fragment) or f"hy2-{host}",
        "server": host, "server_port": port or 443, "password": password, "tls": tls,
    }
    obfs = _param(query, "obfs")
    if obfs == "salamander":
        outbound["obfs"] = {"type": "salamander", "password": _param(query, "obfs-password")}
    elif obfs:
        raise LinkError(f"неизвестный obfs={obfs}")
    ports = _param(query, "mport")
    if ports:
        outbound["server_ports"] = [_port_range(p) for p in ports.split(",") if p.strip()]
    return outbound


def _port_range(text: str) -> str:
    """«20000-30000» → «20000:30000», «443» → «443:443» (sing-box принимает только диапазоны)."""
    start, _, end = text.strip().replace(":", "-").partition("-")
    if not start.isdigit() or (end and not end.isdigit()):
        raise LinkError(f"неверный диапазон портов mport={text.strip()}")
    return f"{start}:{end or start}"


_PARSERS = {
    "vless": parse_vless, "vmess": parse_vmess, "trojan": parse_trojan,
    "ss": parse_shadowsocks, "hysteria2": parse_hysteria2, "hy2": parse_hysteria2,
}


def parse_link(link: str) -> Json:
    link = link.strip()
    scheme = link.split("://", 1)[0].lower() if "://" in link else ""
    parser = _PARSERS.get(scheme)
    if parser is None:
        raise LinkError("поддерживаются ссылки " + ", ".join(f"{s}://" for s in SUPPORTED_SCHEMES))
    return parser(link)


def parse_links(text: str) -> Tuple[List[Json], List[str]]:
    """Разбирает текст со ссылками построчно. Возвращает (серверы, ошибки)."""
    servers: List[Json] = []
    errors: List[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            servers.append(parse_link(line))
        except (LinkError, ValueError) as exc:
            errors.append(f"строка {number}: {exc}")
    return servers, errors
