import subprocess
import unittest
from unittest.mock import patch

import yaml

import install
import runtime


class Config(unittest.TestCase):
    def setUp(self):
        self.cfg = yaml.safe_load((install.ROOT / "config.example.yaml").read_text())

    def test_translation(self):
        self.cfg.update(server="198.51.100.80", port=1812, listen_port=11812)
        install.validate(self.cfg)
        service = install.compose(self.cfg, "b237280b-2ce8-4ed2-871c-df28c52241d5")["services"]["radius"]
        self.assertEqual(service["logging"], {"driver": "json-file", "options": {"max-size": "50m", "max-file": "5"}})
        self.assertEqual(service["container_name"], "cube-bmc-b237280b-2ce8-4ed2-871c-df28c52241d5-radius")
        self.assertEqual(service["ports"], ["192.0.2.10:11812:1812/udp"])
        self.assertEqual(service["environment"]["TZ"], "Asia/Shanghai")
        self.assertNotIn("AUTHENTIK_TOKEN", service["environment"])

    def test_outpost_identity(self):
        uid = "b237280b-2ce8-4ed2-871c-df28c52241d5"
        with patch.object(runtime.Path, "read_text", return_value='{"outpost":"' + uid + '"}'):
            self.assertEqual(runtime.container(), install.compose(self.cfg, uid)["services"]["radius"]["container_name"])
        with self.assertRaises(ValueError):
            install.compose(self.cfg, "not-an-outpost")

    def test_invalid(self):
        for key, v in [
            ("server", "0.0.0.0"),
            ("listen", "127.0.0.1"),
            ("network", "host"),
            ("port", 0),
            ("port", True),
            ("listen_port", 65536),
            ("ca_file", "x:/tmp"),
            ("authentik", "http://host"),
            ("image", "other"),
            ("secret", "x"),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                install.validate(dict(self.cfg, **{key: v}))


class Service(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(runtime, "container", return_value="test-radius"))

    def run_states(self, states, wanted):
        calls = []

        def fake(*args):
            calls.append(args[0])
            s = "cube-bmc-radius " + states.pop(0) if args[0] == "inspect" else ""
            return subprocess.CompletedProcess(args, 0, s, "")

        with patch.object(runtime, "docker", fake):
            runtime.reconcile(wanted)
        return calls

    def test_first_and_resume(self):
        for state in ["created", "exited"]:
            self.assertEqual(
                self.run_states([state], True), ["inspect", "start", "exec"]
            )

    def test_another_client(self):
        self.assertEqual(self.run_states(["running"], True), ["inspect", "exec"])

    def test_last_and_replay(self):
        self.assertEqual(
            self.run_states(["running", "exited"], False),
            ["inspect", "stop", "inspect"],
        )
        self.assertNotIn("stop", self.run_states(["exited", "exited"], False))

    def test_stop_not_confirmed(self):
        with self.assertRaises(RuntimeError):
            self.run_states(["running", "running"], False)

    def test_port_conflict_before_activation(self):
        import json
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as port:
            port.bind(("127.0.0.1", 0))
            data = json.dumps(
                {
                    "1812/udp": [
                        {"HostIp": "127.0.0.1", "HostPort": str(port.getsockname()[1])}
                    ]
                }
            )
            with (
                patch.object(runtime, "status", return_value="created"),
                patch.object(
                    runtime,
                    "docker",
                    return_value=subprocess.CompletedProcess([], 0, data, ""),
                ),
            ):
                self.assertFalse(runtime.ready())
                port.close()
                self.assertTrue(runtime.ready())

    def test_container_ownership(self):
        with patch.object(
            runtime,
            "docker",
            return_value=subprocess.CompletedProcess([], 0, "other running", ""),
        ):
            with self.assertRaises(RuntimeError):
                runtime.reconcile(False)


if __name__ == "__main__":
    unittest.main()
