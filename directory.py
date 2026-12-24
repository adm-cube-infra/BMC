"""Loaded by Portal's fixed directory bridge in the authentik transaction."""


def cube_bmc(app, group, secret, outpost_id):
    from ipaddress import IPv4Address
    from re import fullmatch

    from authentik.core.models import Application
    from authentik.flows.models import Flow
    from authentik.outposts.models import Outpost
    from authentik.policies.models import PolicyBinding
    from authentik.providers.radius.models import (
        RadiusProvider,
        RadiusProviderPropertyMapping,
    )

    name = app["id"]
    ip = str(IPv4Address(app["radiusIp"]))
    if (
        not fullmatch(r"bmc[0-9a-f]{20}", name)
        or not fullmatch(r"[A-Z2-7]{24}", secret)
        or app["origin"] != "https://" + ip
        or group.name != "cube-" + name
        or group.attributes.get("CUBE_INSTANCE") != app["instance"]
    ):
        raise PermissionError()
    outpost = Outpost.objects.select_for_update().get(
        pk=outpost_id, type="radius", name="Cube BMC", service_connection=None
    )
    provider = RadiusProvider.objects.select_for_update().filter(name=name).first()
    target = Application.objects.select_for_update().filter(slug=name).first()
    mapping = RadiusProviderPropertyMapping.objects.filter(name=name).first()
    if provider or target or mapping:
        if (
            not provider
            or not target
            or not mapping
            or target.provider_id != provider.pk
            or list(provider.property_mappings.values_list("pk", flat=True))
            != [mapping.pk]
            or not outpost.providers.filter(pk=provider.pk).exists()
            or not PolicyBinding.objects.filter(
                target=target, group=group, order=0
            ).exists()
            or PolicyBinding.objects.filter(target=target).count() != 1
        ):
            raise PermissionError()

    # A disabled or pending device has an empty group. Keep the scoped group so
    # Portal can reconcile the tombstone and verify membership removal.
    if app["phase"] == "removed":
        if provider:
            outpost.providers.remove(provider)
            target.delete()
            provider.delete()
            mapping.delete()
            outpost.save()
        return {"ok": True}

    if provider:
        if provider.client_networks != ip + "/32" or provider.shared_secret != secret:
            if app["phase"] not in ("maintenance","disabled","ready"):
                raise ValueError("Enter maintenance before changing RADIUS")
            if RadiusProvider.objects.filter(outpost=outpost,client_networks=ip+"/32").exclude(pk=provider.pk).exists():
                raise ValueError("Duplicate RADIUS client")
            provider.shared_secret=secret
            provider.client_networks=ip+"/32"
            provider.save(update_fields=["shared_secret","client_networks"])
            outpost.save()
        if target.name != "BMC · " + ip:
            target.name = "BMC · " + ip
            target.save(update_fields=["name"])
        return {"ok": True}

    if RadiusProvider.objects.filter(
        outpost=outpost, client_networks=ip + "/32"
    ).exists():
        raise ValueError("Duplicate RADIUS client")
    mapping = RadiusProviderPropertyMapping.objects.create(
        name=name,
        expression="""define_attribute(vendor_code=58, vendor_name="ADTest", attribute_name="group",
                 attribute_code=1, attribute_type="string")
packet["ADTest-group"] = "H=4"
packet["Service-Type"] = 6
return packet""",
    )
    provider = RadiusProvider.objects.create(
        name=name,
        shared_secret=secret,
        client_networks=ip + "/32",
        mfa_support=False,
        authorization_flow=Flow.objects.get(slug="default-authentication-flow"),
        invalidation_flow=Flow.objects.get(slug="default-provider-invalidation-flow"),
    )
    provider.property_mappings.add(mapping)
    target = Application.objects.create(
        name="BMC · " + ip, slug=name, provider=provider, meta_hide=True
    )
    PolicyBinding.objects.create(target=target, order=0, group=group)
    outpost.providers.add(provider)
    outpost.save()
    return {"ok": True}
