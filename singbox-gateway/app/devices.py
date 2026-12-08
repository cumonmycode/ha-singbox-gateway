"""Поиск устройств в сети: таблица соседей и аренды DHCP."""
import os
import re
import subprocess
from typing import Any, Dict, List

Json = Dict[str, Any]

NEIGH_RE = re.compile(r"^(\d+\.\d+\.\d+\.\d+)\s.*lladdr\s+([0-9a-f:]{17})\s*(\w*)", re.I)
ARP_RE = re.compile(r"\((\d+\.\d+\.\d+\.\d+)\) at ([0-9a-f:]{11,17})", re.I)
COMMAND_TIMEOUT = 5


def _normalize_mac(mac: str) -> str:
    return ":".join(part.zfill(2) for part in mac.lower().split(":"))


def _run(argv: List[str]) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=COMMAND_TIMEOUT, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def neighbors(iface: str) -> List[Json]:
    """IP и MAC соседей. На Linux — ip neigh, иначе (разработка на macOS) — arp -an."""
    output = _run(["ip", "-4", "neigh", "show", "dev", iface])
    found = []
    for line in output.splitlines():
        match = NEIGH_RE.match(line.replace(f"dev {iface} ", ""))
        if match and match.group(3).upper() != "FAILED":
            found.append({"ip": match.group(1), "mac": _normalize_mac(match.group(2))})
    if found or output:
        return found
    for match in ARP_RE.finditer(_run(["arp", "-an"])):
        found.append({"ip": match.group(1), "mac": _normalize_mac(match.group(2))})
    return found


def leases(path: str) -> Dict[str, Json]:
    """Аренды dnsmasq: строки «expiry mac ip hostname clientid»."""
    result: Dict[str, Json] = {}
    if not os.path.exists(path):
        return result
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) >= 4:
                hostname = "" if parts[3] == "*" else parts[3]
                result[_normalize_mac(parts[1])] = {"ip": parts[2], "hostname": hostname}
    return result


def discover(iface: str, lease_path: str, configured: Dict[str, Json], exclude_ips: List[str]) -> List[Json]:
    """Объединяет найденные и настроенные устройства в один список."""
    lease_map = leases(lease_path)
    seen: Dict[str, Json] = {}
    for item in neighbors(iface):
        if item["ip"] in exclude_ips or item["mac"] in ("ff:ff:ff:ff:ff:ff", "00:00:00:00:00:00"):
            continue
        seen[item["mac"]] = {"mac": item["mac"], "ip": item["ip"], "online": True}
    for mac, lease in lease_map.items():
        seen.setdefault(mac, {"mac": mac, "ip": lease["ip"], "online": False})
    for mac, device in configured.items():
        seen.setdefault(mac, {"mac": mac, "ip": device.get("ip", ""), "online": False})

    result = []
    for mac, item in seen.items():
        config = configured.get(mac, {})
        result.append({
            **item,
            "hostname": lease_map.get(mac, {}).get("hostname", ""),
            "name": config.get("name", ""),
            "mode": config.get("mode", "rules"),
            "pinned_ip": config.get("ip", ""),
        })
    return sorted(result, key=lambda d: (not d["online"], d["name"] or d["hostname"] or "~", d["ip"]))
