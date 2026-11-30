"""Outbound request safety.

An agent that fetches a URL on behalf of a user is a server-side request forgery primitive
unless something checks the target first. Inside a cluster the blast radius includes the
scheduler API, cloud metadata endpoints and every internal service on the network.

Checks applied, in order: the scheme, credentials smuggled into the authority, the port, and
then the addresses the host resolves to. Resolution matters because a public name can point at
a private address, which is the usual way these checks are bypassed.

Validating and then fetching separately is not enough on its own. Between the check and the
connection the name is resolved a second time, so a host can answer the first lookup with a public
address and the second with a private one. `safe_fetch_text` closes that by connecting to the
address that was actually approved, carrying the original hostname in the Host header and in the
TLS server name so certificate validation still targets the real host.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from agentic_base.limits import get_limits

if TYPE_CHECKING:
    import httpx

ALLOWED_SCHEMES = frozenset({"http", "https"})
DEFAULT_ALLOWED_PORTS = frozenset({80, 443})

IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


class URLSafetyError(Exception):
    """A URL failed validation and must not be fetched."""


def is_disallowed_ip(ip: IpAddress) -> bool:
    """Whether *ip* is an address that no outbound agent request may reach.

    Every address that is not globally routable is refused. So is the IPv6 site-local range,
    fec0::/10: RFC 3879 deprecated it, and Python still counts it as global.
    """
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or not ip.is_global
        or (isinstance(ip, ipaddress.IPv6Address) and ip.is_site_local)
    )


def resolve(hostname: str) -> list[IpAddress]:
    """Every distinct address a hostname resolves to, or an empty list if it does not resolve."""
    try:
        infos = socket.getaddrinfo(hostname, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
    except socket.gaierror:
        return []
    seen: set[str] = set()
    out: list[IpAddress] = []
    for *_, sockaddr in infos:
        raw = str(sockaddr[0])
        if raw in seen:
            continue
        seen.add(raw)
        try:
            out.append(ipaddress.ip_address(raw))
        except ValueError:
            continue
    return out


def is_url_safe(
    url: str,
    *,
    allowed_ports: frozenset[int] = DEFAULT_ALLOWED_PORTS,
    resolve_dns: bool = True,
) -> tuple[bool, str]:
    """Return whether the URL may be fetched, and why if it may not.

    Never raises. A failure to resolve is treated as unsafe, because a check that could not run
    must not report a pass.
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        return False, "malformed URL"

    if parsed.scheme not in ALLOWED_SCHEMES:
        return False, f"disallowed scheme: {parsed.scheme!r}"
    if parsed.username or parsed.password:
        return False, "credentials in the URL authority are not allowed"

    host = (parsed.hostname or "").lower().strip("[]")
    if not host:
        return False, "empty hostname"

    try:
        port = parsed.port
    except ValueError:
        return False, "malformed port"
    if port is not None and port not in allowed_ports:
        return False, f"port {port} not allowed"

    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if is_disallowed_ip(literal):
            return False, f"disallowed address: {literal}"
        return True, "ok"

    if not resolve_dns:
        return True, "ok"

    addresses = resolve(host)
    if not addresses:
        return False, f"could not resolve {host!r}"
    for ip in addresses:
        if is_disallowed_ip(ip):
            return False, f"{host!r} resolves to a disallowed address: {ip}"
    return True, "ok"


def validate_url(
    url: str,
    *,
    allowed_ports: frozenset[int] = DEFAULT_ALLOWED_PORTS,
    resolve_dns: bool = True,
) -> None:
    """Raise URLSafetyError if the URL must not be fetched."""
    safe, reason = is_url_safe(
        url, allowed_ports=allowed_ports, resolve_dns=resolve_dns
    )
    if not safe:
        raise URLSafetyError(reason)


# --- fetching -----------------------------------------------------------------------------


@dataclass(frozen=True)
class PinnedTarget:
    """Where to connect, and how to keep the request addressed to the original host."""

    connect_url: str
    host_header: str
    sni_hostname: str


@dataclass(frozen=True)
class FetchResult:
    url: str
    """The final URL after any redirects."""

    content_type: str
    content: str


