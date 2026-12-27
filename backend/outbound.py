"""
Requests to addresses that an institution typed in: calendars, webhooks, mail, voice and AI servers.

Such an address must never lead this server to its own neighbours, where there are databases, the cloud
provider's keys and other people's services. So the address is checked before, a redirect is checked again or
not followed, and before anything is sent it is checked where the connection really arrived.

A server that belongs to the institution itself (DEPLOY_MODE onprem or byoc) may reach the network around it.
"""

import http.client
import ipaddress
import os
import socket
import urllib.parse
import urllib.request
from typing import Any, Union

from backend.config import normalize_deploy_mode
from backend.core import PermissionDeniedError

IP = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]
THIS_COMPUTER = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1", "metadata.google.internal"})  # nosec B104 - refused, not listened on


NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _inner(ip: IP) -> IP:
    """The IPv4 address that an IPv6 address only wraps. Networks without IPv4, such as many mobile ones, wrap every address like that."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in NAT64:
            return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        return ip.ipv4_mapped or ip.sixtofour or ip
    return ip


def refused(ip: IP, service: bool = False) -> bool:
    """Whether this server may not connect there. `service`: a voice or AI server, which can run on the same computer."""
    ip = _inner(ip)
    if ip.is_loopback:
        return not (own_server() and service)
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return True
    return not ip.is_global and not own_server()


def check_address(url: str, service: bool = False) -> None:
    """Raises if the address is not a web address, or leads to where this server may not go."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Please enter the whole address. It starts with https:// or http://.")
    host = parsed.hostname.lower()
    if host in THIS_COMPUTER and not (service and not refused(ipaddress.ip_address("127.0.0.1"), service=True)):
        raise PermissionDeniedError(f"The address {host} is not allowed: it points to this server itself.")
    try:
        if refused(ipaddress.ip_address(host), service):
            raise PermissionDeniedError(f"The address {host} is not allowed: it is an internal one.")
        return
    except ValueError:
        pass  # a name
    try:
        found = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror:
        return  # nobody there; the request itself will say so
    if any(refused(ipaddress.ip_address(info[4][0]), service) for info in found):
        raise PermissionDeniedError(f"The address {host} is not allowed: it leads to an internal one.")


class _Redirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, service: bool) -> None:
        self.service = service

    def redirect_request(self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        if req.get_method() != "GET":
            return None  # a message, a recording or a key goes only to the address it was meant for
        check_address(newurl, self.service)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check_reached(sock: Any, host: str, service: bool = False) -> None:
    """The same for an open connection: a name can lead somewhere else than a moment ago."""
    if refused(ipaddress.ip_address(sock.getpeername()[0].partition("%")[0]), service):
        sock.close()
        raise PermissionDeniedError(f"The address {host} is not allowed: it leads to an internal one.")


def _connection(kind: Any, service: bool) -> Any:
    class Checked(kind):
        def connect(self) -> None:
            super().connect()
            check_reached(self.sock, self.host, service)

    return Checked


class _Http(urllib.request.HTTPHandler):
    def __init__(self, service: bool) -> None:
        super().__init__()
        self.service = service

    def http_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(http.client.HTTPConnection if _by_proxy(req) else _connection(http.client.HTTPConnection, self.service), req)


class _Https(urllib.request.HTTPSHandler):
    def __init__(self, service: bool) -> None:
        super().__init__()
        self.service = service

    def https_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(http.client.HTTPSConnection if _by_proxy(req) else _connection(http.client.HTTPSConnection, self.service), req)


def _by_proxy(req: urllib.request.Request) -> bool:
    """The connection goes to the proxy that whoever runs this server set up, and the proxy goes to the address."""
    return req.host != urllib.parse.urlparse(req.full_url).netloc


def urlopen(request: Union[str, urllib.request.Request], timeout: float, service: bool = False) -> Any:
    """Like urllib.request.urlopen, for an address that somebody typed in."""
    check_address(request if isinstance(request, str) else request.full_url, service)
    opener = urllib.request.build_opener(_Redirects(service), _Http(service), _Https(service))
    return opener.open(request, timeout=timeout)


def own_server() -> bool:
    return normalize_deploy_mode(os.getenv("DEPLOY_MODE") or os.getenv("DEPLOYMENT_MODE") or "") != "saas"


def address_of(host: str, port: int) -> str:
    """The number address to connect to, for connections that are not web requests. On their own server the database may be on the same computer."""
    try:
        found = [str(info[4][0]) for info in socket.getaddrinfo(host.strip("[]"), port, type=socket.SOCK_STREAM)]
    except UnicodeError as exc:
        raise socket.gaierror(f"{host} is not known") from exc
    for address in found:
        if refused(ipaddress.ip_address(address.partition("%")[0]), service=True):
            raise PermissionDeniedError(f"The address {host} is not allowed: it leads to an internal one.")
    return found[0]
