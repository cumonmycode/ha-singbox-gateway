"""Сборка конфига sing-box из состояния шлюза."""
import ipaddress
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from . import rules, warp
from .rulesets import RuleSets
from .failover import DIRECT
from .state import GROUPS, all_servers
from .zapret import ZAPRET_MARK

Json = Dict[str, Any]

TUN_NAME = "sbtun0"
TUN_ADDRESS = "198.18.0.1/30"
BYEDPI_PORT = 1080
BYEDPI_UID = 1080
DNS_PORT = 53
CLASH_API = "127.0.0.1:9090"
DEV_MIXED_PORT = 2080
URLTEST_URL = "https://www.gstatic.com/generate_204"
URLTEST_INTERVAL = "5m"
# Локальные сети и сети Docker внутри HAOS не заворачиваем в TUN.
EXCLUDED_ROUTES = (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
    "100.64.0.0/10", "169.254.0.0/16", "224.0.0.0/4",
)


@dataclass(frozen=True)
class Network:
    iface: str
    addr: str  # адрес с маской, например 192.168.3.10/24
    gateway: str

    @property
    def ip(self) -> str:
        return str(ipaddress.ip_interface(self.addr).ip)

    @property
    def subnet(self) -> str:
        return str(ipaddress.ip_interface(self.addr).network)


@dataclass(frozen=True)
class BuildEnv:
    network: Network
    rulesets: RuleSets
    data_dir: str
    clash_secret: str
    dev: bool = False
    # auto_redirect нужен ct mark в nftables; в ядре HA OS его нет (CONFIG_NF_CONNTRACK_MARK).
    auto_redirect: bool = True


def _outbounds(state: Json) -> Tuple[List[Json], Optional[str]]:
    servers = [server for _, server in all_servers(state)]
    outbounds: List[Json] = [{"type": "direct", "tag": "direct"}, *servers]
    if not servers:
        return outbounds, None
    tags = [s["tag"] for s in servers]
    selected = state.get("selected") if state.get("selected") in tags else "auto"
    outbounds.append({"type": "urltest", "tag": "auto", "outbounds": tags,
                      "url": URLTEST_URL, "interval": URLTEST_INTERVAL})
    # direct в конце — запасной путь: на него шлюз переключается, если VPN не отвечает (failover.py).
    outbounds.append({"type": "selector", "tag": "proxy", "outbounds": ["auto", *tags, DIRECT],
                      "default": selected, "interrupt_exist_connections": True})
    return outbounds, "proxy"


Groups = Dict[str, List[Json]]


def _group_matchers(state: Json, env: BuildEnv, warnings: List[str]) -> Tuple[Groups, Groups]:
    """Условия по группам: (для маршрутов, для DNS — только домены)."""
    routing = state["routing"]
    available = set(env.rulesets.available(routing["lists"]))
    with_domains = set(env.rulesets.with_domains(routing["lists"]))
    route_groups: Groups = {}
    dns_groups: Groups = {}
    for group in GROUPS:
        names = [n for n, g in routing["lists"].items() if g == group]
        missing = [n for n in names if n not in available]
        if missing:
            warnings.append(f"списки ещё не скачаны и пропущены: {', '.join(missing)}")
        fields, errors = rules.classify(routing["custom"].get(group, ""))
        warnings.extend(f"свой список «{group}»: {e}" for e in errors)
        route_groups[group] = rules.matchers(fields, [f"list-{n}" for n in names if n in available])
        domain_fields = {k: v for k, v in fields.items() if k != "ip_cidr"}
        dns_groups[group] = rules.matchers(domain_fields, [f"dns-list-{n}" for n in names if n in with_domains])
    return route_groups, dns_groups


def _rule_set_entries(state: Json, env: BuildEnv) -> List[Json]:
    names = sorted(state["routing"]["lists"])
    entries = [{"type": "local", "tag": f"list-{n}", "format": "binary", "path": env.rulesets.path(n)}
               for n in env.rulesets.available(names)]
    entries += [{"type": "local", "tag": f"dns-list-{n}", "format": "binary", "path": env.rulesets.dns_path(n)}
                for n in env.rulesets.with_domains(names)]
    return entries


def _device_ips(state: Json, mode: str) -> List[str]:
    return [f"{d['ip']}/32" for d in state["devices"].values() if d.get("mode") == mode and d.get("ip")]


# Маршруты-обходы: включён ли, тег outbound, подпись для предупреждений.
BYPASS_ROUTES = (("byedpi", "ByeDPI"), ("zapret", "zapret"), ("warp", "WARP"))


# QUIC, в котором шлюз не распознал имя сайта и который не попал ни в один список по IP.
# Без правила он уходит по маршруту по умолчанию, и если адрес подменён сторонним DNS
# (например, 240.0.0.x) или заблокирован, приложение секундами ждёт ответа в пустоту.
# Отказ сразу переводит приложение на TCP, где имя распознаётся надёжно.
UNRECOGNIZED_QUIC_RULE: Json = {
    "type": "logical", "mode": "and",
    "rules": [{"network": "udp", "port": 443}, {"domain_regex": [".+"], "invert": True}],
    "action": "reject",
}


