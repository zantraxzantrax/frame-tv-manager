"""Verify that an incoming /alexa request genuinely came from Amazon Alexa.

A custom skill hosted on your own HTTPS endpoint (as opposed to AWS Lambda) is
responsible for validating every request itself, otherwise anyone who finds the
URL could drive your TV. This implements Amazon's documented check:

  https://developer.amazon.com/docs/custom-skills/host-a-custom-skill-as-a-web-service.html

Steps: validate the signature-certificate URL points at Amazon's S3 bucket,
download and sanity-check the signing certificate (validity window + the
echo-api.amazon.com SAN + chain linkage), then verify the request body's
RSA-SHA1 signature with that certificate. The caller additionally checks the
request timestamp and the skill's applicationId against the parsed JSON.

Depends only on `cryptography`. Raises AlexaVerifyError on any problem; the
caller must then return HTTP 400 and take no action.
"""
import base64
import datetime
import posixpath
import ssl
import urllib.parse
import urllib.request

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.x509.oid import ExtensionOID

ECHO_SAN = "echo-api.amazon.com"
MAX_SKEW = 150  # seconds, per Amazon's spec

_cert_cache = {}  # cert-chain URL -> [leaf, ...intermediates, root]


class AlexaVerifyError(Exception):
    """Raised when a request cannot be proven to come from Alexa."""


def _check_cert_url(url):
    p = urllib.parse.urlparse(url)
    if p.scheme.lower() != "https":
        raise AlexaVerifyError("cert url is not https")
    if (p.hostname or "").lower() != "s3.amazonaws.com":
        raise AlexaVerifyError("cert url host is not s3.amazonaws.com")
    if p.port not in (None, 443):
        raise AlexaVerifyError("cert url port is not 443")
    path = posixpath.normpath(urllib.parse.unquote(p.path))
    if not path.startswith("/echo.api/"):
        raise AlexaVerifyError("cert url path is not under /echo.api/")


def _split_pem(pem):
    certs, chunk = [], b""
    for line in pem.splitlines(keepends=True):
        chunk += line
        if b"-----END CERTIFICATE-----" in line:
            certs.append(x509.load_pem_x509_certificate(chunk))
            chunk = b""
    if not certs:
        raise AlexaVerifyError("no certificates in chain")
    return certs


def _load_chain(url):
    if url not in _cert_cache:
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(url, timeout=10, context=ctx) as r:
            _cert_cache[url] = _split_pem(r.read())
    return _cert_cache[url]


def _not_valid_window(cert):
    # cryptography >=42 deprecates the naive accessors in favour of *_utc
    nb = getattr(cert, "not_valid_before_utc", None)
    na = getattr(cert, "not_valid_after_utc", None)
    if nb is None:
        nb = cert.not_valid_before.replace(tzinfo=datetime.timezone.utc)
        na = cert.not_valid_after.replace(tzinfo=datetime.timezone.utc)
    return nb, na


def _validate_chain(certs):
    now = datetime.datetime.now(datetime.timezone.utc)
    leaf = certs[0]
    nb, na = _not_valid_window(leaf)
    if not (nb <= now <= na):
        raise AlexaVerifyError("signing certificate is expired or not yet valid")
    try:
        san = leaf.extensions.get_extension_for_oid(
            ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value
        dns = san.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        dns = []
    if ECHO_SAN not in dns:
        raise AlexaVerifyError("certificate is not for " + ECHO_SAN)
    for child, parent in zip(certs, certs[1:]):
        try:
            parent.public_key().verify(
                child.signature, child.tbs_certificate_bytes,
                padding.PKCS1v15(), child.signature_hash_algorithm)
        except Exception as e:  # noqa: BLE001
            raise AlexaVerifyError("certificate chain is broken: %s" % e)
    return leaf


def verify(headers, body_bytes):
    """Raise AlexaVerifyError unless `body_bytes` is a genuine Alexa request.

    `headers` is anything with a case-insensitive .get (Flask's request.headers
    qualifies). `body_bytes` must be the raw request body, exactly as received.
    """
    sig_url = headers.get("SignatureCertChainUrl")
    signature = headers.get("Signature")
    if not sig_url or not signature:
        raise AlexaVerifyError("missing Signature / SignatureCertChainUrl header")
    _check_cert_url(sig_url)
    leaf = _validate_chain(_load_chain(sig_url))
    try:
        leaf.public_key().verify(
            base64.b64decode(signature), body_bytes,
            padding.PKCS1v15(), hashes.SHA1())  # Alexa signs with RSA-SHA1
    except Exception as e:  # noqa: BLE001
        raise AlexaVerifyError("request signature does not match body: %s" % e)


def check_timestamp(ts_iso):
    """Raise AlexaVerifyError if the request timestamp is missing or too old
    (guards against replay of a captured request)."""
    if not ts_iso:
        raise AlexaVerifyError("request has no timestamp")
    try:
        ts = datetime.datetime.fromisoformat(ts_iso.replace("Z", "+00:00"))
    except ValueError as e:
        raise AlexaVerifyError("bad timestamp: %s" % e)
    now = datetime.datetime.now(datetime.timezone.utc)
    if abs((now - ts).total_seconds()) > MAX_SKEW:
        raise AlexaVerifyError("request timestamp is outside the allowed window")
