"""Run with the local authentik server's Python. The installer captures stdout."""

from authentik.root.setup import setup

setup()
import django

django.setup()
import json

from authentik.outposts.models import Outpost
from django.db import transaction

with transaction.atomic():
    instance, created = Outpost.objects.select_for_update().get_or_create(
        name="Cube BMC", defaults={"type": "radius", "managed": "cube/bmc/radius"}
    )
    if (
        instance.type != "radius"
        or instance.managed != "cube/bmc/radius"
        or instance.service_connection_id is not None
    ):
        raise RuntimeError("Conflicting outpost")
    result = dict(
        outpost=str(instance.pk),
        token=instance.token.key,
        active=instance.providers.exists(),
    )
print("CUBE_BMC " + json.dumps(result))
