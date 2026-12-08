"""zapret2 (nfqws2): правила nftables, сборка командной строки, проверка стратегий.

Трафик попадает в zapret только по метке пакета. sing-box ставит ZAPRET_MARK на сокеты
маршрута «Zapret», подборщик стратегий — TEST_MARK на трафик тестового пользователя.
Метки соединений (ct mark) не используются: в ядре HA OS их нет.
"""
import re
import subprocess
from typing import Dict, List, Sequence

from .warp import MASK_PROFILE

NFQWS = "/opt/zapret2/nfqws2"
LUA_DIR = "/opt/zapret2/lua"
FAKE_DIR = "/opt/zapret2/files/fake"
LUA_LIBS = ("zapret-lib.lua", "zapret-antidpi.lua", "zapret-auto.lua")

ZAPRET_UID = 1081
DESYNC_MARK = 0x40000000
ZAPRET_MARK = 0x1001
LIVE_QUEUE = 200
LIVE_TABLE = "sbg_zapret"

# Без счётчиков соединений (nf_conntrack_acct недоступен в контейнере) в очередь
# идут только SYN/FIN/RST, пакеты с данными и начальные пакеты QUIC: короткие ACK
# при скачивании мимо nfqws2, чтобы не грузить процессор.
MIN_TCP_DATA_LEN = 120
MIN_QUIC_INITIAL_LEN = 1200
# IP + UDP + сообщение WireGuard handshake initiation (148 байт).
WG_INITIATION_LEN = 20 + 8 + 148

HTTP_STRATEGY = "--payload=http_req --lua-desync=fake:blob=fake_default_http:tcp_md5 --lua-desync=multisplit:pos=method+2"
DEFAULT_TLS = ("--payload=tls_client_hello --lua-desync=fake:blob=fake_default_tls:tcp_md5:tcp_seq=-10000 "
               "--lua-desync=multidisorder:pos=1,midsld")
DEFAULT_QUIC = "--payload=quic_initial --lua-desync=fake:blob=fake_default_quic:repeats=6"

TOKEN_RE = re.compile(r"^--[a-z0-9][a-z0-9-]*(=[A-Za-z0-9_.,:=+@/%-]*)?$")
DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9-]{1,63}\.)+[a-z0-9-]{2,63}$")
# Эти параметры шлюз задаёт сам или они дают доступ к файлам.
FORBIDDEN = {
    "qnum", "uid", "user", "fwmark", "daemon", "pidfile", "debug", "writable", "chdir",
    "intercept", "dry-run", "version", "lua-init", "hostlist", "hostlist-exclude",
    "hostlist-auto", "hostlist-auto-debug", "ipset", "ipset-exclude", "new", "template",
    "import", "filter-tcp", "filter-udp", "filter-l7", "filter-mark",
}
BLOB_FILE_RE = re.compile(r"^[a-z0-9_]+:@" + re.escape(FAKE_DIR) + r"/[A-Za-z0-9_.-]+\.bin$")


class StrategyError(ValueError):
    """Стратегия nfqws2 содержит недопустимые параметры."""


def tokens(strategy: str) -> List[str]:
    """Разбивает стратегию на параметры и проверяет каждый."""
    result = strategy.split()
    for token in result:
        if not TOKEN_RE.match(token):
            raise StrategyError(f"«{token}»: параметр должен выглядеть как --имя=значение")
        name = token[2:].split("=", 1)[0]
        if name in FORBIDDEN:
            raise StrategyError(f"--{name} задаёт шлюз, уберите его из стратегии")
        if name == "blob" and "@" in token and not BLOB_FILE_RE.match(token.split("=", 1)[1]):
            raise StrategyError(f"--blob может читать только файлы из {FAKE_DIR}")
    return result


def domains(text: str) -> List[str]:
    """Домены профиля: по одному в строке или через запятую/пробел."""
    result = []
    for item in re.split(r"[\s,]+", text.strip().lower()):
        item = item.removeprefix("*.").strip(".")
        if not item:
            continue
        if not DOMAIN_RE.match(item):
            raise StrategyError(f"«{item}» — не домен")
        result.append(item)
    return list(dict.fromkeys(result))


