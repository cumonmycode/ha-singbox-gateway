"""Подбор стратегии zapret2 без остановки шлюза.

Проверочные запросы curl идут от отдельного пользователя TEST_UID: правило ip rule
выводит его трафик мимо TUN sing-box, nftables метит его TEST_MARK и отправляет в
очередь TEST_QUEUE, где работает nfqws2 с проверяемой стратегией. Ответы ловятся по
локальным портам TEST_PORTS, поэтому работающий шлюз и живой zapret не затрагиваются.
Варианты стратегий повторяют порядок blockcheck2 из zapret2.
"""
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import zapret

Json = Dict[str, Any]

TEST_UID = 1082
TEST_MARK = 0x1002
TEST_QUEUE = 201
TEST_TABLE = "sbg_zsearch"
TEST_PORTS = "40000-40999"
RULE_PRIORITY = 8990
CURL_TIMEOUT = 4
NFQWS_START_DELAY = 0.4
QUICK_FOUND = 3
MAX_DOMAINS = 5

P = "--payload=tls_client_hello"
SPLITS = ("2", "1", "sniext+1", "sniext+4", "host+1", "midsld", "1,midsld", "1,midsld,1220")
FOOLINGS = ("tcp_md5", "badsum", "tcp_seq=-3000", "tcp_seq=1000000", "tcp_ack=-66000:tcp_ts_up", "tcp_ts=-1000")
TTLS = ("ip_ttl=3", "ip_ttl=4", "ip_ttl=5", "ip_ttl=6", "ip_ttl=8", "ip_autottl=-1,3-20", "ip_autottl=-2,3-20")
FAKE = "fake:blob=fake_default_tls"


def candidates() -> List[Tuple[str, str]]:
    """(название, стратегия) в порядке от простых к сложным."""
    result: List[Tuple[str, str]] = []

    def add(name: str, *desync: str, pre: str = "") -> None:
        result.append((name, " ".join(filter(None, [pre, P, *(f"--lua-desync={d}" for d in desync)]))))

    for func in ("multisplit", "multidisorder"):
        for pos in SPLITS:
            add(f"{func} {pos}", f"{func}:pos={pos}")
    for fool in ("tcp_md5", "badsum", "tcp_seq=-3000", "ip_autottl=-2,3-20", "ip_ttl=4"):
        for split in ("multisplit:pos=1", "multidisorder:pos=1,midsld", "multisplit:pos=sniext+1",
                      "multidisorder:pos=midsld"):
            add(f"fake {fool} + {split}", f"{FAKE}:{fool}", split)
    for func in ("fakedsplit", "fakeddisorder"):
        for pos in ("1", "midsld", "sniext+1"):
            for fool in ("tcp_md5", "badsum", "tcp_seq=-3000", "ip_autottl=-2,3-20"):
                add(f"{func} {pos} {fool}", f"{func}:pos={pos}:{fool}")
    for disorder in ("", "disorder_after:"):
        for fool in ("tcp_md5", "badsum", "tcp_seq=-3000"):
            add(f"hostfakesplit {disorder}{fool}", f"hostfakesplit:{disorder}{fool}")
            add(f"hostfakesplit midsld {disorder}{fool}", f"hostfakesplit:{disorder}midhost=midsld:{fool}")
    for split in ("10", "10,midsld", "10,sniext+1"):
        add(f"seqovl multisplit {split}", f"multisplit:pos={split}:seqovl=1")
    for pos, ovl in (("2", "1"), ("midsld", "midsld-1"), ("sniext+1", "sniext")):
        add(f"seqovl multidisorder {pos}", f"multidisorder:pos={pos}:seqovl={ovl}")
    add("tcpseg seqovl + drop", "tcpseg:pos=0,-1:seqovl=1", "drop")
    for fool in (*FOOLINGS, *TTLS):
        add(f"fake {fool}", f"{FAKE}:{fool}")
        add(f"fake tls_mod {fool}", f"{FAKE}:{fool}:tls_mod=rnd,dupsid,padencap")
    add("syndata", "syndata")
    add("syndata tls rndsni", "syndata:blob=fake_default_tls:tls_mod=rnd,dupsid,rndsni")
    add("syndata + multisplit", "syndata", "multisplit:pos=1,midsld")
    for repeats in ("20", "100"):
        add(f"tcpseg x{repeats}", f"tcpseg:pos=0,midsld:ip_id=rnd:repeats={repeats}")
    for split in ("multisplit:pos=1", "multidisorder:pos=1,midsld"):
        add(f"wssize + {split}", split, pre="--lua-desync=wssize:wsize=1:scale=6")
    return result


def _search_rules(iface: str) -> str:
    rules = zapret.ruleset(TEST_TABLE, TEST_MARK, TEST_QUEUE, iface, extra=f"tcp dport {TEST_PORTS} ")
    marking = f"""table inet {TEST_TABLE} {{
  chain mark_test {{
    type filter hook output priority mangle;
    meta skuid {TEST_UID} meta mark set {TEST_MARK:#x}
  }}
}}
"""
    return rules + marking


