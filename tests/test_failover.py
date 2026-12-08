"""Переход групп «VPN» на прямое соединение, когда VPN не отвечает."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "singbox-gateway"))
from app import failover  # noqa: E402
from app.config_builder import Network  # noqa: E402
from app.failover import FailoverState  # noqa: E402
from app.service import Gateway  # noqa: E402

VLESS = {"type": "vless", "tag": "NL", "server": "nl.example.com", "server_port": 443,
         "uuid": "11111111-2222-3333-4444-555555555555"}


def run(states, results, now=100.0):
    state, actions = states, []
    for healthy in results:
        state, action = failover.step(state, healthy, now)
        actions.append(action)
    return state, actions


class StepTest(unittest.TestCase):
    def test_single_failure_does_not_switch(self):
        state, actions = run(FailoverState(), [False, True, False])
        self.assertFalse(state.active)
        self.assertEqual(actions, [None, None, None])

    def test_consecutive_failures_switch_to_direct_once(self):
        state, actions = run(FailoverState(), [False] * failover.FAIL_THRESHOLD + [False, False])
        self.assertTrue(state.active)
        self.assertEqual(actions.count("fallback"), 1)
        self.assertEqual(state.since, 100.0)

    def test_recovery_needs_consecutive_successes(self):
        down, _ = run(FailoverState(), [False] * failover.FAIL_THRESHOLD)
        state, actions = run(down, [True, False, True])
        self.assertTrue(state.active)
        self.assertEqual(actions, [None, None, None])
        state, actions = run(state, [True] * (failover.RECOVER_THRESHOLD - 1))
        self.assertFalse(state.active)
        self.assertEqual(actions[-1], "restore")

    def test_recovery_from_clean_failure(self):
        down, _ = run(FailoverState(), [False] * failover.FAIL_THRESHOLD)
        state, actions = run(down, [True] * failover.RECOVER_THRESHOLD)
        self.assertFalse(state.active)
        self.assertEqual(actions, [None] * (failover.RECOVER_THRESHOLD - 1) + ["restore"])

    def test_step_does_not_mutate_input(self):
        original = FailoverState()
        failover.step(original, False, 1.0)
        self.assertEqual(original, FailoverState())


class FakeClash:
    def __init__(self):
        self.alive = {"NL": 120}
        self.selected = []
        self.secret = "s"

    def delay(self, tag):
        return self.alive.get(tag)

    def select(self, tag, name="proxy"):
        self.selected.append(tag)
        return True

    def traffic(self):
        return {"upload": 0, "download": 0, "connections": 0}

    def selector(self, name="proxy"):
        return {"now": self.selected[-1] if self.selected else "auto"}


class GatewayFailoverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gw = Gateway(Network("eth0", "192.168.3.10/24", "192.168.3.1"), self.tmp.name, "sing-box", dev=True)
        self.gw.state["subscriptions"] = [{"id": "s", "kind": "manual", "name": "x", "servers": [dict(VLESS)]}]
        self.gw.clash = FakeClash()

    def tearDown(self):
        self.tmp.cleanup()

    def tick(self, times):
        for _ in range(times):
            self.gw.failover_tick()

    def test_dead_vpn_goes_direct_and_comes_back(self):
        self.gw.clash.alive = {}
        self.tick(failover.FAIL_THRESHOLD)
        self.assertEqual(self.gw.clash.selected, ["direct"])
        self.assertTrue(self.gw.status()["fallback"]["active"])
        self.gw.clash.alive = {"NL": 90}
        self.tick(failover.RECOVER_THRESHOLD)
        self.assertEqual(self.gw.clash.selected, ["direct", "auto"])
        self.assertFalse(self.gw.status()["fallback"]["active"])

    def test_manual_server_down_counts_as_vpn_down(self):
        self.gw.state["selected"] = "NL"
        self.gw.clash.alive = {}
        self.tick(failover.FAIL_THRESHOLD)
        self.gw.clash.alive = {"NL": 90}
        self.tick(failover.RECOVER_THRESHOLD)
        self.assertEqual(self.gw.clash.selected, ["direct", "NL"])

    def test_disabled_fallback_never_switches_and_restores(self):
        self.gw.clash.alive = {}
        self.tick(failover.FAIL_THRESHOLD)
        self.gw.state["vpn_fallback"] = False
        self.tick(1)
        self.assertEqual(self.gw.clash.selected, ["direct", "auto"])
        self.tick(failover.FAIL_THRESHOLD)
        self.assertEqual(self.gw.clash.selected, ["direct", "auto"])

    def test_no_servers_or_api_down_is_not_a_failure(self):
        self.gw.state["subscriptions"] = []
        self.tick(failover.FAIL_THRESHOLD + 1)
        self.gw.state["subscriptions"] = [{"id": "s", "kind": "manual", "name": "x", "servers": [dict(VLESS)]}]
        self.gw.clash.alive = {}
        self.gw.clash.traffic = lambda: None
        self.tick(failover.FAIL_THRESHOLD + 1)
        self.assertEqual(self.gw.clash.selected, [])


if __name__ == "__main__":
    unittest.main()
