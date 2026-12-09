"""Шлюз целиком: состояние, применение настроек, процессы, подписки, проверки."""
import copy
import ipaddress
import json
import os
import secrets
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from . import devices, failover, rules, state as state_mod, subscriptions
from .bypass import BypassMixin
from .clash import ClashClient
from .config_builder import BYEDPI_PORT, CLASH_API, DNS_PORT, BuildEnv, Network, build
from .connections import ConnectionTracker
from .failover import FailoverState
from .links import parse_links
from .processes import LogBuffer, Service
from .rulesets import CATALOG, RuleSets
from .strategy_search import StrategySearch

Json = Dict[str, Any]

CHECK_TIMEOUT = 20
DELAY_WORKERS = 8
BACKGROUND_TICK = 60
RULESET_REFRESH = 24 * 3600
API_READY_TIMEOUT = 5
STARTUP_LOG_TAIL = 30
MANUAL_ID = "manual"


class ApplyError(RuntimeError):
    """Новый конфиг не прошёл проверку sing-box."""


class Gateway(BypassMixin):
    def __init__(self, network: Network, data_dir: str, sing_box: str, dev: bool = False,
                 auto_redirect: bool = True) -> None:
        self.network = network
        self.auto_redirect = auto_redirect
        self.data_dir = data_dir
        self.sing_box = sing_box
        self.dev = dev
        self.log = LogBuffer()
        self.services = {name: Service(name, self.log) for name in ("sing-box", "byedpi", "zapret", "dnsmasq")}
        self._argv: Dict[str, Optional[List[str]]] = {}
        self.lock = threading.RLock()
        self.state_path = os.path.join(data_dir, "state.json")
        self.config_path = os.path.join(data_dir, "sing-box.json")
        self.lease_path = os.path.join(data_dir, "dnsmasq.leases")
        self.state = state_mod.load(self.state_path)
        self.rulesets = RuleSets(os.path.join(data_dir, "rulesets"), sing_box)
        self.clash = ClashClient(CLASH_API, self._secret())
        self.warnings: List[str] = []
        self.last_apply: Optional[float] = None
        self.last_error: Optional[str] = None
        self.delays: Dict[str, Optional[int]] = {}
        self._rulesets_checked = time.time()
        self.search = StrategySearch(self.log.add)
        self.tracker = ConnectionTracker(self.clash, self._device_names)
        self._names_cache: tuple = (0.0, {})
        self.failover = FailoverState()

    # --- служебное -------------------------------------------------------------
    def _secret(self) -> str:
        path = os.path.join(self.data_dir, "clash_secret")
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(secrets.token_hex(16))
        with open(path, encoding="utf-8") as handle:
            return handle.read().strip()

    def _env(self) -> BuildEnv:
        return BuildEnv(self.network, self.rulesets, self.data_dir, self.clash.secret, self.dev,
                        self.auto_redirect)

    def update(self, mutate: Callable[[Json], None], apply: bool = True) -> Json:
        """Меняет копию состояния, сохраняет и (по умолчанию) применяет."""
        with self.lock:
            draft = copy.deepcopy(self.state)
            mutate(draft)
            previous = self.state
            self.state = draft
            if apply:
                try:
                    self.apply()
                except ApplyError:
                    self.state = previous
                    raise
            state_mod.save(self.state_path, self.state)
            return self.state

    # --- применение ---------------------------------------------------------------
    def _check_config(self, config: Json) -> None:
        tmp = self.config_path + ".new"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(config, handle, ensure_ascii=False, indent=2)
        result = subprocess.run([self.sing_box, "check", "-c", tmp], capture_output=True,
                                text=True, timeout=CHECK_TIMEOUT, check=False)
        if result.returncode != 0:
            os.remove(tmp)
            raise ApplyError((result.stderr or result.stdout).strip()[-500:])
        os.replace(tmp, self.config_path)

    def _ensure_service(self, name: str, argv: Optional[List[str]], force: bool = False) -> None:
        service = self.services[name]
        if argv is None:
            service.stop()
        elif force or argv != self._argv.get(name) or not service.status()["enabled"]:
            service.start(argv)
        self._argv[name] = argv

    def _byedpi_argv(self) -> Optional[List[str]]:
        if not self.state["byedpi"]["enabled"] or self.dev:
            return None
        return ["su-exec", "byedpi", "ciadpi", "--ip", "127.0.0.1", "--port", str(BYEDPI_PORT),
                *self.state["byedpi"]["args"].split()]

    def _dnsmasq_argv(self) -> Optional[List[str]]:
        network = self.state["network"]
        if not network["dhcp_enabled"] or self.dev:
            return None
        argv = ["dnsmasq", "--keep-in-foreground", "--port=0", f"--interface={self.network.iface}",
                "--bind-interfaces", f"--dhcp-range={network['dhcp_start']},{network['dhcp_end']},12h",
                f"--dhcp-option=option:router,{self.network.ip}",
                f"--dhcp-option=option:dns-server,{self.network.ip}",
                f"--dhcp-leasefile={self.lease_path}", "--dhcp-authoritative",
                # Ответы — широковещательно: адресный ответ на ещё не выданный IP домашние
                # роутеры (проверено на Huawei) не пропускают к Wi-Fi-клиентам.
                "--dhcp-broadcast",
                # В контейнере нет syslog: журнал выдачи адресов — в общий журнал шлюза.
                "--log-facility=-"]
        for mac, device in sorted(self.state["devices"].items()):
            if device.get("ip"):
                argv.append(f"--dhcp-host={mac},{device['ip']}")
        return argv

    def apply(self) -> None:
        with self.lock:
            list_errors = self.rulesets.ensure(self.state["routing"]["lists"])
            config, warnings = build(self.state, self._env())
            warnings = list_errors + warnings
            try:
                self._check_config(config)
            except ApplyError as exc:
                self.last_error = str(exc)
                self.log.add("gateway", f"конфиг отклонён: {exc}")
                raise
            self._ensure_service("byedpi", self._byedpi_argv())
            self._apply_zapret(warnings)
            self._ensure_service("dnsmasq", self._dnsmasq_argv())
            self._ensure_service("sing-box", [self.sing_box, "run", "-c", self.config_path], force=True)
            if not self._wait_api():
                warnings.append(self._startup_problem())
            elif self.failover.active:
                # Новый sing-box стартует с выбранным сервером, а VPN всё ещё не отвечает.
                self.clash.select(failover.DIRECT)
            self.warnings = warnings
            self.last_error = None
            self.last_apply = time.time()
            self.log.add("gateway", "настройки применены")

    def _wait_api(self) -> bool:
        """Ждёт, пока sing-box поднимет Clash API, чтобы сразу работали выбор сервера и статус."""
        deadline = time.time() + API_READY_TIMEOUT
        while time.time() < deadline:
            if self.clash.traffic() is not None:
                return True
            time.sleep(0.2)
        self.log.add("gateway", "sing-box не ответил вовремя — проверьте журнал")
        return False

    def _startup_problem(self) -> str:
        """Понятное объяснение, почему sing-box не запустился, по последним строкам журнала."""
        recent = [entry["line"] for entry in self.log.since(0)[-STARTUP_LOG_TAIL:] if entry["source"] == "sing-box"]
        if any("address already in use" in line and f":{DNS_PORT}" in line for line in recent):
            return (f"порт {DNS_PORT} на {self.network.ip} занят другой программой — обычно это дополнение "
                    "AdGuard Home или Pi-hole. Остановите его или отключите в нём DNS на этом адресе")
        if any("address already in use" in line for line in recent):
            return "sing-box не запустился: нужный ему порт занят другой программой (подробности в журнале)"
        return "sing-box не запустился — подробности на вкладке «Журнал»"

    def shutdown(self) -> None:
        for service in self.services.values():
            service.stop()
        self._stop_zapret()

    # --- подписки и серверы -----------------------------------------------------------
    @staticmethod
    def _store_fetch(sub: Json, fetched: Json) -> None:
        sub.update(servers=fetched["servers"], errors=fetched["errors"], userinfo=fetched["userinfo"],
                   updated_at=time.time(), error=None)
        if not sub.get("name") and fetched["title"]:
            sub["name"] = fetched["title"]

    def add_subscription(self, name: str, url: str) -> Json:
        fetched = subscriptions.fetch(url.strip())
        sub = {"id": secrets.token_hex(4), "kind": "url", "name": name.strip()[:64], "url": url.strip()}
        self._store_fetch(sub, fetched)
        sub["name"] = sub["name"] or "Подписка"
        return self.update(lambda s: s["subscriptions"].append(sub))

    def refresh_subscription(self, sub_id: str) -> Json:
        sub = self._find_sub(sub_id)
        try:
            fetched = subscriptions.fetch(sub["url"])
        except subscriptions.SubscriptionError as exc:
            self.update(lambda s: self._find_sub(sub_id, s).update(error=str(exc)), apply=False)
            raise
        return self.update(lambda s: self._store_fetch(self._find_sub(sub_id, s), fetched))

    def remove_subscription(self, sub_id: str) -> Json:
        self._find_sub(sub_id)
        return self.update(lambda s: s.update(subscriptions=[x for x in s["subscriptions"] if x["id"] != sub_id]))

    def set_manual(self, text: str) -> List[str]:
        servers, errors = parse_links(text)

        def mutate(s: Json) -> None:
            others = [x for x in s["subscriptions"] if x["id"] != MANUAL_ID]
            manual = [{"id": MANUAL_ID, "kind": "manual", "name": "Мои серверы", "links": text.strip(),
                       "servers": servers, "errors": errors, "updated_at": time.time(), "error": None}]
            s["subscriptions"] = (manual if text.strip() else []) + others

        self.update(mutate)
        return errors

    def _find_sub(self, sub_id: str, state: Optional[Json] = None) -> Json:
        for sub in (state or self.state)["subscriptions"]:
            if sub["id"] == sub_id:
                return sub
        raise KeyError("подписка не найдена")

    def select(self, tag: str) -> None:
        tags = {server["tag"] for _, server in state_mod.all_servers(self.state)}
        if tag != "auto" and tag not in tags:
            raise ValueError("сервер не найден")
        self.clash.select(tag)
        with self.lock:
            self.failover = FailoverState()  # ручной выбор отменяет резерв; проверка решит заново
        self.update(lambda s: s.update(selected=tag), apply=False)

    def test_delays(self) -> Dict[str, Optional[int]]:
        tags = [server["tag"] for _, server in state_mod.all_servers(self.state)]
        with ThreadPoolExecutor(max_workers=DELAY_WORKERS) as pool:
            results = dict(zip(tags, pool.map(self.clash.delay, tags)))
        self.delays = {**self.delays, **results}
        return results

    def servers_view(self) -> Json:
        tagged = state_mod.all_servers(self.state)
        selector = self.clash.selector("proxy") or {}
        auto = self.clash.selector("auto") or {}
        groups = []
        for sub in self.state["subscriptions"]:
            servers = [{"tag": srv["tag"], "type": srv.get("type"), "server": srv.get("server"),
                        "port": srv.get("server_port"), "delay": self.delays.get(srv["tag"])}
                       for sub_id, srv in tagged if sub_id == sub["id"]]
            groups.append({**{k: v for k, v in sub.items() if k != "servers"}, "servers": servers})
        return {"groups": groups, "selected": self.state["selected"],
                "active": selector.get("now"), "auto_now": auto.get("now")}

    # --- обзор, проверки -----------------------------------------------------------------
    def status(self) -> Json:
        return {
            "network": {"iface": self.network.iface, "ip": self.network.ip,
                        "subnet": self.network.subnet, "gateway": self.network.gateway},
            "services": {name: service.status() for name, service in self.services.items()},
            "traffic": self.clash.traffic(),
            "selected": self.state["selected"],
            "active": (self.clash.selector("proxy") or {}).get("now"),
            "auto_now": (self.clash.selector("auto") or {}).get("now"),
            "servers": len(state_mod.all_servers(self.state)),
            "subscriptions": len(self.state["subscriptions"]),
            "warnings": self.warnings, "last_apply": self.last_apply, "last_error": self.last_error,
            "fallback": {"enabled": bool(self.state.get("vpn_fallback")), "active": self.failover.active,
                         "since": self.failover.since},
            "dev": self.dev,
        }

    def devices_view(self) -> List[Json]:
        return devices.discover(self.network.iface, self.lease_path, self.state["devices"],
                                [self.network.ip, self.network.gateway])

    def check(self, target: str) -> Json:
        host = target.strip().lower()
        if "://" in host:
            host = host.split("://", 1)[1]
        host = host.split("/", 1)[0].split(":", 1)[0]
        if not host:
            raise ValueError("введите адрес сайта")
        try:
            if ipaddress.ip_address(host).is_private:
                return {"host": host, "route": "direct", "reason": "адрес локальной сети"}
        except ValueError:
            pass
        routing = self.state["routing"]
        for group in ("block", "direct", "byedpi", "zapret", "warp", "proxy"):
            fields, _ = rules.classify(routing["custom"].get(group, ""))
            if rules.matches_custom(fields, host):
                return {"host": host, "route": group, "reason": "ваш список"}
            names = [n for n, g in routing["lists"].items() if g == group]
            matched = self.rulesets.match(host, names)
            if matched:
                return {"host": host, "route": group, "reason": "список «" + CATALOG[matched[0]][0] + "»"}
        return {"host": host, "route": routing["final"], "reason": "правило по умолчанию"}

    def byedpi_test(self) -> List[Json]:
        if not self.services["byedpi"].running:
            raise ValueError("ByeDPI не запущен")
        results = []
        for url in ("https://www.youtube.com/", "https://i.ytimg.com/generate_204"):
            proc = subprocess.run(
                ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code} %{time_total}", "--max-time", "10",
                 "--socks5-hostname", f"127.0.0.1:{BYEDPI_PORT}", url],
                capture_output=True, text=True, timeout=15, check=False)
            code, _, seconds = proc.stdout.partition(" ")
            ok = code.isdigit() and 200 <= int(code) < 400
            results.append({"url": url, "ok": ok, "code": code,
                            "ms": int(float(seconds) * 1000) if seconds else None})
        return results

    # --- фон --------------------------------------------------------------------------
    def background(self) -> None:
        """Обновляет подписки по расписанию и списки раз в сутки."""
        while True:
            time.sleep(BACKGROUND_TICK)
            period = max(1, int(self.state.get("refresh_hours") or 12)) * 3600
            for sub in list(self.state["subscriptions"]):
                if sub["kind"] == "url" and time.time() - (sub.get("updated_at") or 0) > period:
                    try:
                        self.refresh_subscription(sub["id"])
                        self.log.add("gateway", f"подписка «{sub['name']}» обновлена")
                    except (subscriptions.SubscriptionError, ApplyError, KeyError) as exc:
                        self.log.add("gateway", f"подписка «{sub['name']}»: {exc}")
            if time.time() - self._rulesets_checked > RULESET_REFRESH:
                self._rulesets_checked = time.time()
                for error in self.rulesets.ensure(self.state["routing"]["lists"], force=True):
                    self.log.add("gateway", error)

    # --- резерв VPN -------------------------------------------------------------------
    def watch_vpn(self) -> None:
        """Каждые полминуты проверяет VPN и при отказе пускает VPN-списки напрямую."""
        while True:
            time.sleep(failover.CHECK_INTERVAL)
            try:
                self.failover_tick()
            except Exception as exc:  # noqa: BLE001 — поток не должен умирать от разовой ошибки
                self.log.add("gateway", f"проверка VPN: {exc}")

    def _vpn_healthy(self) -> Optional[bool]:
        """True/False — отвечает ли VPN; None — проверять нечего (нет серверов или sing-box не готов)."""
        if not state_mod.all_servers(self.state) or self.clash.traffic() is None:
            return None
        results = self.test_delays()
        selected = self.state["selected"]
        if selected in results:
            return bool(results[selected])
        return any(results.values())

    def failover_tick(self) -> None:
        if not self.state.get("vpn_fallback"):
            if self.failover.active:
                self._restore_vpn("резерв выключен в настройках")
            return
        healthy = self._vpn_healthy()
        if healthy is None:
            return
        with self.lock:
            self.failover, action = failover.step(self.failover, healthy, time.time())
            if action == failover.FALLBACK:
                self.clash.select(failover.DIRECT)
                self.log.add("gateway", "VPN не отвечает: сайты из VPN-списков временно идут напрямую")
            elif action == failover.RESTORE:
                self._restore_vpn("VPN снова отвечает")

    def _restore_vpn(self, reason: str) -> None:
        with self.lock:
            self.failover = FailoverState()
            self.clash.select(self.state["selected"])
            self.log.add("gateway", f"{reason}: VPN-списки снова идут через VPN")
