"""Точка входа: python3 -m app. Параметры сети приходят из run.sh через переменные окружения."""
import os
import signal
import sys
import threading
from typing import Any

from .config_builder import Network
from .server import serve
from .service import ApplyError, Gateway


def main() -> int:
    dev = os.environ.get("GATEWAY_DEV") == "1"
    network = Network(
        iface=os.environ.get("GATEWAY_IFACE", "eth0"),
        addr=os.environ.get("GATEWAY_ADDR", "192.168.3.10/24"),
        gateway=os.environ.get("GATEWAY_ROUTER", "192.168.3.1"),
    )
    data_dir = os.environ.get("DATA_DIR", "/data")
    auto_redirect = os.environ.get("GATEWAY_AUTO_REDIRECT", "1") != "0"
    gateway = Gateway(network, data_dir, os.environ.get("SING_BOX", "sing-box"), dev=dev,
                      auto_redirect=auto_redirect)
    gateway.log.add("gateway", f"запуск: {network.iface} {network.addr}, роутер {network.gateway}")
    if not auto_redirect and not dev:
        gateway.log.add("gateway", "ядро без ct mark в nftables: TUN работает через маршруты, без auto_redirect")
    try:
        gateway.apply()
    except ApplyError as exc:
        gateway.log.add("gateway", f"настройки не применены, исправьте их в панели: {exc}")

    threading.Thread(target=gateway.background, name="background", daemon=True).start()
    threading.Thread(target=gateway.watch_vpn, name="vpn-failover", daemon=True).start()
    server = serve(gateway, int(os.environ.get("PORT", "8099")), dev)

    def stop(*_: Any) -> None:
        gateway.log.add("gateway", "остановка")
        gateway.shutdown()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