def _route_rules(state: Json, groups: Dict[str, List[Json]], proxy: Optional[str],
                 enabled: Dict[str, bool], warnings: List[str]) -> List[Json]:
    result: List[Json] = [
        {"action": "sniff"},
        {"protocol": "dns", "action": "hijack-dns"},
        {"inbound": "dns-in", "action": "hijack-dns"},
        {"ip_is_private": True, "outbound": "direct"},
    ]
    direct_devices = _device_ips(state, "direct")
    if direct_devices:
        result.append({"source_ip_cidr": direct_devices, "outbound": "direct"})
    proxy_devices = _device_ips(state, "proxy")
    if proxy_devices and proxy:
        result.append({"source_ip_cidr": proxy_devices, "outbound": proxy})
    elif proxy_devices:
        warnings.append("устройства «всё через VPN» идут напрямую: нет серверов")

    if proxy:
        # Регистрация WARP: api.cloudflareclient.com в России напрямую недоступен.
        result.append({"domain": [warp.API_HOST], "outbound": proxy})
    result.extend({**m, "action": "reject"} for m in groups["block"])
    result.extend({**m, "outbound": "direct"} for m in groups["direct"])
    for route, title in BYPASS_ROUTES:
        if groups[route] and not enabled[route]:
            warnings.append(f"группа {title} не работает: {title} выключен")
            continue
        for m in groups[route] if enabled[route] else []:
            if route == "byedpi":
                # ByeDPI работает только с TCP: QUIC режем, чтобы клиент перешёл на TCP.
                result.append({**m, "network": "udp", "port": 443, "action": "reject"})
            result.append({**m, "outbound": route})
    if groups["proxy"] and not proxy:
        warnings.append("группа VPN не работает: добавьте подписку или сервер")
    elif proxy:
        result.extend({**m, "outbound": proxy} for m in groups["proxy"])
    result.append(UNRECOGNIZED_QUIC_RULE)
    return result


def _dns(state: Json, env: BuildEnv, groups: Groups, proxy: Optional[str]) -> Json:
    """groups — доменные условия (без IP)."""
    network = state["network"]
    servers: List[Json] = [{"type": "udp", "tag": "dns-direct",
                            "server": network.get("direct_dns") or env.network.gateway}]
    dns_rules: List[Json] = [{**m, "action": "reject"} for m in groups["block"]]
    final = "dns-direct"
    if proxy:
        servers.append({"type": "https", "tag": "dns-remote",
                        "server": network.get("remote_dns") or "1.1.1.1", "detour": proxy})
        direct_devices = _device_ips(state, "direct")
        if direct_devices:
            dns_rules.append({"source_ip_cidr": direct_devices, "server": "dns-direct"})
        proxy_devices = _device_ips(state, "proxy")
        if proxy_devices:
            dns_rules.append({"source_ip_cidr": proxy_devices, "server": "dns-remote"})
        if state["routing"]["final"] == "proxy":
            for group in ("direct", "byedpi", "zapret", "warp"):
                dns_rules.extend({**m, "server": "dns-direct"} for m in groups[group])
            final = "dns-remote"
        else:
            dns_rules.extend({**m, "server": "dns-remote"} for m in groups["proxy"])
    return {"servers": servers, "rules": dns_rules, "final": final, "strategy": "ipv4_only"}


def _inbounds(env: BuildEnv, byedpi: bool) -> List[Json]:
    if env.dev:
        return [{"type": "mixed", "tag": "mixed-in", "listen": "127.0.0.1", "listen_port": DEV_MIXED_PORT}]
    tun: Json = {
        "type": "tun", "tag": "tun-in", "interface_name": TUN_NAME, "address": [TUN_ADDRESS],
        "auto_route": True, "auto_redirect": env.auto_redirect, "strict_route": False,
        "route_exclude_address": list(dict.fromkeys([*EXCLUDED_ROUTES, env.network.subnet])),
    }
    if byedpi:
        tun["exclude_uid"] = [BYEDPI_UID]
    return [tun, {"type": "direct", "tag": "dns-in", "listen": env.network.ip, "listen_port": DNS_PORT}]


def build(state: Json, env: BuildEnv) -> Tuple[Json, List[str]]:
    """Возвращает (конфиг sing-box, предупреждения для интерфейса)."""
    warnings: List[str] = []
    enabled = {"byedpi": bool(state["byedpi"]["enabled"]), "zapret": bool(state["zapret"]["enabled"]),
               "warp": bool(state["warp"].get("enabled")) and warp.configured(state["warp"])}
    byedpi = enabled["byedpi"]
    outbounds, proxy = _outbounds(state)
    if byedpi:
        outbounds.append({"type": "socks", "tag": "byedpi", "server": "127.0.0.1",
                          "server_port": BYEDPI_PORT, "version": "5"})
    if enabled["zapret"]:
        # Сокеты этого маршрута помечены: nftables отправляет их пакеты в nfqws2.
        outbounds.append({"type": "direct", "tag": "zapret", "routing_mark": ZAPRET_MARK})
    endpoints = []
    if enabled["warp"]:
        mask = state["warp"].get("mask") and enabled["zapret"]
        endpoints.append(warp.endpoint(state["warp"], ZAPRET_MARK if mask else 0))
        if state["warp"].get("mask") and not enabled["zapret"]:
            warnings.append("маскировка WARP не работает: zapret выключен")
    groups, dns_groups = _group_matchers(state, env, warnings)
    final = proxy if state["routing"]["final"] == "proxy" and proxy else "direct"
    config = {
        "log": {"level": "info" if env.dev else "warn", "timestamp": True},
        "dns": _dns(state, env, dns_groups, proxy),
        "inbounds": _inbounds(env, byedpi),
        "outbounds": outbounds,
        "route": {
            "rules": _route_rules(state, groups, proxy, enabled, warnings),
            "rule_set": _rule_set_entries(state, env),
            "final": final,
            "auto_detect_interface": True,
            "default_domain_resolver": "dns-direct",
        },
        "experimental": {
            "cache_file": {"enabled": True, "path": f"{env.data_dir}/cache.db"},
            "clash_api": {"external_controller": CLASH_API, "secret": env.clash_secret},
        },
    }
    if endpoints:
        config["endpoints"] = endpoints
    return config, list(dict.fromkeys(warnings))