def probe(domain: str) -> Json:
    """Один запрос HTTPS от тестового пользователя. ok — TLS прошёл и пришёл ответ."""
    proc = subprocess.run(
        ["su-exec", f"{TEST_UID}:{TEST_UID}", "curl", "-s", "-o", "/dev/null", "--max-time", str(CURL_TIMEOUT),
         "--local-port", TEST_PORTS, "-w", "%{http_code} %{time_connect} %{time_appconnect}",
         f"https://{domain}/"],
        capture_output=True, text=True, timeout=CURL_TIMEOUT + 5, check=False)
    code, connect, tls = (proc.stdout.split() + ["0", "0", "0"])[:3]
    return {"ok": proc.returncode == 0, "exit": proc.returncode, "code": code,
            "tcp": float(connect) > 0, "ms": int(float(tls) * 1000)}


def classify(result: Json) -> str:
    """Почему сайт не открывается напрямую: ok, dpi (рвётся TLS), ip (нет TCP), dns."""
    if result["ok"]:
        return "ok"
    if result["exit"] == 6:
        return "dns"
    return "dpi" if result["tcp"] else "ip"


class StrategySearch:
    """Подбор в фоновом потоке; состояние читает панель через status()."""

    def __init__(self, log: Callable[[str, str], None]) -> None:
        self._log = log
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None
        self._state: Json = {"running": False}

    def status(self) -> Json:
        with self._lock:
            return {**self._state, "results": list(self._state.get("results", []))}

    def _update(self, **changes: Any) -> None:
        with self._lock:
            self._state.update(changes)

    def start(self, domains: List[str], iface: str, thorough: bool) -> None:
        if self._thread and self._thread.is_alive():
            raise ValueError("подбор уже идёт")
        if not domains:
            raise ValueError("укажите хотя бы один сайт")
        domains = domains[:MAX_DOMAINS]
        self._stop.clear()
        total = len(candidates())
        self._state = {"running": True, "domains": domains, "thorough": thorough, "total": total, "done": 0,
                       "current": "проверка без обхода", "baseline": {}, "results": [], "error": None,
                       "started_at": time.time(), "finished_at": None}
        self._thread = threading.Thread(target=self._run, args=(domains, iface, thorough),
                                        name="strategy-search", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self, domains: List[str], iface: str, thorough: bool) -> None:
        self._log("zapret", f"подбор стратегии для {', '.join(domains)}")
        try:
            self._setup(iface)
            blocked = self._baseline(domains)
            if blocked:
                self._try_all(blocked, thorough)
            else:
                self._update(current="все сайты открываются без обхода")
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            self._update(error=str(exc))
            self._log("zapret", f"подбор прерван: {exc}")
        finally:
            self._kill()
            self._teardown()
            found = len(self._state["results"])
            self._update(running=False, finished_at=time.time(), current=None)
            self._log("zapret", f"подбор завершён: найдено стратегий — {found}")

    def _setup(self, iface: str) -> None:
        self._teardown()
        subprocess.run(["ip", "rule", "add", "uidrange", f"{TEST_UID}-{TEST_UID}", "lookup", "main",
                        "priority", str(RULE_PRIORITY)], capture_output=True, check=True)
        zapret.nft_apply(_search_rules(iface))

    @staticmethod
    def _teardown() -> None:
        zapret.nft_remove(TEST_TABLE)
        while subprocess.run(["ip", "rule", "del", "priority", str(RULE_PRIORITY)],
                             capture_output=True, check=False).returncode == 0:
            pass

    def _baseline(self, domains: List[str]) -> List[str]:
        baseline = {d: classify(probe(d)) for d in domains}
        self._update(baseline=baseline)
        for domain, verdict in baseline.items():
            self._log("zapret", f"без обхода {domain}: {verdict}")
        return [d for d, verdict in baseline.items() if verdict == "dpi"]

    def _try_all(self, blocked: List[str], thorough: bool) -> None:
        for index, (name, strategy) in enumerate(candidates()):
            if self._stop.is_set():
                break
            self._update(current=name, done=index)
            outcome = self._try(strategy, blocked)
            if outcome is not None:
                with self._lock:
                    self._state["results"].append({"name": name, "strategy": strategy, **outcome})
                self._log("zapret", f"работает: {name} ({outcome['passed']}/{len(blocked)})")
                full = [r for r in self._state["results"] if r["passed"] == len(blocked)]
                if not thorough and len(full) >= QUICK_FOUND:
                    break
        self._update(done=self._state["total"] if not self._stop.is_set() else self._state["done"])

    def _try(self, strategy: str, blocked: List[str]) -> Optional[Json]:
        argv = zapret.base_argv(TEST_QUEUE) + ["--filter-tcp=443", "--filter-l7=tls", *zapret.tokens(strategy)]
        self._proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(NFQWS_START_DELAY)
            if self._proc.poll() is not None:
                return None
            results = [probe(d) for d in blocked]
        finally:
            self._kill()
        passed = [r for r in results if r["ok"]]
        if not passed:
            return None
        return {"passed": len(passed), "ms": int(sum(r["ms"] for r in passed) / len(passed)),
                "sites": [d for d, r in zip(blocked, results) if r["ok"]]}

    def _kill(self) -> None:
        proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def main() -> None:
    """Запуск из командной строки для проверки: python3 -m app.strategy_search IFACE домен..."""
    import sys
    search = StrategySearch(lambda source, line: print(f"[{source}] {line}", flush=True))
    search.start([d for d in sys.argv[2:] if not d.startswith("--")], sys.argv[1], thorough="--all" in sys.argv)
    while search.status()["running"]:
        time.sleep(1)
    for result in search.status()["results"]:
        print(result["passed"], result["ms"], "ms", result["name"], "::", result["strategy"])


if __name__ == "__main__":
    main()
