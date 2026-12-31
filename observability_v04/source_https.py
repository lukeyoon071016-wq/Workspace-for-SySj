"""Verified HTTPS for the TU Wien downloads, scoped to one acquisition."""
import os
import ssl
import sys
import urllib.error
import urllib.request


def windows_root_context():
    # CPython also loads the Windows CA store, which may contain an expired
    # intermediate that shadows the valid chain sent by the server.
    roots = [
        ssl.DER_cert_to_PEM_cert(cert)
        for cert, encoding, trust in ssl.enum_certificates("ROOT")
        if encoding == "x509_asn" and (trust is True or ssl.Purpose.SERVER_AUTH.oid in trust)
    ]
    if not roots:
        raise ssl.SSLError("No Windows roots trusted for server authentication")
    return ssl.create_default_context(cadata="".join(roots))


class _DirectResponse(urllib.request.HTTPErrorProcessor):
    # urllib's redirect handler drains the entire body before following Location.
    # Let the range reader inspect every status without any implicit body reads.
    def http_response(self, request, response):
        return response

    https_response = http_response


def _open(request, timeout, context):
    if isinstance(request, urllib.request.Request) and request.has_header("Range"):
        if request.type != "https":
            raise ValueError("range requests require HTTPS")
        opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=context), _DirectResponse())
        return opener.open(request, timeout=timeout)
    return urllib.request.urlopen(request, timeout=timeout, context=context)


class SourceHTTPS:
    def __init__(self):
        self.context = None

    def open(self, request, timeout):
        try:
            return _open(request, timeout, self.context)
        except urllib.error.URLError as exc:
            if (sys.platform != "win32" or self.context is not None
                    or os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR")
                    or not isinstance(exc.reason, ssl.SSLCertVerificationError)
                    or getattr(exc.reason, "verify_code", None) != 10):  # X509_V_ERR_CERT_HAS_EXPIRED
                raise
        # Retry once with trusted roots only. A genuinely expired server
        # certificate or a hostname mismatch still fails verification.
        context = windows_root_context()
        response = _open(request, timeout, context)
        self.context = context
        return response
