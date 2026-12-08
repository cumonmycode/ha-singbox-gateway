"""Защита от перезаписи: сохранение из устаревшей вкладки панели отклоняется."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "singbox-gateway"))
from app import state as state_mod  # noqa: E402
from app.config_builder import Network  # noqa: E402
from app.server import build_routes, serve  # noqa: E402
from app.service import Gateway  # noqa: E402


def make_gateway(tmp):
    gw = Gateway(Network("eth0", "192.168.3.10/24", "192.168.3.1"), tmp, "sing-box", dev=True)
    gw.apply = lambda: None  # sing-box в тестах не запускаем
    return gw


class VersionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gw = make_gateway(self.tmp.name)
        self.routes = build_routes(self.gw)

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, method, path, body=None):
        return self.routes[(method, path)](body or {}, {}, "")

    def test_version_depends_on_content_only(self):
        self.assertEqual(state_mod.version({"a": 1, "b": [2]}), state_mod.version({"b": [2], "a": 1}))
        self.assertNotEqual(state_mod.version({"a": 1}), state_mod.version({"a": 2}))

    def test_routing_stale_tab_is_rejected_and_state_kept(self):
        tab_a = self.call("GET", "routing")
        tab_b = self.call("GET", "routing")
        saved = self.call("PUT", "routing", {"final": "direct", "lists": {"google": "proxy"}, "custom": {},
                                             "version": tab_a["version"]})
        self.assertNotEqual(saved["version"], tab_a["version"])
        with self.assertRaises(state_mod.Conflict):
            self.call("PUT", "routing", {"final": "proxy", "lists": {}, "custom": {}, "version": tab_b["version"]})
        self.assertEqual(self.gw.state["routing"]["lists"], {"google": "proxy"})
        self.call("PUT", "routing", {"final": "proxy", "lists": {}, "custom": {}, "version": saved["version"]})
        self.assertEqual(self.gw.state["routing"]["final"], "proxy")

    def test_request_without_version_still_saves(self):
        self.call("PUT", "routing", {"final": "proxy", "lists": {}, "custom": {}})
        self.assertEqual(self.gw.state["routing"]["final"], "proxy")

    def test_settings_check_only_the_parts_being_saved(self):
        stale = self.call("GET", "settings")["versions"]
        self.call("PUT", "settings", {"refresh_hours": 6, "versions": stale})
        # Другая вкладка сохраняет ByeDPI: refresh_hours она не трогает, конфликта нет.
        self.call("PUT", "settings", {"byedpi": {"enabled": False, "args": ""}, "versions": stale})
        with self.assertRaises(state_mod.Conflict):
            self.call("PUT", "settings", {"refresh_hours": 24, "versions": stale})
        self.assertEqual(self.gw.state["refresh_hours"], 6)

    def test_devices_and_zapret_are_protected(self):
        devices = self.call("GET", "devices")["version"]
        body = {"devices": {"aa:bb:cc:dd:ee:ff": {"name": "ТВ", "mode": "proxy", "ip": ""}}}
        self.call("PUT", "devices", {**body, "version": devices})
        with self.assertRaises(state_mod.Conflict):
            self.call("PUT", "devices", {"devices": {}, "version": devices})
        zapret = self.call("GET", "zapret")
        fields = {k: zapret[k] for k in ("enabled", "tls", "quic", "profiles")}
        self.call("PUT", "zapret", {**fields, "tls": "", "version": zapret["version"]})
        with self.assertRaises(state_mod.Conflict):
            self.call("PUT", "zapret", {**fields, "version": zapret["version"]})


class ConflictHttpTest(unittest.TestCase):
    def test_conflict_is_http_409_with_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            gw = make_gateway(tmp)
            server = serve(gw, 0, dev=True)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f"http://127.0.0.1:{server.server_address[1]}/api/routing"
                body = json.dumps({"final": "direct", "lists": {}, "custom": {}, "version": "stale"}).encode()
                request = urllib.request.Request(url, data=body, method="PUT", headers={"Content-Type": "application/json"})
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(caught.exception.code, 409)
                answer = json.loads(caught.exception.read())
                self.assertFalse(answer["ok"])
                self.assertIn("Обновите страницу", answer["error"])
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
