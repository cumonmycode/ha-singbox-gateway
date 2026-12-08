"""zapret, подбор стратегий, WARP и соединения. Запуск: python3 -m unittest discover tests"""
import copy
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "singbox-gateway"))
import re  # noqa: E402
import shutil  # noqa: E402

from app import builtin_lists, config_builder, connections, state, strategy_search, warp, zapret  # noqa: E402
from app.rulesets import CATALOG, SECTIONS, RuleSets  # noqa: E402

SING_BOX = os.environ.get("SING_BOX") or shutil.which("sing-box")
KEY_A = "A" * 43 + "="
KEY_B = "B" * 42 + "A="
VLESS = {"type": "vless", "tag": "NL", "server": "nl.example.com", "server_port": 443,
         "uuid": "11111111-2222-3333-4444-555555555555"}
WG_CONF = f"""[Interface]
PrivateKey = {KEY_A}
Address = 172.16.0.2/32, 2606:4700:110:8a36::1/128
DNS = 1.1.1.1

[Peer]
PublicKey = {KEY_B}
AllowedIPs = 0.0.0.0/0, ::/0
Endpoint = engage.cloudflareclient.com:2408
Reserved = 1, 2, 3
"""


class ZapretTest(unittest.TestCase):
    def test_tokens_reject_options_owned_by_gateway(self):
        for bad in ("--qnum=5", "--uid=0", "--lua-init=@/etc/passwd", "--filter-tcp=1-65535", "--new"):
            with self.assertRaises(zapret.StrategyError):
                zapret.tokens(f"--payload=tls_client_hello {bad}")

    def test_tokens_reject_shell_and_foreign_files(self):
        with self.assertRaises(zapret.StrategyError):
            zapret.tokens("--lua-desync=fake;rm")
        with self.assertRaises(zapret.StrategyError):
            zapret.tokens("--blob=x:@/data/state.json")
        zapret.tokens(f"--blob=x:@{zapret.FAKE_DIR}/tls_clienthello_vk_com.bin")

    def test_domains_normalize_and_validate(self):
        self.assertEqual(zapret.domains("*.Discord.com, discord.gg\ndiscord.com"), ["discord.com", "discord.gg"])
        with self.assertRaises(zapret.StrategyError):
            zapret.domains("not a domain!")

    def test_live_argv_puts_site_profiles_before_common(self):
        argv = zapret.live_argv({"tls": zapret.DEFAULT_TLS, "quic": "", "profiles": [
            {"name": "Discord", "domains": "discord.com", "tls": "--payload=tls_client_hello "
                                                               "--lua-desync=multisplit:pos=1", "quic": ""}]})
        self.assertEqual(argv[0], zapret.NFQWS)
        self.assertIn(f"--qnum={zapret.LIVE_QUEUE}", argv)
        hostlist = argv.index("--hostlist-domains=discord.com")
        common = argv.index("--lua-desync=multidisorder:pos=1,midsld")
        self.assertLess(hostlist, common)
        self.assertNotEqual(argv[len(zapret.base_argv(0))], "--new")
        self.assertNotIn("--filter-l7=quic", argv)

    def test_live_argv_masks_wireguard_first(self):
        argv = zapret.live_argv({"tls": zapret.DEFAULT_TLS, "quic": "", "profiles": []}, mask_wireguard=True)
        self.assertEqual(argv[len(zapret.base_argv(0))], warp.MASK_PROFILE[0])

    def test_ruleset_queues_marked_packets_only(self):
        text = zapret.ruleset("t", 0x1001, 200, "eth0", extra="tcp dport != 40000-40999 ")
        self.assertIn("meta mark 0x1001 tcp dport { 80, 443 }", text)
        self.assertIn("tcp dport != 40000-40999 queue num 200 bypass", text)
        self.assertIn("type filter hook output priority -401", text)
        self.assertNotIn("type route", text)

    def test_validate_zapret_requires_profile_sites(self):
        with self.assertRaises(ValueError):
            state.validate_zapret({"profiles": [{"name": "x", "domains": "", "tls": ""}]})
        result = state.validate_zapret({"enabled": 1, "tls": " --payload=tls_client_hello ",
                                        "profiles": [{"domains": "a.com b.com"}]})
        self.assertTrue(result["enabled"])
        self.assertEqual(result["profiles"][0]["domains"], "a.com\nb.com")


class StrategySearchTest(unittest.TestCase):
    def test_candidates_are_unique_and_valid(self):
        found = strategy_search.candidates()
        self.assertGreater(len(found), 50)
        self.assertEqual(len({s for _, s in found}), len(found))
        for _, strategy in found:
            zapret.tokens(strategy)

    def test_classify(self):
        self.assertEqual(strategy_search.classify({"ok": True, "exit": 0, "tcp": True}), "ok")
        self.assertEqual(strategy_search.classify({"ok": False, "exit": 6, "tcp": False}), "dns")
        self.assertEqual(strategy_search.classify({"ok": False, "exit": 35, "tcp": True}), "dpi")
        self.assertEqual(strategy_search.classify({"ok": False, "exit": 28, "tcp": False}), "ip")


