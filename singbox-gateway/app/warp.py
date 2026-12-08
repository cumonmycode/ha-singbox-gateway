"""Cloudflare WARP и любой WireGuard: регистрация, импорт конфига, endpoint для sing-box.

Регистрация идёт к api.cloudflareclient.com. В России он часто недоступен напрямую,
поэтому sing-box отправляет этот домен через VPN, если серверы есть (config_builder).
"""
import base64
import binascii
import configparser
import ipaddress
import json
import re
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

Json = Dict[str, Any]

API_HOST = "api.cloudflareclient.com"
API_URL = f"https://{API_HOST}/v0a2158/reg"
API_HEADERS = {"CF-Client-Version": "a-6.10-2158", "User-Agent": "okhttp/3.12.1",
               "Content-Type": "application/json; charset=UTF-8"}
API_TIMEOUT = 20
DEFAULT_ENDPOINT = "engage.cloudflareclient.com:2408"
MTU = 1280
KEY_RE = re.compile(r"^[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=$")
# Маскировка рукопожатия WireGuard: перед ним nfqws2 шлёт мусорные пакеты, и DPI
# не узнаёт протокол. Работает, только если включён zapret.
MASK_PROFILE = ["--filter-udp=*", "--filter-l7=wireguard", "--payload=wireguard_initiation",
                "--lua-desync=fake:blob=fake_default_quic:repeats=6"]


class WarpError(ValueError):
    """WARP не удалось зарегистрировать или конфиг WireGuard неверен."""


def keypair(sing_box: str) -> Tuple[str, str]:
    proc = subprocess.run([sing_box, "generate", "wg-keypair"], capture_output=True, text=True,
                          timeout=10, check=False)
    keys = dict(line.split(": ", 1) for line in proc.stdout.splitlines() if ": " in line)
    if proc.returncode != 0 or "PrivateKey" not in keys or "PublicKey" not in keys:
        raise WarpError("sing-box не сгенерировал ключи WireGuard")
    return keys["PrivateKey"].strip(), keys["PublicKey"].strip()


def _reserved(client_id: str) -> List[int]:
    try:
        raw = base64.b64decode(client_id or "")
    except (binascii.Error, ValueError):
        return [0, 0, 0]
    return list(raw[:3]) if len(raw) >= 3 else [0, 0, 0]


def register(sing_box: str) -> Json:
    """Новое бесплатное устройство WARP. Возвращает настройки для state["warp"]."""
    private_key, public_key = keypair(sing_box)
    body = {"key": public_key, "install_id": "", "fcm_token": "", "model": "PC", "serial_number": "",
            "locale": "ru_RU", "tos": datetime.now(timezone.utc).isoformat(timespec="milliseconds")}
    request = urllib.request.Request(API_URL, data=json.dumps(body).encode(), headers=API_HEADERS, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=API_TIMEOUT) as response:
            answer = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise WarpError(f"Cloudflare ответил {exc.code}") from exc
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        raise WarpError("сервер регистрации WARP недоступен. Добавьте VPN-сервер: регистрация пойдёт "
                        "через него — или вставьте готовый конфиг WireGuard") from exc
    try:
        config = answer["config"]
        peer = config["peers"][0]
        addresses = config["interface"]["addresses"]
        return {"private_key": private_key, "address_v4": addresses.get("v4", ""),
                "address_v6": addresses.get("v6", ""), "peer_public_key": peer["public_key"],
                "endpoint": peer.get("endpoint", {}).get("host") or DEFAULT_ENDPOINT,
                "reserved": _reserved(config.get("client_id", "")), "account_id": str(answer.get("id", ""))}
    except (KeyError, IndexError, TypeError) as exc:
        raise WarpError("Cloudflare вернул неожиданный ответ") from exc


