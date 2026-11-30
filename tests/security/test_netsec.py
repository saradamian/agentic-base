"""Outbound request safety.

An agent that fetches a URL for a user is a request-forgery primitive unless something checks the
target. Inside a cluster the reachable set includes the scheduler API, cloud metadata endpoints,
and every internal service on the network.
"""

import ipaddress

import pytest

from agentic_base.security import netsec


def test_a_public_address_literal_is_allowed() -> None:
    assert netsec.is_url_safe("https://93.184.216.34/x")[0]


def test_a_loopback_address_is_refused() -> None:
    ok, reason = netsec.is_url_safe("http://127.0.0.1:80/admin")

    assert not ok
    assert "disallowed address" in reason


@pytest.mark.parametrize(
    "host", ["10.0.0.5", "192.168.1.1", "172.16.0.1", "169.254.169.254", "[::1]"]
)
def test_private_link_local_and_metadata_addresses_are_refused(host: str) -> None:
    """169.254.169.254 is the cloud metadata endpoint and the usual target of these attacks."""
    assert not netsec.is_url_safe(f"http://{host}/")[0]


@pytest.mark.parametrize(
    "host",
    ["100.64.0.0", "100.100.100.200", "100.127.255.255", "[fec0::1]", "[feff::1]"],
)
def test_an_address_that_is_not_globally_routable_is_refused(host: str) -> None:
    """Shared address space (RFC 6598) holds a cloud metadata service and carrier-grade NAT.
    IPv6 site-local is deprecated, and Python still counts it as global."""
    ok, reason = netsec.is_url_safe(f"http://{host}/")

    assert not ok
    assert "disallowed address" in reason


@pytest.mark.parametrize(
    "host", ["93.184.216.34", "1.2.3.4", "[2606:4700::1111]", "[2001:4860:4860::8888]"]
)
def test_a_globally_routable_address_is_allowed(host: str) -> None:
    assert netsec.is_url_safe(f"https://{host}/")[0]


def test_a_name_resolving_into_shared_address_space_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(
        netsec, "resolve", lambda host: [ipaddress.ip_address("100.100.100.200")]
    )

    ok, reason = netsec.is_url_safe("https://metadata.example.com/")

    assert not ok
    assert "disallowed address" in reason


def test_a_non_http_scheme_is_refused() -> None:
    ok, reason = netsec.is_url_safe("file:///etc/passwd")

    assert not ok
    assert "scheme" in reason


def test_credentials_in_the_authority_are_refused() -> None:
    """A URL carrying a credential is either an exfiltration path or a mistake."""
    ok, reason = netsec.is_url_safe("https://user:secret@example.com/")

    assert not ok
    assert "credentials" in reason


def test_an_unusual_port_is_refused() -> None:
    ok, reason = netsec.is_url_safe("https://example.com:6443/api", resolve_dns=False)

    assert not ok
    assert "port 6443" in reason


def test_an_empty_hostname_is_refused() -> None:
    assert not netsec.is_url_safe("https:///path")[0]


def test_a_name_resolving_to_a_private_address_is_refused(monkeypatch) -> None:
    """The usual bypass: a public name pointing at an internal address."""
    monkeypatch.setattr(
        netsec, "resolve", lambda host: [ipaddress.ip_address("10.1.2.3")]
    )

    ok, reason = netsec.is_url_safe("https://sneaky.example.com/")

    assert not ok
    assert "disallowed address" in reason


def test_a_name_that_does_not_resolve_is_refused_rather_than_allowed(
    monkeypatch,
) -> None:
    """A check that could not run must not report a pass."""
    monkeypatch.setattr(netsec, "resolve", lambda host: [])

    ok, reason = netsec.is_url_safe("https://nowhere.example.com/")

    assert not ok
    assert "could not resolve" in reason


def test_a_name_resolving_only_to_public_addresses_is_allowed(monkeypatch) -> None:
    monkeypatch.setattr(
        netsec, "resolve", lambda host: [ipaddress.ip_address("93.184.216.34")]
    )

    assert netsec.is_url_safe("https://example.com/")[0]


def test_every_resolved_address_is_checked_not_only_the_first(monkeypatch) -> None:
    """A host with one public and one private address is still a way in."""
    monkeypatch.setattr(
        netsec,
        "resolve",
        lambda host: [
            ipaddress.ip_address("93.184.216.34"),
            ipaddress.ip_address("10.0.0.1"),
        ],
    )

    assert not netsec.is_url_safe("https://mixed.example.com/")[0]


def test_validate_url_raises_for_an_unsafe_target() -> None:
    with pytest.raises(netsec.URLSafetyError):
        netsec.validate_url("http://127.0.0.1/")


def test_validate_url_is_silent_for_a_safe_target() -> None:
    netsec.validate_url("https://93.184.216.34/")  # returns nothing; it must not raise


# --- fetching -------------------------------------------------------------------------------

import httpx  # noqa: E402

