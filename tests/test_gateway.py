"""Свои списки, проверка настроек и сборка конфига sing-box. Запуск: python3 -m unittest discover tests"""
import copy
import dataclasses
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "singbox-gateway"))
from app import config_builder, rules, state, warp, zapret  # noqa: E402
from app.rulesets import RuleSets  # noqa: E402

VLESS = {"type": "vless", "tag": "NL", "server": "nl.example.com", "server_port": 443,
         "uuid": "11111111-2222-3333-4444-555555555555"}
HY2 = {"type": "hysteria2", "tag": "FI", "server": "fi.example.com", "server_port": 443, "password": "p"}


class CustomRulesTest(unittest.TestCase):
    def test_lines_are_classified_by_prefix_and_form(self):
        fields, errors = rules.classify(
            "chatgpt.com\n*.openai.com\nfull:api.x.com\nkeyword:google\n1.2.3.0/24\nhttps://site.org/path\n# комментарий")
        self.assertEqual(errors, [])
        self.assertEqual(fields["domain_suffix"], ["chatgpt.com", "openai.com", "site.org"])
        self.assertEqual(fields["domain"], ["api.x.com"])
        self.assertEqual(fields["domain_keyword"], ["google"])
        self.assertEqual(fields["ip_cidr"], ["1.2.3.0/24"])

    def test_invalid_lines_are_reported_not_fatal(self):
        fields, errors = rules.classify("ok.com\nне домен\nregexp:([")
        self.assertEqual(fields, {"domain_suffix": ["ok.com"]})
        self.assertEqual(len(errors), 2)

    def test_matchers_split_categories_into_separate_rules(self):
        fields, _ = rules.classify("a.com\n1.1.1.1")
        result = rules.matchers(fields, ["list-youtube"])
        self.assertEqual(result, [{"rule_set": ["list-youtube"]}, {"domain_suffix": ["a.com"]},
                                  {"ip_cidr": ["1.1.1.1/32"]}])

    def test_matches_custom_follows_suffix_semantics(self):
        fields, _ = rules.classify("example.com\n10.0.0.0/8")
        self.assertTrue(rules.matches_custom(fields, "www.example.com"))
        self.assertFalse(rules.matches_custom(fields, "badexample.com"))
        self.assertTrue(rules.matches_custom(fields, "10.1.2.3"))