def pin_target(url: str, address: str) -> PinnedTarget:
    """Rewrite a URL to connect to a specific address while still addressing the original host.

    The hostname is preserved in the Host header and as the TLS server name, so certificate
    validation is unaffected. This is what makes the fetch reach the address that was checked
    rather than whatever the name resolves to a second time.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().strip("[]")
    port = f":{parsed.port}" if parsed.port else ""
    literal = f"[{address}]" if ":" in address else address
    rest = parsed.path or "/"
    if parsed.query:
        rest = f"{rest}?{parsed.query}"
    return PinnedTarget(
        connect_url=f"{parsed.scheme}://{literal}{port}{rest}",
        host_header=f"{host}{port}",
        sni_hostname=host,
    )


@contextmanager
def open_checked(
    url: str,
    *,
    client: Any,
    max_redirects: int | None = None,
    allowed_ports: frozenset[int] = DEFAULT_ALLOWED_PORTS,
    headers: dict[str, str] | None = None,
) -> Iterator[httpx.Response]:
    """Open a URL for reading as a stream, with every hop checked and pinned.

    The response is yielded before its body is read, so a caller can refuse an oversized file
    from its headers and read a large one in chunks. Every redirect target is validated and pinned
    in turn, because a permitted first hop that redirects to an internal address is the same
    attack with one more step. The response is closed when the block ends. Its
    `extensions["checked_url"]` is the URL of the final hop, with the hostname rather than the
    pinned address.

    Raises `URLSafetyError` when any hop fails validation. *client* is an `httpx.Client`; the
    caller owns it, so one client can serve many fetches. Each hop is sent with redirects turned
    off whatever the client's own setting, so a client built with ``follow_redirects=True``
    cannot carry a request past this check.
    """
    import httpx

    hops = (
        max_redirects if max_redirects is not None else get_limits().fetch_max_redirects
    )
    validate_url(url, allowed_ports=allowed_ports)
    current = url
    for _ in range(hops + 1):
        validate_url(current, allowed_ports=allowed_ports)
        host = _hostname(current)
        if _is_address(host):
            # An address literal: validate_url already checked it, nothing to pin.
            request_url, request_headers, extensions = current, dict(headers or {}), {}
        else:
            addresses = [ip for ip in resolve(host) if not is_disallowed_ip(ip)]
            if not addresses:
                # The lookup that validate_url passed and this one disagree: a name that now
                # answers with internal addresses only, or none. Handing the name to the client
                # would let it resolve a third time and connect wherever that lands.
                raise URLSafetyError(
                    f"{host} no longer resolves to an address that may be fetched"
                )
            target = pin_target(current, str(addresses[0]))
            request_url = target.connect_url
            request_headers = {**(headers or {}), "Host": target.host_header}
            extensions = {"sni_hostname": target.sni_hostname}

        request = client.build_request(
            "GET", request_url, headers=request_headers, extensions=extensions
        )
        response = client.send(request, stream=True, follow_redirects=False)
        if response.is_redirect:
            location = response.headers.get("location", "")
            response.close()
            if not location:
                raise URLSafetyError("redirect without a location")
            current = str(httpx.URL(current).join(location))
            continue
        # The URL this hop was fetched under, with the hostname, not the pinned address.
        response.extensions["checked_url"] = current
        try:
            yield response
        finally:
            response.close()
        return

    raise URLSafetyError(f"more than {hops} redirects")


def safe_fetch_text(
    url: str,
    *,
    timeout_s: int | None = None,
    max_bytes: int | None = None,
    max_redirects: int | None = None,
    allowed_ports: frozenset[int] = DEFAULT_ALLOWED_PORTS,
    headers: dict[str, str] | None = None,
    client: Any = None,
) -> FetchResult:
    """Fetch a URL as text with the address pinned to the one that was validated.

    The checks are those of `open_checked`. Raises `URLSafetyError` when any hop fails
    validation, and `httpx.HTTPStatusError` on a non-success response.

    `client` exists so a caller can supply a transport. Nothing is opened before the first URL has
    been validated, so a refused URL never reaches the network layer at all.
    """
    import httpx

    limits = get_limits()
    timeout = timeout_s if timeout_s is not None else limits.fetch_timeout_s
    cap = max_bytes if max_bytes is not None else limits.fetch_max_bytes

    validate_url(url, allowed_ports=allowed_ports)

    owned = client is None
    if owned:
        client = httpx.Client(follow_redirects=False, timeout=timeout)
    try:
        with open_checked(
            url,
            client=client,
            max_redirects=max_redirects,
            allowed_ports=allowed_ports,
            headers=headers,
        ) as response:
            response.raise_for_status()
            body = _read_up_to(response, cap)
            return FetchResult(
                url=response.extensions["checked_url"],
                content_type=response.headers.get("content-type", ""),
                content=body.decode(response.encoding or "utf-8", errors="replace"),
            )
    finally:
        if owned:
            client.close()


def _read_up_to(response: Any, cap: int) -> bytes:
    """At most *cap* bytes of the body, read as they arrive. ``read()`` then a slice pulled the
    whole body into memory first, so the cap bounded what was kept and not what was fetched."""
    chunks: list[bytes] = []
    size = 0
    for chunk in response.iter_bytes():
        chunks.append(chunk)
        size += len(chunk)
        if size >= cap:
            break
    return b"".join(chunks)[:cap]


def _is_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _hostname(url: str) -> str:
    return (urlparse(url).hostname or "").lower().strip("[]")