from agentic_base.security.netsec import (  # noqa: E402
    FetchResult,
    open_checked,
    pin_target,
    safe_fetch_text,
)


def _client(handler) -> httpx.Client:
    """A client whose transport is a function, so no socket is ever opened."""
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def _public(monkeypatch) -> None:
    monkeypatch.setattr(
        netsec, "resolve", lambda h: [ipaddress.ip_address("93.184.216.34")]
    )


def test_pinning_connects_to_the_address_while_still_addressing_the_host() -> None:
    """The check and the connection must reach the same machine.

    Resolving twice lets a host answer the first lookup with a public address and the second with
    a private one, so the fetch goes to the address that was actually approved.
    """
    target = pin_target("https://example.com/a/b?c=1", "93.184.216.34")

    assert target.connect_url == "https://93.184.216.34/a/b?c=1"
    assert target.host_header == "example.com"
    assert target.sni_hostname == "example.com"


def test_pinning_preserves_a_non_default_port() -> None:
    target = pin_target("https://example.com:443/x", "93.184.216.34")

    assert target.connect_url == "https://93.184.216.34:443/x"
    assert target.host_header == "example.com:443"


def test_pinning_brackets_an_ipv6_address() -> None:
    target = pin_target("https://example.com/x", "2606:2800:220:1:248:1893:25c8:1946")

    assert target.connect_url.startswith("https://[2606:")


def test_pinning_keeps_the_hostname_for_certificate_validation() -> None:
    """Connecting by address without this would fail, or worse be silenced by disabling checks."""
    assert pin_target("https://example.com/", "1.2.3.4").sni_hostname == "example.com"


def test_a_fetch_returns_the_body(monkeypatch) -> None:
    _public(monkeypatch)
    client = _client(
        lambda r: httpx.Response(
            200, text="hello", headers={"content-type": "text/plain"}
        )
    )

    result = safe_fetch_text("https://example.com/", client=client)

    assert isinstance(result, FetchResult)
    assert result.content == "hello"
    assert result.content_type == "text/plain"


def test_the_request_carries_the_original_host_not_the_address(monkeypatch) -> None:
    _public(monkeypatch)
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["host"] = request.headers.get("host", "")
        seen["url"] = str(request.url)
        return httpx.Response(200, text="ok")

    safe_fetch_text("https://example.com/p", client=_client(handler))

    assert seen["host"] == "example.com"
    assert "93.184.216.34" in seen["url"]


def test_a_redirect_to_an_internal_address_is_refused(monkeypatch) -> None:
    """A permitted first hop redirecting inward is the same attack with one more step."""

    def _resolve(host: str):
        return [
            ipaddress.ip_address(
                "93.184.216.34" if host == "example.com" else "10.0.0.5"
            )
        ]

    monkeypatch.setattr(netsec, "resolve", _resolve)
    client = _client(
        lambda r: httpx.Response(302, headers={"location": "https://internal.test/"})
    )

    with pytest.raises(netsec.URLSafetyError, match="disallowed address"):
        safe_fetch_text("https://example.com/", client=client)


def test_a_redirect_loop_stops_at_the_hop_limit(monkeypatch) -> None:
    _public(monkeypatch)
    client = _client(
        lambda r: httpx.Response(302, headers={"location": "https://example.com/n"})
    )

    with pytest.raises(netsec.URLSafetyError, match="redirects"):
        safe_fetch_text("https://example.com/", max_redirects=2, client=client)


def test_a_redirect_without_a_location_is_refused(monkeypatch) -> None:
    _public(monkeypatch)

    with pytest.raises(netsec.URLSafetyError, match="location"):
        safe_fetch_text(
            "https://example.com/", client=_client(lambda r: httpx.Response(302))
        )


def test_the_body_is_capped(monkeypatch) -> None:
    """An unbounded read is a memory exhaustion the caller never asked for."""
    _public(monkeypatch)
    client = _client(lambda r: httpx.Response(200, text="x" * 5000))

    result = safe_fetch_text("https://example.com/", max_bytes=100, client=client)

    assert len(result.content) == 100


class _CountingStream(httpx.SyncByteStream):
    """A body of a hundred kilobyte chunks that counts how many were asked for."""

    def __init__(self) -> None:
        self.yielded = 0

    def __iter__(self):
        for _ in range(100):
            self.yielded += 1
            yield b"x" * 1000


def test_the_cap_bounds_what_is_fetched_and_not_only_what_is_kept(monkeypatch) -> None:
    """`read()` then a slice pulled the whole body into memory before the cap applied."""
    _public(monkeypatch)
    stream = _CountingStream()
    client = _client(lambda r: httpx.Response(200, stream=stream))

    result = safe_fetch_text("https://example.com/", max_bytes=2500, client=client)

    assert len(result.content) == 2500
    assert stream.yielded == 3


