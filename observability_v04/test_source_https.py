"""Offline regression tests for the Windows certificate-chain retry."""
import os
import ssl
import unittest
import urllib.error
from unittest.mock import patch

from source_https import SourceHTTPS, windows_root_context


def verification_error(code):
    reason = ssl.SSLCertVerificationError("certificate verification failed")
    reason.verify_code = code
    return urllib.error.URLError(reason)


class SourceHTTPSTests(unittest.TestCase):
    def test_root_store_keeps_hostname_and_certificate_checks(self):
        cert = ssl.create_default_context().get_ca_certs(binary_form=True)[0]
        entries = [(cert, "x509_asn", {ssl.Purpose.SERVER_AUTH.oid}),
                   (b"ignored", "x509_asn", {ssl.Purpose.CLIENT_AUTH.oid})]
        with patch("ssl.enum_certificates", create=True, return_value=entries) as store:
            context = windows_root_context()
            store.assert_called_once_with("ROOT")
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(context.get_ca_certs(binary_form=True), [cert])

    @patch.dict(os.environ, {"SSL_CERT_FILE":"", "SSL_CERT_DIR":""})
    @patch("source_https.sys.platform", "win32")
    @patch("source_https.windows_root_context")
    @patch("urllib.request.urlopen")
    def test_retry_once_and_reuse_only_for_this_download(self, request, roots):
        request.side_effect = [verification_error(10), "first", "second", "other"]
        client = SourceHTTPS()
        self.assertEqual(client.open("https://example.org", 45), "first")
        self.assertEqual(client.open("https://example.org", 45), "second")
        self.assertEqual(SourceHTTPS().open("https://example.org", 45), "other")
        contexts = [call.kwargs["context"] for call in request.call_args_list]
        self.assertEqual(contexts, [None, roots.return_value, roots.return_value, None])
        roots.assert_called_once_with()

    @patch.dict(os.environ, {"SSL_CERT_FILE":"", "SSL_CERT_DIR":""})
    @patch("source_https.windows_root_context")
    def test_reject_expired_server_and_preserve_custom_trust(self, roots):
        for platform, code, custom, calls in [
            ("win32", 10, "", 2), ("win32", 62, "", 1),
            ("win32", 10, "custom.pem", 1), ("linux", 10, "", 1)
        ]:
            with self.subTest(platform=platform, code=code, custom=custom), \
                    patch("source_https.sys.platform", platform), \
                    patch.dict(os.environ, SSL_CERT_FILE=custom), \
                    patch("urllib.request.urlopen", side_effect=verification_error(code)) as request:
                with self.assertRaises(urllib.error.URLError):
                    SourceHTTPS().open("https://example.org", 30)
                self.assertEqual(request.call_count, calls)
        roots.assert_called_once_with()
