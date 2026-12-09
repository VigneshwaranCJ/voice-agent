"""External business database / API adapters.

Phase 1 provides secure storage + connectivity tests. Phase 3 adds query tools that run admin-defined,
parameterised, read-only queries through these adapters.
"""

import asyncio
import ipaddress
import socket
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from app.core.config import get_settings


class BlockedHost(ValueError):
    pass


async def check_host(host: str | None) -> None:
    """Refuse hosts that resolve to this server or its private network, outside development.

    A business admin chooses the address, and the test runs from our server: without this check it could reach the
    cloud metadata service (169.254.169.254), localhost-only admin ports or other tenants' internal services.
    ALLOW_PRIVATE_INTEGRATION_HOSTS=true allows private addresses (on-premise installs whose databases are internal).
    """
    s = get_settings()
    if not s.is_production:
        return
    if not host:
        raise BlockedHost("Missing host")
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, host, None)
    except OSError:
        raise BlockedHost(f"Can't resolve {host}") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
            raise BlockedHost("That address belongs to the server itself and can't be used")
        if ip.is_private and not s.allow_private_integration_hosts:
            raise BlockedHost("Private network addresses aren't allowed (set ALLOW_PRIVATE_INTEGRATION_HOSTS on "
                              "self-hosted installs)")


async def _guarded(host: str | None, test) -> tuple[bool, str]:
    try:
        await check_host(host)
    except BlockedHost as e:
        return False, str(e)
    return await test()


class ConnectionAdapter(Protocol):
    async def test(self) -> tuple[bool, str]: ...


class PostgresAdapter:
    def __init__(self, cfg: dict):
        self.dsn = cfg.get("dsn") or (
            f"postgresql://{cfg['user']}:{cfg['password']}@{cfg['host']}:{cfg.get('port', 5432)}/{cfg['database']}")

    async def test(self) -> tuple[bool, str]:
        return await _guarded(urlsplit(self.dsn).hostname, self._test)

    async def _test(self) -> tuple[bool, str]:
        import asyncpg

        try:
            conn = await asyncio.wait_for(asyncpg.connect(self.dsn), timeout=8)
            version = await conn.fetchval("select version()")
            await conn.close()
            return True, str(version)[:120]
        except Exception as e:
            return False, f"{type(e).__name__}: {str(e)[:200]}"


class MySQLAdapter:
    def __init__(self, cfg: dict):
        self.cfg = cfg

    async def test(self) -> tuple[bool, str]:
        return await _guarded(self.cfg.get("host"), self._test)

    async def _test(self) -> tuple[bool, str]:
        try:
            import aiomysql  # optional dependency
        except ImportError:
            return False, "MySQL driver (aiomysql) not installed on this server"
        try:
            conn = await asyncio.wait_for(aiomysql.connect(
                host=self.cfg["host"], port=int(self.cfg.get("port", 3306)), user=self.cfg["user"],
                password=self.cfg["password"], db=self.cfg["database"]), timeout=8)
            conn.close()
            return True, "Connected"
        except Exception as e:
            return False, f"{type(e).__name__}: {str(e)[:200]}"


class RestApiAdapter:
    def __init__(self, cfg: dict):
        self.base_url = cfg["base_url"].rstrip("/")
        self.health_path = cfg.get("health_path", "/")
        self.headers = {}
        if cfg.get("api_key"):
            self.headers[cfg.get("api_key_header", "Authorization")] = cfg["api_key"]

    async def test(self) -> tuple[bool, str]:
        return await _guarded(urlsplit(self.base_url).hostname, self._test)

    async def _test(self) -> tuple[bool, str]:
        try:
            # No redirects: a public URL must not bounce the request to an internal address.
            async with httpx.AsyncClient(timeout=8, follow_redirects=False) as c:
                r = await c.get(f"{self.base_url}{self.health_path}", headers=self.headers)
            return r.status_code < 400, f"HTTP {r.status_code}"
        except Exception as e:
            return False, f"{type(e).__name__}: {str(e)[:200]}"


def adapter_for(kind: str, cfg: dict) -> ConnectionAdapter:
    return {"postgresql": PostgresAdapter, "mysql": MySQLAdapter, "rest_api": RestApiAdapter}[kind](cfg)
