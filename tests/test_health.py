"""Local blessing should work before the ISP or any upstream service is reachable."""
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

source = Path(__file__).resolve().parents[1] / "trial/local-health.example"
loader = SourceFileLoader("health", str(source))
health = module_from_spec(spec_from_loader(loader.name, loader))
loader.exec_module(health)


class HealthTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.enterContext(patch.object(health, "Path", side_effect=lambda first, *rest:
            root.joinpath(first.lstrip("/"), *rest)))
        forwarding = root / "proc/sys/net/ipv4/ip_forward"
        forwarding.parent.mkdir(parents=True)
        forwarding.write_text("1")
        (root / "sys/class/net/br-lan/bridge").mkdir(parents=True)
        self.mgmt = "192.0.2.1"
        self.links = [
            {"ifname": "br-lan", "flags": ["UP"]},
            {"ifname": "sfp", "flags": ["UP"], "master": "br-lan"},
            {"ifname": "p1", "flags": ["UP"]},
        ]
        self.policy = "drop"
        self.enterContext(patch.object(health, "read_json", side_effect=self.read_local))
        self.units = self.enterContext(patch.object(
            health.subprocess, "check_output", return_value="active\nactive\nactive\n"))

    def read_local(self, *args):
        if args == ("ip", "-j", "link", "show"):
            return self.links
        if args == ("ip", "-j", "-4", "address", "show", "dev", "br-lan"):
            return [{"addr_info": [{"local": self.mgmt}]}]
        if args == ("nft", "-j", "list", "chain", "inet", "filter", "forward"):
            return {"nftables": [{"chain": {"hook": "forward", "policy": self.policy}}]}
        for dev, kind in health.QDISCS.items():
            if args == ("tc", "-j", "qdisc", "show", "dev", dev):
                return [{"root": True, "kind": kind}]
        self.fail(f"unexpected probe {args}")

    def test_unconfigured_example_fails(self):
        self.assertFalse(health.healthy())
        self.units.assert_not_called()

    def test_local_success_with_no_carrier_or_upstream(self):
        with patch.object(health, "MANAGEMENT_IPV4", self.mgmt):
            self.assertTrue(health.healthy())
        self.units.assert_called_once_with(
            ["systemctl", "is-active", *health.SERVICES], text=True, timeout=2)

    def test_wrong_bridge_or_firewall_or_inactive_service_fails(self):
        with patch.object(health, "MANAGEMENT_IPV4", self.mgmt):
            self.links[1]["master"] = "other"
            self.assertFalse(health.healthy())
            self.links[1]["master"] = "br-lan"
            self.policy = "accept"
            self.assertFalse(health.healthy())
            self.policy = "drop"
            self.units.return_value = "active\ninactive\nactive\n"
            self.assertFalse(health.healthy())
