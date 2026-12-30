"""Loaded by Portal's fixed directory bridge in the authentik transaction."""


def role_mapping(admin_group):
    # The application binding already requires the device-specific login group.
    # Only direct membership of this exact admin group elevates the response.
    value = '"H=4"'
    if admin_group is not None:
        from uuid import UUID
        uid = str(UUID(str(admin_group.pk)))
        value = f'"H=4" if user.groups.filter(pk="{uid}").exists() else "H=3"'
    return f'''define_attribute(vendor_code=58, vendor_name="ADTest", attribute_name="group",
                 attribute_code=1, attribute_type="string")
role = {value}
packet["ADTest-group"] = role
if role == "H=4":
    packet["Service-Type"] = 6
return packet'''


def valid_bmc_origin(origin):
    """Portal resolves the name on the host. RADIUS uses only the pinned /32."""
    from re import fullmatch
    if not isinstance(origin, str):
        return False
    match = fullmatch(r"https://([a-z0-9.-]{1,253})(?::([1-9][0-9]{0,4}))?", origin)
    if not match or int(match[2] or 443) > 65535:
        return False
    labels = match[1].split(".")
    if len(labels) < 2 or fullmatch(r"[0-9]+|0x[0-9a-f]*", labels[-1]):
        return False
    return all(fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
               for label in labels)


def cube_bmc(app, group, secret, outpost_id, admin_group=None):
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
        or not valid_bmc_origin(app.get("origin"))
        or group.name != "cube-" + name
        or group.attributes.get("CUBE_INSTANCE") != app["instance"]
    ):
        raise PermissionError()
    if app.get("adminGroup") or admin_group is not None:
        if (admin_group is None or admin_group.name != group.name + "-admins"
                or app.get("adminGroup") != admin_group.name
                or admin_group.attributes.get("CUBE_INSTANCE") != app["instance"]
                or admin_group.is_superuser):
            raise PermissionError()
    expression = role_mapping(admin_group)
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
        if mapping.expression != expression:
            mapping.expression = expression
            mapping.save(update_fields=["expression"])
            outpost.save()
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
        expression=expression,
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