class ValidationTest(unittest.TestCase):
    def test_routing_rejects_unknown_list_and_group(self):
        with self.assertRaises(ValueError):
            state.validate_routing({"final": "direct", "lists": {"nope": "proxy"}})
        with self.assertRaises(ValueError):
            state.validate_routing({"final": "direct", "lists": {"youtube": "tor"}})
        with self.assertRaises(ValueError):
            state.validate_routing({"final": "everywhere"})

    def test_routing_fills_all_custom_groups(self):
        routing = state.validate_routing({"final": "proxy", "lists": {"youtube": "byedpi"}, "custom": {"proxy": "a.com"}})
        self.assertEqual(set(routing["custom"]), set(state.GROUPS))
        self.assertEqual(routing["custom"]["proxy"], "a.com")

    def test_dhcp_needs_range(self):
        with self.assertRaises(ValueError):
            state.validate_network({"dhcp_enabled": True})
        net = state.validate_network({"dhcp_enabled": True, "dhcp_start": "192.168.3.100", "dhcp_end": "192.168.3.199"})
        self.assertEqual(net["remote_dns"], "1.1.1.1")

    def test_devices_need_valid_mac_and_mode(self):
        with self.assertRaises(ValueError):
            state.validate_devices({"zz": {"mode": "rules"}})
        with self.assertRaises(ValueError):
            state.validate_devices({"aa:bb:cc:dd:ee:ff": {"mode": "vpn"}})
        devices = state.validate_devices({"AA:BB:CC:DD:EE:FF": {"name": "ТВ", "mode": "proxy", "ip": "192.168.3.50"}})
        self.assertIn("aa:bb:cc:dd:ee:ff", devices)

    def test_byedpi_args_cannot_inject_shell(self):
        with self.assertRaises(ValueError):
            state.validate_byedpi({"enabled": True, "args": "--split 1; rm -rf /"})
        self.assertEqual(state.validate_byedpi({"enabled": False, "args": ""})["args"], state.DEFAULT_BYEDPI_ARGS)

    def test_load_decodes_names_saved_by_old_versions(self):
        data = copy.deepcopy(state.DEFAULT_STATE)
        data["subscriptions"] = [{"id": "m", "servers": [dict(HY2, tag="%F0%9F%8C%8A%20Hysteria%20443")]}]
        data["selected"] = "%F0%9F%8C%8A%20Hysteria%20443"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            state.save(path, data)
            loaded = state.load(path)
        self.assertEqual(loaded["subscriptions"][0]["servers"][0]["tag"], "🌊 Hysteria 443")
        self.assertEqual(loaded["selected"], "🌊 Hysteria 443")

    def test_duplicate_and_reserved_server_tags_are_renamed(self):
        data = copy.deepcopy(state.DEFAULT_STATE)
        data["subscriptions"] = [{"id": "a", "servers": [dict(VLESS), dict(VLESS)]},
                                 {"id": "b", "servers": [dict(HY2, tag="auto")]}]
        tags = [server["tag"] for _, server in state.all_servers(data)]
        self.assertEqual(len(set(tags)), 3)
        self.assertNotIn("auto", tags)


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        rulesets = RuleSets(os.path.join(self.tmp.name, "rulesets"), "sing-box")
        # «Скачанные» списки: russia_inside с доменами, youtube только с IP (без dns-варианта).
        for name in ("russia_inside.srs", "russia_inside.dns.srs", "youtube.srs"):
            open(os.path.join(rulesets.directory, name), "wb").close()
        network = config_builder.Network("eth0", "192.168.3.10/24", "192.168.3.1")
        self.env = config_builder.BuildEnv(network, rulesets, self.tmp.name, "secret")
        self.state = copy.deepcopy(state.DEFAULT_STATE)
        self.state["subscriptions"] = [{"id": "s", "servers": [dict(VLESS), dict(HY2)]}]
        self.state["routing"] = state.validate_routing({
            "final": "direct",
            "lists": {"russia_inside": "proxy", "youtube": "byedpi", "geoblock": "proxy"},
            "custom": {"proxy": "chatgpt.com\n1.2.3.0/24", "block": "ads.example.com", "direct": "bank.ru"},
        })

    def tearDown(self):
        self.tmp.cleanup()

    def build(self):
        return config_builder.build(self.state, self.env)

    def test_selector_defaults_to_auto_and_lists_all_servers(self):
        config, _ = self.build()
        selector = next(o for o in config["outbounds"] if o["tag"] == "proxy")
        self.assertEqual(selector["outbounds"], ["auto", "NL", "FI", "direct"])
        urltest = next(o for o in config["outbounds"] if o["tag"] == "auto")
        self.assertNotIn("direct", urltest["outbounds"])
        self.assertEqual(selector["default"], "auto")

    def test_selected_server_becomes_default(self):
        self.state["selected"] = "FI"
        config, _ = self.build()
        self.assertEqual(next(o for o in config["outbounds"] if o["tag"] == "proxy")["default"], "FI")

    def test_route_order_block_direct_byedpi_proxy(self):
        config, _ = self.build()
        targets = [r.get("outbound") or r.get("action") for r in config["route"]["rules"][4:]
                   if r.get("domain") != [warp.API_HOST]]
        self.assertEqual(targets[0], "reject")
        self.assertLess(targets.index("direct"), targets.index("byedpi"))
        self.assertLess(targets.index("byedpi"), targets.index("proxy"))

    def test_byedpi_group_drops_quic(self):
        config, _ = self.build()
        quic = [r for r in config["route"]["rules"] if r.get("network") == "udp" and r.get("action") == "reject"]
        self.assertEqual(quic[0]["rule_set"], ["list-youtube"])

    def test_missing_list_is_skipped_with_warning(self):
        config, warnings = self.build()
        self.assertTrue(any("geoblock" in w for w in warnings))
        tags = [r["tag"] for r in config["route"]["rule_set"]]
        self.assertNotIn("list-geoblock", tags)

    def test_dns_rules_use_domain_only_lists_and_no_ip(self):
        config, _ = self.build()
        dns_rules = config["dns"]["rules"]
        self.assertTrue(all("ip_cidr" not in rule for rule in dns_rules))
        remote = [r for r in dns_rules if r.get("server") == "dns-remote"]
        self.assertEqual(remote[0]["rule_set"], ["dns-list-russia_inside"])
        self.assertEqual(remote[1], {"domain_suffix": ["chatgpt.com"], "server": "dns-remote"})

    def test_final_proxy_sends_direct_domains_to_plain_dns(self):
        self.state["routing"]["final"] = "proxy"
        config, _ = self.build()
        self.assertEqual(config["route"]["final"], "proxy")
        self.assertEqual(config["dns"]["final"], "dns-remote")
        self.assertIn({"domain_suffix": ["bank.ru"], "server": "dns-direct"}, config["dns"]["rules"])

    def test_without_servers_proxy_group_warns_and_falls_back(self):
        self.state["subscriptions"] = []
        config, warnings = self.build()
        self.assertEqual(config["route"]["final"], "direct")
        self.assertTrue(any("VPN" in w for w in warnings))
        self.assertNotIn("dns-remote", [s["tag"] for s in config["dns"]["servers"]])

    def test_device_modes_come_before_lists(self):
        self.state["devices"] = {"aa:bb:cc:dd:ee:ff": {"name": "ТВ", "mode": "proxy", "ip": "192.168.3.50"}}
        config, _ = self.build()
        rule = config["route"]["rules"][4]
        self.assertEqual(rule, {"source_ip_cidr": ["192.168.3.50/32"], "outbound": "proxy"})

    def test_tun_excludes_lan_and_byedpi_user(self):
        config, _ = self.build()
        tun = config["inbounds"][0]
        self.assertIn("192.168.3.0/24", tun["route_exclude_address"])
        self.assertEqual(tun["exclude_uid"], [config_builder.BYEDPI_UID])
        self.assertEqual(config["inbounds"][1]["listen"], "192.168.3.10")
        self.assertTrue(tun["auto_redirect"])

    def test_auto_redirect_off_when_kernel_lacks_ct_mark(self):
        self.env = dataclasses.replace(self.env, auto_redirect=False)
        config, _ = self.build()
        tun = config["inbounds"][0]
        self.assertFalse(tun["auto_redirect"])
        self.assertTrue(tun["auto_route"])


if __name__ == "__main__":
    unittest.main()
