"""Bounded public website retrieval for explicit destination enrichment.

No proxy, cookie jar, authentication, JavaScript execution or automatic crawling.
Each request, including robots.txt and redirects, resolves and pins a public IP.
"""
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPSConnection, HTTPException
import ipaddress
import re
import socket
import ssl
from threading import Timer
from time import monotonic
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser


USER_AGENT = "Tourguide/1.0"
MAX_BODY = 2 * 1024 * 1024
MAX_ROBOTS = 64 * 1024
MAX_REDIRECTS = 3
REQUEST_BUDGET = 25
SOCKET_TIMEOUT = 5


class UnsafeWebsiteURL(ValueError):
    """Invalid, non-public or otherwise forbidden website target."""


class WebsiteUnavailable(RuntimeError):
    """Retrieval could not be completed; this says nothing about the business."""


@dataclass(frozen=True)
class WebsiteResponse:
    status: int
    headers: dict
    body: bytes


def normalize_url(value):
    if not isinstance(value, str) or not value or len(value) > 2048 or any(
            ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch == "\\" for ch in value):
        raise UnsafeWebsiteURL("Enter an absolute public HTTP or HTTPS website URL")
    try:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None or parts.password is not None:
            raise ValueError
        expected_port = 443 if parts.scheme == "https" else 80
        if parts.port not in (None, expected_port):
            raise ValueError
        host = parts.hostname.rstrip(".")
        if not host or "%" in host:
            raise ValueError
        # IDNA encodes international domains while retaining the TLS hostname.
        try:
            address = ipaddress.ip_address(host)
            host = address.compressed
            authority = f"[{host}]" if address.version == 6 else host
        except ValueError:
            host = host.encode("idna").decode("ascii").lower()
            if not re.fullmatch(r"[a-z0-9.-]+", host) or "." not in host:
                raise ValueError
            authority = host
        path = quote(parts.path or "/", safe="/:@!$&'()*+,;=-._~%")
        query = quote(parts.query, safe="/?:@!$&'()*+,;=-._~%")
        return urlunsplit((parts.scheme, authority, path, query, ""))
    except (ValueError, UnicodeError) as exc:
        raise UnsafeWebsiteURL("Use a public HTTP(S) website without credentials or non-standard ports") from exc


def _is_public(address):
    ip = ipaddress.ip_address(address)
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            return _is_public(ip.ipv4_mapped)
        # Avoid transition mechanisms that can encapsulate an IPv4 target.
        if ip.sixtofour is not None or ip.teredo is not None or any(
                ip in ipaddress.ip_network(net) for net in ("64:ff9b::/96", "64:ff9b:1::/48")):
            return False
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved
            and not ip.is_unspecified and not ip.is_loopback and not ip.is_link_local
            and not getattr(ip, "is_site_local", False))


def _public_addresses(host, port):
    try:
        entries = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise WebsiteUnavailable("Website hostname could not be resolved") from exc
    addresses = []
    for family, _, _, _, sockaddr in entries:
        if family not in (socket.AF_INET, socket.AF_INET6):
            raise UnsafeWebsiteURL("Website resolved to an unsupported address")
        try:
            ip = ipaddress.ip_address(sockaddr[0])
        except ValueError as exc:
            raise UnsafeWebsiteURL("Website resolved to an invalid address") from exc
        if not _is_public(ip):
            raise UnsafeWebsiteURL("Website resolves to a private or non-public network address")
        if (family, sockaddr) not in addresses:
            addresses.append((family, sockaddr))
    if not addresses:
        raise WebsiteUnavailable("Website hostname has no usable addresses")
    return addresses