def base_argv(qnum: int) -> List[str]:
    return [NFQWS, f"--qnum={qnum}", f"--uid={ZAPRET_UID}:{ZAPRET_UID}", f"--fwmark={DESYNC_MARK:#x}",
            *(f"--lua-init=@{LUA_DIR}/{lib}" for lib in LUA_LIBS)]


def _profile(filters: Sequence[str], strategy: str, hosts: Sequence[str]) -> List[str]:
    if not strategy.strip():
        return []
    host_filter = [f"--hostlist-domains={','.join(hosts)}"] if hosts else []
    return ["--new", *filters, *host_filter, *tokens(strategy)]


def live_argv(settings: Dict, mask_wireguard: bool = False) -> List[str]:
    """Командная строка nfqws2: профили сайтов, затем общий профиль для остального."""
    parts: List[str] = ["--new", *MASK_PROFILE] if mask_wireguard else []
    for profile in settings.get("profiles", []):
        hosts = domains(profile.get("domains", ""))
        if not hosts:
            continue
        parts += _profile(["--filter-tcp=443", "--filter-l7=tls"], profile.get("tls", ""), hosts)
        parts += _profile(["--filter-udp=443", "--filter-l7=quic"], profile.get("quic", ""), hosts)
    parts += _profile(["--filter-tcp=443", "--filter-l7=tls"], settings.get("tls", ""), [])
    parts += _profile(["--filter-udp=443", "--filter-l7=quic"], settings.get("quic", ""), [])
    parts += _profile(["--filter-tcp=80", "--filter-l7=http"], HTTP_STRATEGY, [])
    # Первый --new не нужен: первый профиль начинается сразу после общих параметров.
    return base_argv(LIVE_QUEUE) + parts[1:]


def ruleset(table: str, mark: int, qnum: int, iface: str, extra: str = "") -> str:
    """Таблица nftables: помеченные пакеты к 80/443 — в очередь nfqws2."""
    return f"""table inet {table} {{
  chain post {{
    type filter hook postrouting priority mangle;
    meta mark {mark:#x} tcp dport {{ 80, 443 }} tcp flags & (syn | fin | rst) != 0 queue num {qnum} bypass
    meta mark {mark:#x} tcp dport {{ 80, 443 }} meta length > {MIN_TCP_DATA_LEN} queue num {qnum} bypass
    meta mark {mark:#x} udp dport 443 meta length >= {MIN_QUIC_INITIAL_LEN} queue num {qnum} bypass
    meta mark {mark:#x} udp dport != 443 meta length {WG_INITIATION_LEN} queue num {qnum} bypass
  }}
  chain pre {{
    type filter hook prerouting priority filter;
    iifname "{iface}" tcp sport {{ 80, 443 }} tcp flags & (syn | ack) == (syn | ack) {extra}queue num {qnum} bypass
  }}
  chain notrack_fakes {{
    type filter hook output priority -401;
    meta mark & {DESYNC_MARK:#x} != 0 notrack
  }}
}}
"""


def nft_apply(text: str) -> None:
    proc = subprocess.run(["nft", "-f", "-"], input=text, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"nftables: {proc.stderr.strip()[-300:]}")


def nft_replace(table: str, text: str) -> None:
    """Атомарно заменяет таблицу: старые правила не задваиваются при повторном применении."""
    nft_apply(f"table inet {table} {{}}\ndelete table inet {table}\n{text}")


def nft_remove(table: str) -> None:
    subprocess.run(["nft", "delete", "table", "inet", table], capture_output=True, check=False)


def dry_run(argv: List[str]) -> None:
    """Проверяет параметры nfqws2 без запуска перехвата."""
    proc = subprocess.run([*argv, "--dry-run"], capture_output=True, text=True, timeout=10, check=False)
    if proc.returncode != 0:
        lines = [line for line in (proc.stderr or proc.stdout).splitlines() if line.strip()]
        raise StrategyError("nfqws2 не принял стратегию: " + (lines[-1] if lines else f"код {proc.returncode}"))
