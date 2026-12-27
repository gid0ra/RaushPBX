"""Phone and management networks: input rules and address checks."""

import time

import pytest
from starlette.requests import Request

from rpbx import networks
from rpbx.auth.deps import client_ip
from rpbx.errors import AppError


def test_parse_networks():
    parsed = networks.parse_networks([" 192.168.1.5/24 ", "", "10.20.0.0/16", "198.51.100.7"])
    # A host address with a prefix means its network; order is kept; no prefix = one address.
    assert networks.as_strings(parsed) == ["192.168.1.0/24", "10.20.0.0/16", "198.51.100.7/32"]
    # Neighbours do not overlap.
    assert len(networks.parse_networks(["10.0.0.0/24", "10.0.1.0/24"])) == 2


@pytest.mark.parametrize(
    ("values", "code"),
    [
        ([], "network.empty"),
        (["", "  "], "network.empty"),
        (["office"], "network.invalid_subnet"),
        (["192.168.1.0/33"], "network.invalid_subnet"),
        (["192.168.1.0/24\npermit = 0.0.0.0/0"], "network.invalid_subnet"),
        (["127.0.0.0/8"], "network.invalid_subnet"),
        (["224.0.0.0/8"], "network.invalid_subnet"),
        (["0.0.0.0/0"], "network.too_wide"),
        (["fd00::/64"], "network.ipv6_not_supported"),
        (["192.168.1.0/24", "2001:db8::1"], "network.ipv6_not_supported"),
        (["192.168.0.0/16", "192.168.1.0/24"], "network.overlap"),
        (["192.168.1.0/24", "192.168.1.9/24"], "network.overlap"),
        ([f"10.0.{n}.0/24" for n in range(networks.MAX_NETWORKS + 1)], "network.too_many"),
    ],
)
def test_parse_networks_refuses(values, code):
    with pytest.raises(AppError) as exc:
        networks.parse_networks(values)
    assert exc.value.code == code


def test_contains_and_local():
    nets = networks.parse_networks(["192.168.1.0/24", "10.20.0.0/16"])
    assert networks.contains(nets, "10.20.3.4") and networks.contains(nets, "192.168.1.255")
    assert not networks.contains(nets, "192.168.2.1")
    assert not networks.contains(nets, "::1") and not networks.contains(nets, None)
    assert networks.is_local("127.0.0.1") and networks.is_local("::1")
    assert not networks.is_local("192.168.1.1")


def test_env_value_is_taken_as_it_is():
    assert networks.as_strings(networks._from_env("192.168.1.7/24")) == ["192.168.1.0/24"]
    assert networks._from_env("") == [] and networks._from_env("nonsense") == []


def test_pending_runs_out():
    nets = networks.parse_networks(["10.0.0.0/8"])
    assert networks.Pending("a", nets, time.time() + 30).active
    over = networks.Pending("a", nets, time.time() - 1)
    assert not over.active and over.seconds_left == 0


@pytest.mark.parametrize(
    ("peer", "header", "expected"),
    [
        ("127.0.0.1", None, "127.0.0.1"),
        ("127.0.0.1", "192.168.1.20", "192.168.1.20"),
        ("127.0.0.1", "::ffff:192.168.1.20", "192.168.1.20"),
        ("127.0.0.1", "nonsense", "127.0.0.1"),
        ("192.168.1.66", "127.0.0.1", "192.168.1.66"),  # only the web server is believed
        ("testclient", "192.168.1.20", "testclient"),
    ],
)
def test_client_ip(peer, header, expected):
    headers = [(b"x-real-ip", header.encode())] if header else []
    assert client_ip(Request({"type": "http", "client": (peer, 1), "headers": headers})) == expected
