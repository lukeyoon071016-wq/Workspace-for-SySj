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


class SourceHTTPS:
    def __init__(self):
        self.context = None

    def open(self, request, timeout):
        try:
            return urllib.request.urlopen(request, timeout=timeout, context=self.context)
        except urllib.error.URLError as exc:
            if (sys.platform != "win32" or self.context is not None
                    or os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR")
                    or not isinstance(exc.reason, ssl.SSLCertVerificationError)
                    or getattr(exc.reason, "verify_code", None) != 10):  # X509_V_ERR_CERT_HAS_EXPIRED
                raise
        # Retry once with trusted roots only. A genuinely expired server
        # certificate or a hostname mismatch still fails verification.
        context = windows_root_context()
        response = urllib.request.urlopen(request, timeout=timeout, context=context)
        self.context = context
        return response
