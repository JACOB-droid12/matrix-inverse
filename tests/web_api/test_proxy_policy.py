"""Exercise the deployed Uvicorn proxy policy with trusted and forged peers."""
import asyncio
import json
from pathlib import Path

from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

def container_proxy_policy():
    dockerfile = Path("deploy/Dockerfile").read_text()
    command = json.loads(next(line[4:] for line in dockerfile.splitlines() if line.startswith("CMD ")))
    enabled = "--no-proxy-headers" not in command
    trusted = command[command.index("--forwarded-allow-ips") + 1] if "--forwarded-allow-ips" in command else "127.0.0.1"
    return enabled, trusted

def client_address(peer, forwarded):
    enabled, trusted = container_proxy_policy()
    observed = []
    async def app(scope, receive, send):
        observed.append(scope["client"][0])
    configured = ProxyHeadersMiddleware(app, trusted_hosts=trusted) if enabled else app
    scope = {"type": "http", "client": (peer, 443), "scheme": "http", "headers": [(b"x-forwarded-for", forwarded.encode())]}
    asyncio.run(configured(scope, None, None))
    return observed[0]

def test_two_visitors_through_the_private_edge_have_distinct_addresses():
    first = client_address("172.30.82.2", "198.51.100.1")
    second = client_address("172.30.82.2", "198.51.100.2")
    assert first == "198.51.100.1"
    assert second == "198.51.100.2"

def test_untrusted_peer_cannot_choose_a_visitor_address():
    assert client_address("172.30.82.4", "198.51.100.99") == "172.30.82.4"

def test_forged_preceding_address_does_not_replace_the_edge_observed_client():
    assert client_address("172.30.82.2", "198.51.100.99, 203.0.113.7") == "203.0.113.7"
