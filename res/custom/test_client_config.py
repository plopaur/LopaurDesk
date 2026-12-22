"""Tests for client_config.py, run with: python3 -m unittest discover -s res/custom"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "client_config.py"
EXAMPLES = {
    variant: HERE / f"{variant}.example.json"
    for variant in ("quicksupport", "technician", "host", "desk")
}


def run(*args, stdin=""):
    env = {k: v for k, v in os.environ.items() if k != "CUSTOM_CLIENT_CONFIG"}
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        input=stdin,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


class ClientConfigTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.key = self.dir / "test.key"
        self.public_key = run("keygen", self.key).stdout.strip()

    def sign(self, config):
        path = self.dir / "config.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        return run("sign", self.key, path)

    def verify(self, config, variant):
        signed = self.sign(config)
        self.assertEqual(signed.returncode, 0, signed.stderr)
        return run("verify", f"--{variant}", self.public_key, stdin=signed.stdout)

    def example(self, variant):
        return json.loads(EXAMPLES[variant].read_text(encoding="utf-8"))

    def test_examples_pass_their_variant_check(self):
        for variant in EXAMPLES:
            with self.subTest(variant=variant):
                result = self.verify(self.example(variant), variant)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), self.example(variant))

    def test_verify_refuses_another_key(self):
        signed = self.sign(self.example("host")).stdout
        other = run("keygen", self.dir / "other.key").stdout.strip()
        result = run("verify", other, stdin=signed)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not signed with this public key", result.stderr)

    def test_sign_refuses_keys_without_effect(self):
        cases = {
            "unknown key disable-instalation": {"disable-instalation": "Y"},
            "move it to override-settings": {"enable-terminal": "N"},
            "move it to the top level": {"override-settings": {"disable-installation": "Y"}},
        }
        for message, config in cases.items():
            with self.subTest(message=message):
                result = self.sign(config)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)

    @unittest.skipUnless(
        (HERE.parents[1] / "libs/hbb_common/src/config.rs").is_file(),
        "needs the hbb_common submodule",
    )
    def test_sign_refuses_a_misspelled_option(self):
        result = self.sign({"override-settings": {"enable-terminl": "N"}})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown key enable-terminl", result.stderr)

    def test_server_and_key_are_checked_together(self):
        key = "A" * 43 + "="
        server = {"custom-rendezvous-server": "rd.example.com:21116", "key": key}
        self.assertEqual(self.sign({"override-settings": server}).returncode, 0)
        cases = {
            "key is missing": {"override-settings": {"custom-rendezvous-server": "rd.example.com"}},
            "key has an invalid format": {"override-settings": {**server, "key": key[1:]}},
            "belongs in override-settings": {"default-settings": server},
        }
        for message, config in cases.items():
            with self.subTest(message=message):
                result = self.sign(config)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)

    def test_quicksupport_needs_its_locks(self):
        missing = self.example("quicksupport")
        del missing["override-settings"]["enable-terminal"]
        full_access = self.example("quicksupport")
        full_access["override-settings"]["access-mode"] = "full"
        for config, message in ((missing, "enable-terminal"), (full_access, "access-mode")):
            with self.subTest(message=message):
                result = self.verify(config, "quicksupport")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)


if __name__ == "__main__":
    unittest.main()
