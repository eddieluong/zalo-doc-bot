"""Shared HTTP client settings."""
import httpx

import config


def transport():
    """Some home networks have a broken IPv6 route (requests hang forever); bind to IPv4 when FORCE_IPV4."""
    return httpx.HTTPTransport(local_address="0.0.0.0") if config.FORCE_IPV4 else None


def client(timeout: float = 60) -> httpx.Client:
    return httpx.Client(transport=transport(), timeout=timeout, follow_redirects=True)