def parse_conf(text: str) -> Json:
    """Конфиг WireGuard ([Interface]/[Peer]), например из wgcf или от своего сервера."""
    parser = configparser.ConfigParser(strict=False)
    try:
        parser.read_string(text)
        interface, peer = parser["Interface"], parser["Peer"]
    except (configparser.Error, KeyError) as exc:
        raise WarpError("нужен конфиг WireGuard с разделами [Interface] и [Peer]") from exc
    addresses = [a.strip() for a in interface.get("Address", "").split(",") if a.strip()]
    v4 = next((a.split("/")[0] for a in addresses if ":" not in a), "")
    v6 = next((a.split("/")[0] for a in addresses if ":" in a), "")
    reserved_text = peer.get("Reserved", "") or interface.get("Reserved", "")
    reserved = [int(x) for x in re.findall(r"\d+", reserved_text)][:3] if reserved_text else [0, 0, 0]
    return {"private_key": interface.get("PrivateKey", "").strip(), "address_v4": v4, "address_v6": v6,
            "peer_public_key": peer.get("PublicKey", "").strip(), "endpoint": peer.get("Endpoint", "").strip(),
            "reserved": reserved if len(reserved) == 3 else [0, 0, 0], "account_id": ""}


def _split_endpoint(endpoint: str) -> Tuple[str, int]:
    host, _, port = endpoint.strip().rpartition(":")
    host = host.strip("[]")
    if not host or not port.isdigit() or not 0 < int(port) < 65536:
        raise WarpError(f"адрес сервера WireGuard «{endpoint}»: нужно хост:порт")
    return host, int(port)


def validate(payload: Json, current: Json) -> Json:
    """Включение и маскировка — из панели, ключи — из текущих настроек или payload."""
    merged = {**current, **{k: v for k, v in payload.items() if k in current}}
    merged["enabled"] = bool(merged.get("enabled"))
    merged["mask"] = bool(merged.get("mask"))
    if not configured(merged):
        if merged["enabled"]:
            raise WarpError("сначала зарегистрируйте WARP или вставьте конфиг WireGuard")
        return merged
    for key in ("private_key", "peer_public_key"):
        if not KEY_RE.match(merged[key]):
            raise WarpError("ключ WireGuard должен быть строкой base64 из 44 символов")
    try:
        ipaddress.IPv4Address(merged["address_v4"])
        if merged["address_v6"]:
            ipaddress.IPv6Address(merged["address_v6"])
    except ValueError as exc:
        raise WarpError("адрес интерфейса WireGuard неверен") from exc
    _split_endpoint(merged["endpoint"])
    reserved = merged.get("reserved") or [0, 0, 0]
    if len(reserved) != 3 or not all(isinstance(x, int) and 0 <= x <= 255 for x in reserved):
        raise WarpError("reserved: три числа от 0 до 255")
    return merged


def configured(settings: Json) -> bool:
    return bool(settings.get("private_key") and settings.get("peer_public_key") and settings.get("endpoint"))


def endpoint(settings: Json, routing_mark: int = 0) -> Json:
    """WireGuard endpoint sing-box с тегом warp."""
    host, port = _split_endpoint(settings["endpoint"])
    addresses = [f"{settings['address_v4']}/32"]
    if settings.get("address_v6"):
        addresses.append(f"{settings['address_v6']}/128")
    result: Json = {
        "type": "wireguard", "tag": "warp", "mtu": MTU, "address": addresses,
        "private_key": settings["private_key"],
        "peers": [{"address": host, "port": port, "public_key": settings["peer_public_key"],
                   "allowed_ips": ["0.0.0.0/0", "::/0"], "reserved": settings.get("reserved") or [0, 0, 0],
                   "persistent_keepalive_interval": 25}],
    }
    if routing_mark:
        result["routing_mark"] = routing_mark
    return result


def public_view(settings: Json) -> Json:
    """То, что видит панель: без приватного ключа."""
    return {"enabled": settings.get("enabled", False), "mask": settings.get("mask", False),
            "configured": configured(settings), "endpoint": settings.get("endpoint", ""),
            "address_v4": settings.get("address_v4", ""), "account_id": settings.get("account_id", "")}
