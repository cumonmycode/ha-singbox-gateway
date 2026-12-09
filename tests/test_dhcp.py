"""Аргументы запуска DHCP-сервера (dnsmasq). Запуск: python3 -m unittest discover tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "singbox-gateway"))
from app.config_builder import Network  # noqa: E402
from app.service import Gateway  # noqa: E402


class DnsmasqArgvTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gw = Gateway(Network("eth0", "192.168.3.10/24", "192.168.3.1"), self.tmp.name, "sing-box", dev=True)
        self.gw.dev = False
        self.gw.state["network"].update(dhcp_enabled=True, dhcp_start="192.168.3.100", dhcp_end="192.168.3.199")

    def tearDown(self):
        self.tmp.cleanup()

    def test_disabled_dhcp_starts_nothing(self):
        self.gw.state["network"]["dhcp_enabled"] = False
        self.assertIsNone(self.gw._dnsmasq_argv())

    def test_log_goes_to_gateway_journal_not_missing_syslog(self):
        # В контейнере нет syslog: без этого флага журнал выдачи адресов терялся целиком.
        argv = self.gw._dnsmasq_argv()
        self.assertIn("--log-facility=-", argv)
        # Подробный разбор опций каждой выдачи вытеснял бы остальной журнал.
        self.assertNotIn("--log-dhcp", argv)

    def test_replies_are_broadcast_so_wifi_clients_without_address_get_them(self):
        # Адресный ответ на ещё не выданный IP роутер не пропускает к Wi-Fi-клиентам:
        # в журнале шли DISCOVER → OFFER по кругу, а REQUEST так и не приходил.
        self.assertIn("--dhcp-broadcast", self.gw._dnsmasq_argv())

    def test_gateway_is_announced_as_router_and_dns(self):
        argv = self.gw._dnsmasq_argv()
        self.assertIn("--dhcp-option=option:router,192.168.3.10", argv)
        self.assertIn("--dhcp-option=option:dns-server,192.168.3.10", argv)
        self.assertIn("--dhcp-range=192.168.3.100,192.168.3.199,12h", argv)


if __name__ == "__main__":
    unittest.main()
