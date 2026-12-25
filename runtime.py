"""Fixed commands for the root-owned cube-directory bridge. No caller-supplied flags."""

import json
import socket
import subprocess
import time
from pathlib import Path

from uuid import UUID


def container():
    uid = UUID(json.loads(Path("/etc/cube-policy/bmc.json").read_text())["outpost"])
    return f"cube-bmc-{uid}-radius"


def docker(*args):
    return subprocess.run(
        ["/usr/bin/docker", *args], capture_output=True, timeout=7, text=True
    )


def status():
    result = docker(
        "inspect",
        "--format",
        '{{index .Config.Labels "com.docker.compose.project"}} {{.State.Status}}',
        container(),
    )
    project, _, state = result.stdout.strip().partition(" ")
    if result.returncode or project != "cube-bmc-radius":
        raise RuntimeError("BMC container is missing or not owned by Cube")
    return state


def ready():
    try:
        if not Path(__file__).with_name("directory.py").is_file():
            return False
        state = status()
        if state == "running":
            return docker("exec", container(), "/radius", "healthcheck").returncode == 0
        if state not in {"created", "exited"}:
            return False
        # Catch port conflicts before publishing a new policy revision.
        result = docker(
            "inspect", "--format", "{{json .HostConfig.PortBindings}}", container()
        )
        (binding,) = json.loads(result.stdout)["1812/udp"]
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind((binding["HostIp"], int(binding["HostPort"])))
        return True
    except (
        RuntimeError,
        OSError,
        KeyError,
        ValueError,
        TypeError,
        subprocess.TimeoutExpired,
    ):
        return False


def reconcile(wanted):
    state = status()
    if not wanted:
        if state not in {"created", "exited"}:
            docker("stop", "--time", "3", container()).check_returncode()
        if status() not in {"created", "exited"}:
            raise RuntimeError("RADIUS listener is still running")
        return
    if state in {"created", "exited"}:
        docker("start", container()).check_returncode()
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if docker("exec", container(), "/radius", "healthcheck").returncode == 0:
            return
        time.sleep(0.5)
    raise RuntimeError("RADIUS did not become healthy")