def _remaining(deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise WebsiteUnavailable("Website retrieval timed out")
    return min(remaining, SOCKET_TIMEOUT)


def _connect_pinned(addresses, deadline):
    last_error = None
    for family, sockaddr in addresses:
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.settimeout(_remaining(deadline))
            sock.connect(sockaddr)
            return sock
        except (OSError, WebsiteUnavailable) as exc:
            sock.close()
            last_error = exc
    raise WebsiteUnavailable("Could not connect to the website") from last_error


class _PinnedHTTPConnection(HTTPConnection):
    def __init__(self, host, port, addresses, deadline):
        super().__init__(host, port, timeout=_remaining(deadline))
        self._addresses = addresses
        self._deadline = deadline

    def connect(self):
        self.sock = _connect_pinned(self._addresses, self._deadline)


class _PinnedHTTPSConnection(HTTPSConnection):
    def __init__(self, host, port, addresses, deadline):
        super().__init__(host, port, timeout=_remaining(deadline), context=ssl.create_default_context())
        self._addresses = addresses
        self._deadline = deadline

    def connect(self):
        sock = _connect_pinned(self._addresses, self._deadline)
        try:
            sock.settimeout(_remaining(self._deadline))
            # Preserve hostname verification and SNI despite connecting by IP.
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def _interrupt(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _get(url, deadline, limit, content_types):
    parts = urlsplit(url)
    host, port = parts.hostname, 443 if parts.scheme == "https" else 80
    addresses = _public_addresses(host, port)
    cls = _PinnedHTTPSConnection if parts.scheme == "https" else _PinnedHTTPConnection
    connection = cls(host, port, addresses, deadline)
    response = None
    watchdog = None
    try:
        path = parts.path + ("?" + parts.query if parts.query else "")
        connection.request("GET", path, headers={
            "User-Agent": USER_AGENT, "Accept": ", ".join(content_types),
            "Accept-Encoding": "identity", "Connection": "close",
        })
        # HTTPConnection may detach its socket from the response when it closes.
        # Keep a reference for bounded reads until the response is closed.
        sock = connection.sock
        if sock is not None:
            # Inactivity timeouts alone do not bound a slow-drip HTTP header.
            # Interrupt the underlying connection at the retrieval deadline.
            watchdog = Timer(max(0, deadline - monotonic()), _interrupt, (sock,))
            watchdog.daemon = True
            watchdog.start()
        response = connection.getresponse()
        headers = {key.lower(): value for key, value in response.getheaders()}
        if response.status != 200:
            return WebsiteResponse(response.status, headers, b"")
        media_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type not in content_types:
            raise WebsiteUnavailable("Website did not return a supported document type")
        if headers.get("content-encoding", "identity").strip().lower() != "identity":
            raise WebsiteUnavailable("Website returned compressed content; retrieval stopped")
        length = headers.get("content-length")
        if length is not None and (not length.isdecimal() or int(length) > limit):
            raise WebsiteUnavailable("Website response exceeds the download limit")
        chunks, size = [], 0
        while True:
            timeout = _remaining(deadline)
            if sock is not None:
                # Some connection-close responses detach the socket; in that
                # case the original per-operation timeout still applies.
                try:
                    sock.settimeout(timeout)
                except OSError:
                    pass
            chunk = response.read1(min(65536, limit + 1 - size))
            if not chunk:
                break
            size += len(chunk)
            if size > limit:
                raise WebsiteUnavailable("Website response exceeds the download limit")
            chunks.append(chunk)
        if length is not None and size != int(length):
            raise WebsiteUnavailable("Website returned an incomplete document")
        return WebsiteResponse(response.status, headers, b"".join(chunks))
    except (OSError, HTTPException, ValueError) as exc:
        # Do not expose upstream socket errors, credentials or raw response data.
        raise WebsiteUnavailable("Website connection or response failed") from exc
    finally:
        if watchdog is not None:
            watchdog.cancel()
        if response is not None:
            response.close()
        connection.close()


def _follow(url, deadline, limit, content_types, before=None):
    target = normalize_url(url)
    seen = set()
    for _ in range(MAX_REDIRECTS + 1):
        if target in seen:
            raise WebsiteUnavailable("Website redirect loop")
        seen.add(target)
        if before is not None:
            before(target)
        result = _get(target, deadline, limit, content_types)
        if result.status not in (301, 302, 303, 307, 308):
            return target, result
        if not result.headers.get("location"):
            raise WebsiteUnavailable("Website redirect has no destination")
        next_url = normalize_url(urljoin(target, result.headers["location"]))
        if target.startswith("https:") and next_url.startswith("http:"):
            raise UnsafeWebsiteURL("Website redirects HTTPS to insecure HTTP")
        target = next_url
    raise WebsiteUnavailable("Website returned too many redirects")


def _decode(response):
    charset = re.search(r"charset\s*=\s*['\"]?([a-zA-Z0-9._-]+)", response.headers.get("content-type", ""), re.I)
    try:
        return response.body.decode(charset[1] if charset else "utf-8", errors="replace")
    except (LookupError, UnicodeError):
        return response.body.decode("utf-8", errors="replace")


def fetch_html(url):
    """Return final public URL and HTML; check robots policy for each page origin."""
    deadline = monotonic() + REQUEST_BUDGET
    robots_by_origin = {}

    def check_robots(target):
        parts = urlsplit(target)
        origin = urlunsplit((parts.scheme, parts.netloc, "", "", ""))
        if origin not in robots_by_origin:
            _, result = _follow(origin + "/robots.txt", deadline, MAX_ROBOTS, ("text/plain",))
            if result.status in (404, 410):
                robots_by_origin[origin] = None
            elif result.status == 200:
                robots = RobotFileParser()
                robots.set_url(origin + "/robots.txt")
                robots.parse(_decode(result).splitlines())
                robots_by_origin[origin] = robots
            else:
                raise WebsiteUnavailable("Website robots policy could not be checked")
        robots = robots_by_origin[origin]
        if robots is not None and not robots.can_fetch(USER_AGENT, target):
            raise WebsiteUnavailable("Website robots policy disallows retrieval of this page")

    final, response = _follow(url, deadline, MAX_BODY, ("text/html", "application/xhtml+xml"), check_robots)
    if response.status != 200:
        raise WebsiteUnavailable(f"Website returned HTTP {response.status}; business status is unknown")
    return final, _decode(response)
