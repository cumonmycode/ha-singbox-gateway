"""Разбор ссылок и подписок. Запуск: python3 -m unittest discover tests"""
import base64
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "singbox-gateway"))
from app import links, subscriptions  # noqa: E402

UUID = "11111111-2222-3333-4444-555555555555"
REALITY = (f"vless://{UUID}@vpn.example.com:443?type=tcp&security=reality&pbk=PUBKEY&sid=ab12"
           "&sni=www.microsoft.com&fp=chrome&flow=xtls-rprx-vision#My%20Server")
WS_TLS = f"vless://{UUID}@ws.example.com:8443?type=ws&security=tls&path=%2Fws&host=cdn.example.com&sni=cdn.example.com#ws"
HY2 = "hysteria2://p%40ss@hy.example.com:443/?sni=hy.example.com&insecure=1&obfs=salamander&obfs-password=x#HY"


class VlessTest(unittest.TestCase):
    def test_reality_link_becomes_vless_outbound_with_reality(self):
        out = links.parse_link(REALITY)
        self.assertEqual(out["type"], "vless")
        self.assertEqual(out["tag"], "My Server")
        self.assertEqual(out["flow"], "xtls-rprx-vision")
        self.assertEqual(out["tls"]["reality"], {"enabled": True, "public_key": "PUBKEY", "short_id": "ab12"})
        self.assertEqual(out["tls"]["utls"]["fingerprint"], "chrome")

    def test_websocket_transport_keeps_path_and_host(self):
        out = links.parse_link(WS_TLS)
        self.assertEqual(out["transport"], {"type": "ws", "path": "/ws", "headers": {"Host": "cdn.example.com"}})
        self.assertEqual(out["server_port"], 8443)

    def test_reality_without_public_key_is_rejected(self):
        with self.assertRaises(links.LinkError):
            links.parse_link(REALITY.replace("pbk=PUBKEY&", ""))

    def test_xhttp_is_rejected_with_clear_message(self):
        with self.assertRaisesRegex(links.LinkError, "xhttp"):
            links.parse_link(REALITY.replace("type=tcp", "type=xhttp"))


class OtherProtocolsTest(unittest.TestCase):
    def test_hysteria2_password_obfs_and_insecure(self):
        out = links.parse_link(HY2)
        self.assertEqual(out["password"], "p@ss")
        self.assertEqual(out["obfs"], {"type": "salamander", "password": "x"})
        self.assertTrue(out["tls"]["insecure"])

    def test_hysteria2_port_hopping_single_ports_become_ranges(self):
        out = links.parse_link(HY2.replace("#HY", "&mport=443,20000-30000#HY"))
        self.assertEqual(out["server_ports"], ["443:443", "20000:30000"])

    def test_double_encoded_name_is_fully_decoded(self):
        out = links.parse_link(HY2.replace("#HY", "#%25F0%259F%25A4%2596%2520Claude%2520%25C2%25B7%2520Hysteria%25202"))
        self.assertEqual(out["tag"], "🤖 Claude · Hysteria 2")

    def test_name_with_literal_percent_is_kept(self):
        self.assertEqual(links.display_name("Скидка 100%"), "Скидка 100%")

    def test_hy2_scheme_is_alias(self):
        self.assertEqual(links.parse_link(HY2.replace("hysteria2://", "hy2://"))["type"], "hysteria2")

    def test_trojan_defaults_to_tls(self):
        out = links.parse_link("trojan://pw@t.example.com:443?type=ws&path=%2Fws#T")
        self.assertTrue(out["tls"]["enabled"])
        self.assertEqual(out["password"], "pw")

    def test_shadowsocks_sip002(self):
        userinfo = base64.urlsafe_b64encode(b"aes-128-gcm:pass").decode().rstrip("=")
        out = links.parse_link(f"ss://{userinfo}@1.2.3.4:8388#SS")
        self.assertEqual((out["method"], out["password"], out["server_port"]), ("aes-128-gcm", "pass", 8388))

    def test_vmess_base64_json(self):
        body = {"v": "2", "ps": "VM", "add": "vm.example.com", "port": "443", "id": UUID, "aid": "0",
                "net": "ws", "path": "/v", "host": "vm.example.com", "tls": "tls"}
        out = links.parse_link("vmess://" + base64.b64encode(json.dumps(body).encode()).decode())
        self.assertEqual(out["type"], "vmess")
        self.assertEqual(out["tag"], "VM")
        self.assertEqual(out["transport"]["type"], "ws")

    def test_unknown_scheme_is_rejected(self):
        with self.assertRaises(links.LinkError):
            links.parse_link("wireguard://x")


class ParseLinksTest(unittest.TestCase):
    def test_bad_lines_are_reported_with_line_numbers_and_good_ones_kept(self):
        servers, errors = links.parse_links(f"{REALITY}\n\n# комментарий\nbroken://x\n{HY2}")
        self.assertEqual([s["tag"] for s in servers], ["My Server", "HY"])
        self.assertEqual(len(errors), 1)
        self.assertIn("строка 4", errors[0])


class SubscriptionBodyTest(unittest.TestCase):
    def test_plain_list_of_links(self):
        servers, errors = subscriptions.decode_body(f"{REALITY}\n{HY2}\n")
        self.assertEqual(len(servers), 2)
        self.assertEqual(errors, [])

    def test_base64_list_of_links(self):
        body = base64.b64encode(f"{REALITY}\n{HY2}".encode()).decode()
        servers, _ = subscriptions.decode_body(body)
        self.assertEqual(len(servers), 2)

    def test_sing_box_json_keeps_only_proxy_outbounds(self):
        config = {"outbounds": [
            {"type": "direct", "tag": "direct"},
            {"type": "vless", "tag": "A", "server": "a.example.com", "server_port": 443, "uuid": UUID},
            {"type": "selector", "tag": "select", "outbounds": ["A"]},
        ]}
        servers, _ = subscriptions.decode_body(json.dumps(config))
        self.assertEqual([s["tag"] for s in servers], ["A"])

    def test_garbage_is_rejected(self):
        with self.assertRaises(subscriptions.SubscriptionError):
            subscriptions.decode_body("<html>not a subscription</html>")

    def test_userinfo_header(self):
        info = subscriptions.parse_userinfo("upload=10; download=20; total=100; expire=1700000000")
        self.assertEqual(info, {"upload": 10, "download": 20, "total": 100, "expire": 1700000000})
        self.assertIsNone(subscriptions.parse_userinfo(None))


if __name__ == "__main__":
    unittest.main()
