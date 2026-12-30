"""Networks in which the app may contact cameras without manual configuration."""

from __future__ import annotations

import logging
import os
from ipaddress import IPv4Interface, IPv4Network
from typing import Any

import httpx

logger = logging.getLogger(__name__)

PRIVATE_NETWORKS = (
    IPv4Network("10.0.0.0/8"),
    IPv4Network("172.16.0.0/12"),
    IPv4Network("192.168.0.0/16"),
)
# The Supervisor always uses this network for itself and the installed apps.
CONTAINER_NETWORK = IPv4Network("172.30.32.0/23")


def home_networks(info: dict[str, Any]) -> list[str]:
    """Return the private IPv4 networks Home Assistant itself is connected to."""
    docker = IPv4Interface(info["docker"]["address"]).network
    networks = []
    for interface in info["interfaces"]:
        if not interface["connected"]:
            continue
        for address in (interface.get("ipv4") or {}).get("address") or []:
            network = IPv4Interface(address).network
            # Other apps are reachable in the container network. They are not cameras.
            if network.overlaps(docker) or not any(
                network.subnet_of(private) for private in PRIVATE_NETWORKS
            ):
                continue
            if str(network) not in networks:
                networks.append(str(network))
    return networks


def detect() -> list[str] | None:
    """Ask the Supervisor for the home network. None means that it gave no usable answer."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return None
    try:
        response = httpx.get(
            "http://supervisor/network/info",
            headers={"Authorization": f"Bearer {token}"},
            timeout=1.5,
            follow_redirects=False,
            trust_env=False,
        )
        response.raise_for_status()
        return home_networks(response.json()["data"])
    except (httpx.HTTPError, AttributeError, KeyError, TypeError, ValueError) as exc:
        # The answer describes the home network, so only the kind of failure is logged.
        logger.warning("Camera network detection failed: %s", type(exc).__name__)
        return None
