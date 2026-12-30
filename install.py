"""Install the optional local BMC integration. No per-device input or credentials."""

import argparse
from uuid import UUID
import json
import os
import re
import subprocess
import tempfile
from ipaddress import IPv4Address
from pathlib import Path
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parent
STATE = Path("/etc/cube-bmc")
PLUGIN = Path("/usr/local/lib/cube-bmc")
SITE = Path("/etc/cube-policy/bmc.json")


def validate(cfg):
    if not isinstance(cfg, dict) or set(cfg) != {
        "server",
        "port",
        "listen",
        "listen_port",
        "image",
        "authentik",
        "ca_file",
        "network",
    }:
        raise ValueError("检查配置键")
    for field in ("listen", "server"):
        ip = IPv4Address(str(cfg[field]))
        if (
            ip.is_loopback
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_link_local
            or int(ip) < 2**24
        ):
            raise ValueError(field)
    for field in ("port", "listen_port"):
        if type(cfg[field]) is not int or not 1 <= cfg[field] <= 65535:
            raise ValueError(field)
    if not re.fullmatch(
        r"ghcr\.io/goauthentik/radius:[\w.-]+(@sha256:[a-f0-9]{64})?", cfg["image"]
    ):
        raise ValueError("image")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", cfg["network"]) or cfg[
        "network"
    ] in ("host", "none"):
        raise ValueError("network")
    if (
        not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]{1,5})?", cfg["authentik"])
        or urlsplit(cfg["authentik"]).port == 0
    ):
        raise ValueError("authentik")
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", cfg["ca_file"]):
        raise ValueError("ca_file")


def write(path, value, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
        f.write(value)
        os.fchmod(f.fileno(), mode)
    os.replace(f.name, path)


def compose(cfg, outpost):
    uid = str(UUID(outpost))
    return {
        "services": {
            "radius": {
                "image": cfg["image"],
                "container_name": f"cube-bmc-{uid}-radius",
                "labels": {"org.cube.instance": uid},
                "restart": "unless-stopped",
                "logging": {
                    "driver": "json-file",
                    "options": {"max-size": "50m", "max-file": "5"},
                },
                "env_file": ["radius.env"],
                "environment": {
                    "TZ": "Asia/Shanghai",
                    "AUTHENTIK_HOST": cfg["authentik"],
                    "SSL_CERT_FILE": "/cube.crt",
                },
                "volumes": [cfg["ca_file"] + ":/cube.crt:ro"],
                "ports": [f"{cfg['listen']}:{cfg['listen_port']}:1812/udp"],
            }
        },
        "networks": {"default": {"external": True, "name": cfg["network"]}},
    }


def install(cfg):
    if (
        os.geteuid() != 0
        or not SITE.parent.is_dir()
        or not Path(cfg["ca_file"]).is_file()
    ):
        raise SystemExit("请在已安装 Portal 的管理机上用 root 执行，检查 ca_file")
    subprocess.run(
        ["docker", "network", "inspect", cfg["network"]],
        stdout=subprocess.DEVNULL,
        check=True,
    )
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    PLUGIN.mkdir(mode=0o755, parents=True, exist_ok=True)
    os.chmod(PLUGIN, 0o755)
    result = subprocess.run(
        ["docker", "compose", "-p", "auth", "exec", "-T", "server", "python", "-"],
        input=(ROOT / "bootstrap.py").read_text(),
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    entry = json.loads(
        next(l[9:] for l in result.stdout.splitlines() if l.startswith("CUBE_BMC "))
    )
    if not re.fullmatch(r"[A-Za-z0-9_-]+", entry["token"]):
        raise ValueError("unexpected outpost token format")
    write(STATE / "radius.env", "AUTHENTIK_TOKEN=" + entry["token"] + "\n")
    write(STATE / "compose.yaml", yaml.safe_dump(compose(cfg, entry["outpost"])))
    command = ["docker", "compose", "-p", "cube-bmc-radius"]
    if entry["active"]:
        subprocess.run(
            [*command, "up", "-d", "--wait", "--wait-timeout", "90"],
            cwd=STATE,
            check=True,
        )
    else:
        subprocess.run([*command, "create"], cwd=STATE, check=True)
        subprocess.run([*command, "stop", "-t", "3"], cwd=STATE, check=True)
    write(PLUGIN / "runtime.py", (ROOT / "runtime.py").read_text(), 0o644)
    write(PLUGIN / "directory.py", (ROOT / "directory.py").read_text(), 0o644)
    write(
        SITE,
        json.dumps(
            dict(server=cfg["server"], port=cfg["port"], outpost=entry["outpost"])
        ),
        0o644,
    )
    print("Cube BMC 已安装。请在门户登记设备。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    config = yaml.safe_load(args.config.read_text())
    validate(config)
    if args.check:
        print("配置格式正确")
    else:
        os.umask(0o077)
        install(config)
