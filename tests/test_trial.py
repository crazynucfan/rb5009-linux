"""Exercise the public trial code without a device, root privileges or a reboot."""
import json
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

KIT = Path(__file__).resolve().parents[1]
loader = SourceFileLoader("trial", str(KIT / "trial/rb5009-kernel-trial"))
trial = module_from_spec(spec_from_loader(loader.name, loader))
loader.exec_module(trial)
GOOD = "6.12.112-rb5009-1"
NEW = "6.12.112-rb5009-2"


class TrialTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.multiple(
            trial, ROOT=root, BOOT=root / "boot", LIB=root / "usr/lib",
            STATE=root / "var/lib/rb5009/kernel-trial", CMDLINE=root / "cmdline",
            KEXEC_LOADED=root / "loaded",
        ))
        (root / "var/lib").mkdir(parents=True)
        trial.BOOT.mkdir()
        trial.KEXEC_LOADED.write_text("0")
        trial.CMDLINE.write_text("rb5009.loader")
        self.enterContext(patch.object(trial, "output", return_value="ext4 rb5009-root rw"))
        self.system = self.enterContext(patch.object(trial.subprocess, "run"))

    def artifacts(self, release):
        for p in trial.artifacts(release):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"fixture")

    def state(self):
        return json.loads((trial.STATE / "state.json").read_text())

    def test_generic_kernel_ignored_and_malformed_custom_kernel_rejected(self):
        trial.package("stage", "6.12.112-arm64")
        for bad_release in ("6.12.112-rb5009", "6.12.112-rb5009-0", "7.1.1-rb5009-2"):
            with self.assertRaisesRegex(SystemExit, "cannot stage"):
                trial.package("stage", bad_release)
        self.assertFalse(trial.STATE.exists())

    def test_incomplete_package_fails(self):
        with self.assertRaisesRegex(ValueError, "incomplete kernel"):
            trial.package("stage", NEW)
        self.assertFalse((trial.STATE / "state.json").exists())

    def test_first_install_and_rollback(self):
        self.artifacts(GOOD)
        trial.package("stage", GOOD)
        trial.boot()
        token = self.state()["token"]
        trial.CMDLINE.write_text(trial.TOKEN + token)
        with patch.object(trial.os, "uname", return_value=type("Kernel", (), {"release": GOOD})), patch.object(trial, "local_health", return_value=True):
            trial.bless()
        self.assertEqual(self.state()["good"], GOOD)
        self.artifacts(NEW)
        trial.package("stage", NEW)
        trial.CMDLINE.write_text("rb5009.loader")
        trial.boot()
        self.assertEqual(self.state()["tries"], 1)
        first_token = self.state()["token"]
        trial.package("stage", NEW)
        trial.boot()
        self.assertEqual(self.state()["tries"], 0)
        self.assertNotEqual(self.state()["token"], first_token)
        trial.boot()
        self.assertEqual(self.state()["launched"], GOOD)
        self.assertEqual(self.state()["trial"], "")
        self.assertTrue(all(path.is_file() for path in trial.artifacts(GOOD)))

    def test_missing_health_hook_fails_closed(self):
        with patch.object(trial.subprocess, "run", side_effect=FileNotFoundError):
            self.assertFalse(trial.local_health())