def test_an_unsafe_url_is_refused_before_anything_is_opened() -> None:
    """Validation comes first, so a refused URL never reaches the network layer."""

    def explode(request: httpx.Request) -> httpx.Response:
        raise AssertionError(
            "a request was made for a URL that should have been refused"
        )

    with pytest.raises(netsec.URLSafetyError):
        safe_fetch_text("http://127.0.0.1/", client=_client(explode))


def test_a_non_success_response_raises(monkeypatch) -> None:
    _public(monkeypatch)

    with pytest.raises(httpx.HTTPStatusError):
        safe_fetch_text(
            "https://example.com/", client=_client(lambda r: httpx.Response(404))
        )


# --- the streamed fetch ---------------------------------------------------------------------


def test_a_streamed_fetch_yields_the_response_before_its_body_is_read(
    monkeypatch,
) -> None:
    """A caller can refuse a file from its headers and read a large one in chunks."""
    _public(monkeypatch)
    megabyte = b"x" * (1024 * 1024)
    client = _client(
        lambda r: httpx.Response(
            200,
            headers={"content-length": str(2 * 1024 * 1024)},
            content=iter([megabyte, megabyte]),
        )
    )

    with open_checked("https://example.com/big.tar.gz", client=client) as response:
        declared = int(response.headers["content-length"])
        chunks = [len(c) for c in response.iter_bytes(chunk_size=1024 * 1024)]

    assert declared == 2 * 1024 * 1024
    assert chunks == [1024 * 1024, 1024 * 1024]


def test_a_streamed_fetch_connects_to_the_checked_address_and_keeps_the_host(
    monkeypatch,
) -> None:
    _public(monkeypatch)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"ok")

    with open_checked("https://example.com/p", client=_client(handler)) as response:
        response.read()

    (request,) = seen
    assert request.url.host == "93.184.216.34"
    assert request.headers["host"] == "example.com"
    assert request.extensions["sni_hostname"] == "example.com"


def test_a_name_whose_second_lookup_is_internal_only_is_refused_not_handed_to_the_client(
    monkeypatch,
) -> None:
    """validate_url resolved the name twice and passed it; the pinning lookup then saw internal
    addresses only. The empty list used to read as "an address literal, nothing to pin", and the
    request went out under the hostname for the client to resolve once more."""
    public, internal = (
        ipaddress.ip_address("93.184.216.34"),
        ipaddress.ip_address("10.0.0.5"),
    )
    answers = iter([[public], [public], [internal]])
    monkeypatch.setattr(netsec, "resolve", lambda h: next(answers, []))
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, content=b"internal")

    with (
        pytest.raises(netsec.URLSafetyError, match="no longer resolves"),
        open_checked("https://example.com/x", client=_client(handler)),
    ):
        pass

    assert seen == []


def test_a_client_that_follows_redirects_on_its_own_is_still_checked_at_every_hop(
    monkeypatch,
) -> None:
    """The check relied on the caller building the client with follow_redirects=False."""
    _public(monkeypatch)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.host == "169.254.169.254":
            return httpx.Response(200, content=b"metadata")
        return httpx.Response(
            302, headers={"location": "http://169.254.169.254/latest/meta-data"}
        )

    following = httpx.Client(
        transport=httpx.MockTransport(handler), follow_redirects=True
    )
    with (
        pytest.raises(netsec.URLSafetyError),
        open_checked("https://example.com/src.tar.gz", client=following),
    ):
        pass

    assert "169.254.169.254" not in seen


def test_a_streamed_fetch_refuses_a_redirect_to_an_internal_address_without_requesting_it(
    monkeypatch,
) -> None:
    _public(monkeypatch)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("host", ""))
        return httpx.Response(
            302, headers={"location": "http://169.254.169.254/latest/meta-data"}
        )

    with (
        pytest.raises(netsec.URLSafetyError),
        open_checked("https://example.com/src.tar.gz", client=_client(handler)),
    ):
        pass

    assert seen == ["example.com"]


def test_a_streamed_fetch_reports_the_url_of_the_final_hop_with_its_hostname(
    monkeypatch,
) -> None:
    _public(monkeypatch)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/first":
            return httpx.Response(
                302, headers={"location": "https://cdn.example.net/second"}
            )
        return httpx.Response(200, content=b"ok")

    with open_checked("https://example.com/first", client=_client(handler)) as response:
        final = response.extensions["checked_url"]

    assert final == "https://cdn.example.net/second"


def test_a_streamed_fetch_stops_at_the_hop_limit(monkeypatch) -> None:
    _public(monkeypatch)
    client = _client(
        lambda r: httpx.Response(302, headers={"location": "https://example.com/loop"})
    )

    with (
        pytest.raises(netsec.URLSafetyError, match="redirects"),
        open_checked("https://example.com/loop", client=client, max_redirects=3),
    ):
        pass


def test_a_streamed_fetch_closes_the_response_when_the_block_ends(monkeypatch) -> None:
    _public(monkeypatch)
    client = _client(lambda r: httpx.Response(200, content=iter([b"a", b"b"])))

    with open_checked("https://example.com/", client=client) as response:
        assert not response.is_closed

    assert response.is_closed
