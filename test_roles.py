"""Evaluate the same expression installed in authentik's RADIUS provider."""

from textwrap import indent
from types import SimpleNamespace
from unittest import TestCase
from uuid import uuid4

from directory import role_mapping


class RadiusRoles(TestCase):
    def packet(self, group, memberships):
        def lookup(pk):
            return SimpleNamespace(exists=lambda: pk in memberships)

        user = SimpleNamespace(groups=SimpleNamespace(filter=lookup))
        namespace = {"user": user, "define_attribute": lambda **kwargs: None}
        exec("def run(packet):\n" + indent(role_mapping(group), "    "), namespace)
        return namespace["run"]({})

    def test_direct_membership_is_per_device(self):
        one, two = SimpleNamespace(pk=uuid4()), SimpleNamespace(pk=uuid4())
        scopes = {str(one.pk)}
        self.assertEqual(self.packet(one, scopes), {"ADTest-group": "H=4", "Service-Type": 6})
        self.assertEqual(self.packet(two, scopes), {"ADTest-group": "H=3"})
        self.assertEqual(self.packet(one, set()), {"ADTest-group": "H=3"})

    def test_original_admin_only_binding(self):
        self.assertEqual(self.packet(None, set())["ADTest-group"], "H=4")

    def test_invalid_group_identifier(self):
        with self.assertRaises(ValueError):
            role_mapping(SimpleNamespace(pk="invalid"))

    def test_portal_bmc_origin(self):
        from directory import valid_bmc_origin
        for address in ("https://rack-mgmt.campus.example", "https://bmc.example:8443"):
            self.assertTrue(valid_bmc_origin(address))
        for address in (None, 1, "http://bmc.example", "https://bmc.example/path",
                        "https://a@b.example", "https://bmc.example:0",
                        "https://bmc.example:65536", "https://127.0.0.1",
                        "https://127.1", "https://a.0x01", "https://-a.example",
                        "https://host..example", "https://host.example?admin"):
            self.assertFalse(valid_bmc_origin(address), address)
