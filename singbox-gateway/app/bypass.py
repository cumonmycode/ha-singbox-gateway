"""Обходы блокировок в шлюзе: zapret и подбор стратегий, WARP, соединения в реальном времени.

Примесь к Gateway (service.py): пользуется его state, update, services, network, clash и log.
"""
import time
from typing import Any, Dict, List, Optional

from . import state as state_mod, warp, zapret
from .strategy_search import TEST_PORTS

Json = Dict[str, Any]

DEVICE_NAMES_TTL = 30


class BypassMixin:
    # --- zapret ---------------------------------------------------------------------------
    @staticmethod
    def _warp_masked(state: Json) -> bool:
        settings = state["warp"]
        return bool(settings.get("enabled") and settings.get("mask") and warp.configured(settings))

    def _zapret_argv(self) -> Optional[List[str]]:
        if not self.state["zapret"]["enabled"] or self.dev:
            return None
        return zapret.live_argv(self.state["zapret"], mask_wireguard=self._warp_masked(self.state))

    def _apply_zapret(self, warnings: List[str]) -> None:
        """Таблица nftables и nfqws2. Вызывается до запуска sing-box."""
        argv = self._zapret_argv()
        if argv is None:
            self._ensure_service("zapret", None)
            if not self.dev:
                zapret.nft_remove(zapret.LIVE_TABLE)
            return
        rules = zapret.ruleset(zapret.LIVE_TABLE, zapret.ZAPRET_MARK, zapret.LIVE_QUEUE, self.network.iface,
                               extra=f"tcp dport != {TEST_PORTS} ")
        try:
            zapret.nft_replace(zapret.LIVE_TABLE, rules)
        except RuntimeError as exc:
            warnings.append(f"zapret не включён: {exc}")
            self._ensure_service("zapret", None)
            return
        self._ensure_service("zapret", argv)

    def _stop_zapret(self) -> None:
        self.search.stop()
        if not self.dev:
            zapret.nft_remove(zapret.LIVE_TABLE)

    def zapret_view(self) -> Json:
        return {**self.state["zapret"], "defaults": {"tls": zapret.DEFAULT_TLS, "quic": zapret.DEFAULT_QUIC},
                "running": self.services["zapret"].running, "version": state_mod.version(self.state["zapret"])}

    def set_zapret(self, payload: Json) -> Json:
        settings = state_mod.validate_zapret(payload)
        if not self.dev:
            zapret.dry_run(zapret.live_argv(settings, mask_wireguard=self._warp_masked(self.state)))
        expected = payload.get("version")

        def mutate(s: Json) -> None:
            state_mod.check_version(s["zapret"], expected, "zapret")
            s["zapret"] = settings

        self.update(mutate)
        return self.zapret_view()

    # --- подбор стратегии --------------------------------------------------------------------
    def search_start(self, payload: Json) -> Json:
        if self.dev:
            raise ValueError("подбор работает только в Home Assistant")
        domains = zapret.domains(str(payload.get("domains") or ""))
        self.search.start(domains, self.network.iface, bool(payload.get("thorough")))
        return self.search.status()

    # --- WARP -------------------------------------------------------------------------------
    def warp_view(self) -> Json:
        return warp.public_view(self.state["warp"])

    def _store_warp(self, settings: Json) -> Json:
        self.update(lambda s: s.update(warp=settings))
        return self.warp_view()

    def set_warp(self, payload: Json) -> Json:
        switches = {key: payload[key] for key in ("enabled", "mask") if key in payload}
        return self._store_warp(warp.validate(switches, self.state["warp"]))

    def warp_register(self) -> Json:
        data = warp.register(self.sing_box)
        self.log.add("gateway", "WARP зарегистрирован")
        return self._store_warp(warp.validate({**data, "enabled": True}, self.state["warp"]))

    def warp_import(self, text: str) -> Json:
        data = warp.parse_conf(text)
        return self._store_warp(warp.validate({**data, "enabled": True}, self.state["warp"]))

    def warp_test(self) -> Json:
        if not (self.state["warp"].get("enabled") and warp.configured(self.state["warp"])):
            raise ValueError("WARP выключен")
        return {"delay": self.clash.delay("warp")}

    # --- соединения ------------------------------------------------------------------------
    def _device_names(self) -> Dict[str, str]:
        stamp, names = self._names_cache
        if time.time() - stamp > DEVICE_NAMES_TTL:
            names = {d["ip"]: d["name"] or d["hostname"] for d in self.devices_view()
                     if d.get("ip") and (d["name"] or d["hostname"])}
            self._names_cache = (time.time(), names)
        return names

    def connections_view(self) -> Json:
        snapshot = self.tracker.snapshot()
        if snapshot is None:
            raise ValueError("sing-box не отвечает")
        return snapshot

    def close_connection(self, conn_id: str) -> Json:
        if not conn_id or not self.tracker.close(conn_id):
            raise ValueError("соединение не закрыто")
        return {"closed": conn_id}