class WarpTest(unittest.TestCase):
    def test_parse_conf(self):
        parsed = warp.parse_conf(WG_CONF)
        self.assertEqual(parsed["address_v4"], "172.16.0.2")
        self.assertEqual(parsed["address_v6"], "2606:4700:110:8a36::1")
        self.assertEqual(parsed["reserved"], [1, 2, 3])
        self.assertEqual(parsed["endpoint"], "engage.cloudflareclient.com:2408")

    def test_validate_rejects_bad_keys_and_enabling_unconfigured(self):
        current = copy.deepcopy(state.DEFAULT_STATE["warp"])
        with self.assertRaises(warp.WarpError):
            warp.validate({"enabled": True}, current)
        with self.assertRaises(warp.WarpError):
            warp.validate({**warp.parse_conf(WG_CONF), "private_key": "short"}, current)
        merged = warp.validate({**warp.parse_conf(WG_CONF), "enabled": True, "unknown": 1}, current)
        self.assertTrue(merged["enabled"])
        self.assertNotIn("unknown", merged)

    def test_endpoint_and_public_view(self):
        settings = {**state.DEFAULT_STATE["warp"], **warp.parse_conf(WG_CONF), "enabled": True}
        endpoint = warp.endpoint(settings, routing_mark=0x1001)
        self.assertEqual(endpoint["tag"], "warp")
        self.assertEqual(endpoint["peers"][0]["port"], 2408)
        self.assertEqual(endpoint["routing_mark"], 0x1001)
        self.assertNotIn("private_key", warp.public_view(settings))


class BuildBypassTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        rulesets = RuleSets(os.path.join(self.tmp.name, "rulesets"), "sing-box")
        open(os.path.join(rulesets.directory, "youtube.srs"), "wb").close()
        network = config_builder.Network("eth0", "192.168.3.10/24", "192.168.3.1")
        self.env = config_builder.BuildEnv(network, rulesets, self.tmp.name, "secret")
        self.state = copy.deepcopy(state.DEFAULT_STATE)
        self.state["subscriptions"] = [{"id": "s", "servers": [dict(VLESS)]}]
        self.state["zapret"]["enabled"] = True
        self.state["warp"] = {**self.state["warp"], **warp.parse_conf(WG_CONF), "enabled": True, "mask": True}
        self.state["routing"] = state.validate_routing({
            "final": "direct", "lists": {"youtube": "zapret"},
            "custom": {"warp": "chatgpt.com", "proxy": "x.com"}})

    def tearDown(self):
        self.tmp.cleanup()

    def test_zapret_outbound_and_masked_warp_endpoint(self):
        config, warnings = config_builder.build(self.state, self.env)
        zapret_out = next(o for o in config["outbounds"] if o["tag"] == "zapret")
        self.assertEqual(zapret_out["routing_mark"], zapret.ZAPRET_MARK)
        self.assertEqual(config["endpoints"][0]["routing_mark"], zapret.ZAPRET_MARK)
        self.assertEqual(warnings, [])

    def test_routes_and_warp_api_through_proxy(self):
        config, _ = config_builder.build(self.state, self.env)
        rules = config["route"]["rules"]
        targets = [r.get("outbound") for r in rules]
        self.assertIn({"domain": [warp.API_HOST], "outbound": "proxy"}, rules)
        self.assertLess(targets.index("zapret"), targets.index("warp"))
        self.assertLess(targets.index("warp"), len(targets) - 1 - targets[::-1].index("proxy"))

    def test_unrecognized_quic_is_rejected_after_all_lists(self):
        config, _ = config_builder.build(self.state, self.env)
        rules = config["route"]["rules"]
        self.assertEqual(rules[-1], config_builder.UNRECOGNIZED_QUIC_RULE)
        self.assertEqual(rules[-1]["action"], "reject")

    @unittest.skipUnless(SING_BOX, "нужен sing-box (переменная SING_BOX)")
    def test_config_passes_sing_box_check(self):
        import json
        import subprocess
        self.state["zapret"]["enabled"] = False  # routing_mark есть только в Linux
        self.state["warp"]["mask"] = False
        config, _ = config_builder.build(self.state, self.env)
        config["inbounds"] = [{"type": "mixed", "tag": "mixed-in", "listen": "127.0.0.1", "listen_port": 1}]
        config["route"]["rule_set"] = []
        config["route"]["rules"] = [r for r in config["route"]["rules"] if "rule_set" not in r]
        config["dns"]["rules"] = [r for r in config["dns"]["rules"] if "rule_set" not in r]
        path = os.path.join(self.tmp.name, "check.json")
        with open(path, "w") as f:
            json.dump(config, f)
        result = subprocess.run([SING_BOX, "check", "-c", path], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_mask_without_zapret_warns(self):
        self.state["zapret"]["enabled"] = False
        self.state["routing"]["lists"] = {}
        config, warnings = config_builder.build(self.state, self.env)
        self.assertNotIn("routing_mark", config["endpoints"][0])
        self.assertTrue(any("маскировка" in w for w in warnings))


class FakeClash:
    def __init__(self, snapshots):
        self.snapshots = list(snapshots)
        self.closed = []

    def connections(self):
        return self.snapshots.pop(0) if self.snapshots else None

    def close_connection(self, conn_id):
        self.closed.append(conn_id)
        return True


def _conn(conn_id, host, chains, rule="final", payload=""):
    return {"id": conn_id, "chains": chains, "rule": rule, "rulePayload": payload, "upload": 1, "download": 2,
            "start": "2026-12-08T10:00:00Z",
            "metadata": {"host": host, "destinationIP": "1.2.3.4", "destinationPort": "443",
                         "network": "tcp", "sourceIP": "192.168.1.191"}}


class ConnectionsTest(unittest.TestCase):
    def test_route_of(self):
        self.assertEqual(connections.route_of(["NL", "auto", "proxy"]), "proxy")
        self.assertEqual(connections.route_of(["zapret"]), "zapret")
        self.assertEqual(connections.route_of(["warp"]), "warp")
        self.assertEqual(connections.route_of(["direct"]), "direct")

    def test_describe_rule(self):
        self.assertEqual(connections.describe_rule("final", ""), "по умолчанию")
        self.assertIn("YouTube", connections.describe_rule("rule_set=[list-youtube] => route(zapret)", ""))
        self.assertEqual(connections.describe_rule("domain_suffix=[x.com] => route(proxy)", ""), "ваш список")

    def test_tracker_moves_closed_connections_to_history(self):
        clash = FakeClash([
            {"connections": [_conn("a", "x.com", ["NL", "proxy"]), _conn("b", "ya.ru", ["direct"])]},
            {"connections": [_conn("b", "ya.ru", ["direct"])]},
        ])
        tracker = connections.ConnectionTracker(clash, lambda: {"192.168.1.191": "iPhone"})
        first = tracker.snapshot()
        self.assertEqual(first["connections"][0]["server"], "NL")
        self.assertEqual(first["connections"][0]["device"], "iPhone")
        second = tracker.snapshot()
        self.assertEqual([c["host"] for c in second["closed"]], ["x.com"])
        self.assertIsNone(tracker.snapshot())
        self.assertTrue(tracker.close("b"))
        self.assertEqual(clash.closed, ["b"])


DOMAIN_RE = re.compile(r"^([a-z0-9-]+\.)+[a-z0-9-]{2,}$")
class BuiltinListsTest(unittest.TestCase):
    def test_catalog_has_builtin_lists_in_known_sections(self):
        for name in ("chatgpt", "claude", "reddit", "twitch", "google", "youtube", "russia_inside"):
            self.assertIn(name, CATALOG)
        self.assertTrue(all(section in SECTIONS for _, _, section in CATALOG.values()))
        sections = [section for _, _, section in CATALOG.values()]
        self.assertEqual(sections, sorted(sections, key=SECTIONS.index))

    def test_domains_are_valid_and_unique(self):
        seen = {}
        for name, item in builtin_lists.BUILTIN.items():
            self.assertEqual(len(item.domains), len(set(item.domains)), name)
            for domain in item.domains:
                self.assertRegex(domain, DOMAIN_RE)
                self.assertNotIn(domain, seen, f"{domain} в {name} и {seen.get(domain)}")
                seen[domain] = name

    def test_source_includes_ip_rules_only_when_present(self):
        self.assertEqual(len(builtin_lists.source("claude")["rules"]), 1)
        ip_rule = builtin_lists.source("google")["rules"][1]["ip_cidr"]
        for cidr in ("172.217.0.0/16", "216.58.192.0/19", "64.233.160.0/19", "142.250.0.0/15", "173.194.0.0/16"):
            self.assertIn(cidr, ip_rule)
        self.assertIn("app-analytics-services.com", builtin_lists.BUILTIN["google"].domains)

    @unittest.skipUnless(SING_BOX, "нужен sing-box (переменная SING_BOX)")
    def test_builtin_lists_compile_and_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            rulesets = RuleSets(tmp, SING_BOX)
            self.assertEqual(rulesets.ensure(list(builtin_lists.BUILTIN)), [])
            self.assertEqual(rulesets.with_domains(["google", "claude"]), ["google", "claude"])
            self.assertEqual(rulesets.match("api.anthropic.com", ["claude", "chatgpt"]), ["claude"])
            self.assertEqual(rulesets.match("172.217.1.1", ["google"]), ["google"])
            self.assertEqual(rulesets.match("64.233.163.138", ["google"]), ["google"])
            mtime = os.path.getmtime(rulesets.path("claude"))
            rulesets.ensure(["claude"], force=True)
            self.assertEqual(os.path.getmtime(rulesets.path("claude")), mtime)


if __name__ == "__main__":
    unittest.main()
