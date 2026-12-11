"""Where the language model may run: only on our own infrastructure.

Customer data must never reach an outside AI service. Every call to the model goes through model_url(), which
resolves the host in LLM_BASE_URL and refuses it unless every address it points to is private, loopback or
link-local (this machine, the office or data-centre network, a Docker network). A public address such as a hosted
AI provider is refused, whatever the settings say: there is deliberately no switch to allow it.

Redirects are refused too (see open_model), so an internal address cannot bounce the request to the internet.
"""

import ipaddress
import socket
import urllib.parse
import urllib.request

from django.conf import settings


class OutsideNetwork(ValueError):
    """The model address is not on our own network. The message is safe to show on screen."""


def _is_internal(ip):
    address = ipaddress.ip_address(ip.split("%")[0])  # drop an IPv6 zone like fe80::1%eth0
    return address.is_private or address.is_loopback or address.is_link_local


def model_url(path):
    """The full URL for `path` on the model server, after checking the server is internal."""
    base = (settings.LLM_BASE_URL or "").strip().rstrip("/")
    parts = urllib.parse.urlparse(base)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise OutsideNetwork("LLM_BASE_URL is not a valid http(s) address.")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise OutsideNetwork(f"The AI server {parts.hostname} could not be found.") from exc
    if not infos or not all(_is_internal(info[4][0]) for info in infos):
        raise OutsideNetwork(f"The AI server {parts.hostname} is outside the company network. Lumina only uses a "
                             "model running on our own servers, so customer data never leaves them.")
    return base + "/" + path.lstrip("/")


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise OutsideNetwork("The AI server tried to redirect the request. Redirects are not followed.")


_opener = urllib.request.build_opener(_NoRedirects)


def open_model(request, timeout):
    """urlopen for the model server, with redirects refused."""
    return _opener.open(request, timeout=timeout)
