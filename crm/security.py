"""Security helpers: CSP header, cache rate limiting, webhook SSRF guard."""
import hashlib
import hmac
import ipaddress
import json
import socket
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.cache import cache


class ContentSecurityPolicyMiddleware:
    """Adds a Content-Security-Policy header (NX-04).

    Policy is env-overridable via CONTENT_SECURITY_POLICY; set
    CSP_REPORT_ONLY=True to observe before enforcing. The public capture
    form is embeddable by design, so it alone gets frame-ancestors *.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        policy = getattr(settings, "CONTENT_SECURITY_POLICY", "")
        if policy:
            if request.path.startswith("/capture/"):
                policy = policy.replace("frame-ancestors 'none'", "frame-ancestors *")
            header = ("Content-Security-Policy-Report-Only"
                      if getattr(settings, "CSP_REPORT_ONLY", False)
                      else "Content-Security-Policy")
            response.setdefault(header, policy)
        return response


# ---- rate limiting (NX-10): fixed-window counters in the Django cache ----
def _client_ip(request):
    # Only trust X-Forwarded-For when explicitly configured behind a proxy
    # that overwrites it; otherwise the header is attacker-controlled.
    if getattr(settings, "TRUST_X_FORWARDED_FOR", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def rate_limit_hit(request, action, identity=""):
    """Record one attempt; return True if the limit is now exceeded."""
    limits = getattr(settings, "RATE_LIMITS", {})
    limit, window = limits.get(action, (10, 300))
    key = "ratelimit:%s:%s:%s" % (action, _client_ip(request), identity.lower()[:80])
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=window)
        count = 1
    return count > limit


def rate_limit_exceeded(request, action, identity=""):
    limits = getattr(settings, "RATE_LIMITS", {})
    limit, _window = limits.get(action, (10, 300))
    key = "ratelimit:%s:%s:%s" % (action, _client_ip(request), identity.lower()[:80])
    return (cache.get(key) or 0) >= limit


def rate_limit_clear(request, action, identity=""):
    key = "ratelimit:%s:%s:%s" % (action, _client_ip(request), identity.lower()[:80])
    cache.delete(key)


# ---- webhook SSRF guard (NX-07) ----
class WebhookURLError(ValueError):
    pass


def validate_webhook_url(url):
    """Return the parsed URL or raise WebhookURLError.

    https only (http allowed solely for localhost in DEBUG), no embedded
    credentials, standard ports only, and every resolved address must be
    a global IP — private, loopback, link-local (incl. cloud metadata
    169.254.169.254), multicast and reserved ranges are blocked.
    """
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise WebhookURLError("Webhook URL must be a valid https URL.")
    if parsed.username or parsed.password:
        raise WebhookURLError("Webhook URL must not contain credentials.")
    host = parsed.hostname.lower()
    allow_private = getattr(settings, "WEBHOOK_ALLOW_PRIVATE", False) and settings.DEBUG
    if parsed.scheme == "http" and not (allow_private and host in ("localhost", "127.0.0.1")):
        raise WebhookURLError("Webhook URL must use https.")
    try:
        port = parsed.port
    except ValueError:
        raise WebhookURLError("Webhook URL has an invalid port.")
    if port is not None and port not in (80, 443):
        raise WebhookURLError("Webhook URL must use port 80 or 443.")
    if host in ("localhost",) or host.endswith(".local") or host.endswith(".internal"):
        if not allow_private:
            raise WebhookURLError("Webhook URL host is not allowed.")
        return parsed
    try:
        infos = socket.getaddrinfo(host, port or 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        raise WebhookURLError("Webhook URL host could not be resolved.")
    if not infos:
        raise WebhookURLError("Webhook URL host could not be resolved.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global and not allow_private:
            raise WebhookURLError("Webhook URL resolves to a non-public address and was blocked.")
    return parsed


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise WebhookURLError("Webhook redirects are not followed.")


def ping_webhook(webhook):
    """Manual ping only — no event delivery is claimed (NX-07).

    Re-validates the URL at send time, refuses redirects, and signs the
    body with an HMAC derived from the server secret so receivers that
    are given the signature scheme can detect tampering in transit logs.
    Returns the HTTP status code, or 0 when unreachable/blocked.
    """
    validate_webhook_url(webhook.url)
    body = json.dumps({"event": webhook.event, "source": "nexora",
                       "ping": True}).encode()
    key = hashlib.sha256(
        ("%s:webhook:%s:%s" % (settings.SECRET_KEY, webhook.tenant_id, webhook.pk)).encode()
    ).digest()
    signature = hmac.new(key, body, hashlib.sha256).hexdigest()
    req = urllib.request.Request(
        webhook.url, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "X-Nexora-Signature": "sha256=" + signature,
                 "X-Nexora-Event": webhook.event})
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
