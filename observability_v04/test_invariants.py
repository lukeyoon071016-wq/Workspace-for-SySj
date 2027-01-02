"""Brown v0.5.2 C13–C16: deterministic offline regressions, no corpus required."""
import io
import itertools
import math
import os
import ssl
import unittest
import urllib.error
import zipfile
from http.client import HTTPResponse, IncompleteRead
from unittest.mock import Mock, patch

import numpy as np
from scipy.spatial.transform import Rotation

from geometry import (Edge, FrameGraph, capability_report, inverse, pose, transform,
                      transform_wrench, validate, wrench_at_new_origin)
from rangezip import RangeFile


def edge(parent, child, T, d=0., a=0.):
    return Edge(parent, child, T, parent + child, "r", "m", "measured_calibration",
                0, 1, d, a)


def limits(distance, angle):
    return dict(max_translation_error_m=distance, max_rotation_error_rad=angle)


def translated(x):
    T = np.eye(4)
    T[0, 3] = x
    return T


class GeometryInvariants(unittest.TestCase):
    def assert_unknown(self, result):
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertIsNone(result["matrix"])
        self.assertIs(result["executable"], False)
        self.assertNotIn("force_N", result)
        self.assertNotIn("torque_Nm", result)

    def test_C13_absolute_rotation_and_homogeneous_row_checks(self):
        for i, delta in itertools.product(range(4), (4e-6, -4e-6, 1e-8)):
            T = np.eye(4)
            T[i, i] += delta
            with self.subTest(axis=i, delta=delta), self.assertRaises(ValueError):
                validate(T)
        # Individual diagonal Gram errors pass 1e-8; determinant error does not.
        with self.assertRaises(ValueError):
            validate(np.diag([1 + 4e-9] * 3 + [1]))
        T = np.eye(4)
        T[3, 0] = 1e-11
        np.testing.assert_array_equal(validate(T), np.eye(4))

    def test_C13_path_drift_inverse_and_large_frame_disagreement(self):
        T = np.diag([1 + 3e-9, 1., 1., 1.])
        validate(T)
        graph = FrameGraph()
        graph.add(edge("a", "b", T))
        graph.add(edge("b", "c", T))
        self.assert_unknown(graph.resolve("a", "c", "r", .5, **limits(1, 1)))
        T[0, 3] = 100
        with self.assertRaises(ValueError):
            inverse(T)
        graph = FrameGraph()
        for x in (1e9, 1e9 + 1):
            graph.add(edge("a", "b", translated(x)))
        self.assert_unknown(graph.resolve("a", "b", "r", .5, **limits(1, 1)))

    def test_C14_finite_inputs_overflow_never_public_results(self):
        with np.errstate(over="raise", invalid="raise"):
            for sign in (-1, 1):
                x = sign * 1e308
                T = translated(x)
                for points in ([x, 0, 0], [[0, 1, 2], [x, 0, 0]]):
                    with self.assertRaises(ValueError):
                        transform(T, points)
                with self.assertRaises(ValueError):
                    wrench_at_new_origin(T, [0, 2, 0], [0, 0, 0])
                with self.assertRaises(ValueError):
                    inverse(pose([1.6*x, 1.6*x, 0], Rotation.from_euler(
                        "z", 45, degrees=True).as_quat())[0])
                graph = FrameGraph()
                for parent, child in (("a", "b"), ("b", "c")):
                    graph.add(edge(parent, child, T))
                self.assert_unknown(graph.resolve("a", "c", "r", .5, **limits(1, 1)))
                self.assert_unknown(transform_wrench(
                    graph, "a", "b", "r", .5, [0, 2, 0], [0, 0, 0],
                    force_unit="N", torque_unit="N*m", origin_frame="b",
                    measurement_evidence="sensor", **limits(1, 1)))

    def test_C15_explicit_precision_and_inclusive_boundaries(self):
        graph = FrameGraph()
        for parent, child in (("a", "b"), ("b", "c")):
            graph.add(edge(parent, child, np.eye(4), 1, 1))
        missing = graph.resolve("a", "c", "r", .5)
        self.assert_unknown(missing)
        self.assertEqual((missing["translation_error_bound_m"],
                          missing["rotation_error_bound_rad"]), (2, 2))
        for value in (None, -1, math.inf, math.nan, True, "2", math.nextafter(2, 0)):
            for kw in (limits(value, 2), limits(2, value)):
                self.assert_unknown(graph.resolve("a", "c", "r", .5, **kw))
        result = graph.resolve("a", "c", "r", .5, **limits(2, 2))
        self.assertEqual(result["status"], "OBSERVABLE")
        self.assertIs(result["executable"], False)
        self.assert_unknown(graph.resolve("a", "a", "r", .5))
        same = graph.resolve("a", "a", "r", .5, **limits(0, 0))
        self.assertEqual(same["status"], "OBSERVABLE")
        self.assertEqual((same["translation_error_bound_m"], same["rotation_error_bound_rad"]), (0, 0))

    def test_C15_composition_and_reverse_lever_arms(self):
        graph = FrameGraph()
        graph.add(edge("a", "b", translated(10), .1, .2))
        graph.add(edge("b", "c", translated(-4), .3, .4))
        for parent, child, minimum in (("a", "c", .1 + .3 + .2*4),
                                       ("b", "a", .1 + .2*10),
                                       ("c", "a", .1 + .2*10 + .3 + .4*4 + .4*10)):
            with self.subTest(path=(parent, child)):
                result = graph.resolve(parent, child, "r", .5, **limits(20, 1))
                self.assertEqual(result["status"], "OBSERVABLE")
                self.assertAlmostEqual(result["translation_error_bound_m"], minimum)
                self.assert_unknown(graph.resolve(parent, child, "r", .5, **limits(minimum*.99, 1)))

    def test_C15_perturbed_three_hop_chains_stay_inside_reported_bounds(self):
        # An independent oracle composes perturbed transforms, including inverses.
        for seed in range(32):
            rng = np.random.default_rng(seed)
            graph = FrameGraph()
            actual = np.eye(4)
            for i, (parent, child) in enumerate(zip("abc", "bcd")):
                T = pose(rng.normal(size=3), Rotation.random(random_state=rng).as_quat())[0]
                d, a = rng.uniform(.001, .1, 2)
                true = T.copy()
                direction, axis = rng.normal(size=(2, 3))
                true[:3, 3] += d * direction / np.linalg.norm(direction)
                true[:3, :3] = Rotation.from_rotvec(a * axis / np.linalg.norm(axis)).as_matrix() @ T[:3, :3]
                if seed & (1 << i):
                    graph.add(edge(child, parent, T, d, a))
                    actual = actual @ np.linalg.inv(true)
                else:
                    graph.add(edge(parent, child, T, d, a))
                    actual = actual @ true
            for parent, child, expected in (("a", "d", actual), ("d", "a", np.linalg.inv(actual))):
                with self.subTest(seed=seed, parent=parent):
                    result = graph.resolve(parent, child, "r", .5, **limits(100, 1))
                    self.assertEqual(result["status"], "OBSERVABLE")
                    T = result["matrix"]
                    x = np.linalg.norm(T[:3, 3] - expected[:3, 3])
                    angle = Rotation.from_matrix(T[:3, :3].T @ expected[:3, :3]).magnitude()
                    self.assertLessEqual(x, result["translation_error_bound_m"])
                    self.assertLessEqual(angle, result["rotation_error_bound_rad"])

    def test_C15_all_paths_uncertainty_and_nonfinite_composition(self):
        for ordering in itertools.permutations(((.01, .3), (.2, .01))):
            graph = FrameGraph()
            for d, a in ordering:
                graph.add(edge("a", "b", np.eye(4), d, a))
            for kw in (limits(.1, .3), limits(.2, .1)):
                self.assert_unknown(graph.resolve("a", "b", "r", .5, **kw))
            result = graph.resolve("a", "b", "r", .5, **limits(.2, .3))
            self.assertEqual((result["translation_error_bound_m"], result["rotation_error_bound_rad"]),
                             (.2, .3))
        for d, a in ((1e308, 0), (0, 1e308)):
            graph = FrameGraph()
            for parent, child in (("a", "b"), ("b", "c")):
                graph.add(edge(parent, child, np.eye(4), d, a))
            self.assert_unknown(graph.resolve("a", "c", "r", .5, **limits(1e308, 1e308)))

    def test_C15_wrench_uses_frame_precision_and_never_authorizes(self):
        graph = FrameGraph()
        graph.add(edge("a", "b", translated(1), .1, .2))
        args = graph, "a", "b", "r", .5, [0, 2, 0], [0, 0, 0]
        kw = dict(force_unit="N", torque_unit="N*m", origin_frame="b", measurement_evidence="sample")
        for requirements in ({}, limits(.09, .2), limits(.1, .19)):
            self.assert_unknown(transform_wrench(*args, **kw, **requirements))
        result = transform_wrench(*args, **kw, **limits(.1, .2))
        self.assertEqual((result["translation_error_bound_m"], result["rotation_error_bound_rad"]),
                         (.1, .2))
        self.assertIs(result["executable"], False)
        np.testing.assert_array_equal(result["torque_Nm"], [0, 0, 2])
        keys = capability_report({})["missing"]
        for flags in itertools.product((True, False), repeat=len(keys)):
            self.assertIs(capability_report(dict(zip(keys, flags)))["executable"], False)


class Body(io.BytesIO):
    """A bounded response with counters independent of RangeFile."""
    def __init__(self, payload, content_range="bytes 0-3/10", **headers):
        super().__init__(payload)
        self.headers = {"Content-Range": content_range, **headers}
        self.status = 206
        self.consumed = 0

    def read(self, n):
        assert n > 0
        data = super().read(n)
        self.consumed += len(data)
        return data


class RangeInvariants(unittest.TestCase):
    def test_C16_audit_response_and_overrun_probe_with_or_without_room(self):
        for cap, consumed, attempts in ((3, 0, 0), (4, 0, 3), (5, 5, 1), (10, 10, 2)):
            client = RangeFile(size=10, cap=cap)
            bodies = [Body(b"xxxxx") for _ in range(3)]
            with self.subTest(cap=cap), patch.object(client.https, "open", side_effect=bodies) as op:
                for _ in range(3):
                    with self.assertRaises(ValueError):
                        client.read(4)
                    self.assertEqual(sum(b.consumed for b in bodies), client.received)
                    self.assertLessEqual(client.received, cap)
                self.assertEqual((client.received, client.requests, client.tell(), op.call_count),
                                 (consumed, attempts, 0, attempts))

    def test_C16_short_read_then_exact_cap_and_no_request_after_exhaustion(self):
        for n in range(1, 33):
            client = RangeFile(size=100, cap=2*n - 1)
            header = f"bytes 1-{n}/100"
            bad = Body(b"x"*(n-1), header)
            good = Body(b"a"*n, header, **{"Content-Length": str(n)})
            with self.subTest(n=n), patch.object(client.https, "open", side_effect=[bad, good]) as op:
                client.seek(1)
                with self.assertRaises(ValueError):
                    client.read(n)
                self.assertEqual((client.received, client.tell()), (n-1, 1))
                out = bytearray(n)
                self.assertEqual(client.readinto(out), n)
                self.assertEqual(out, b"a"*n)
                self.assertEqual((client.tell(), client.received), (1+n, client.cap))
                client.seek(0)
                with self.assertRaises(ValueError):
                    client.read(1)
                self.assertEqual((op.call_count, client.requests), (2, 2))
                self.assertEqual(client.received, bad.consumed + good.consumed)

    def test_C16_read_failures_charge_partial_and_abort_retries(self):
        for exc, received in ((IncompleteRead(b"y"), 3), (TimeoutError(), 2)):
            client = RangeFile(size=10, cap=20)
            response = Body(b"")
            response.read = Mock(side_effect=[b"xx", exc])
            with patch.object(client.https, "open", return_value=response) as op:
                with self.assertRaises(type(exc)):
                    client.read(4)
                with self.assertRaises(ValueError):
                    client.read(4)
                self.assertEqual((client.received, client.tell(), client.requests, op.call_count),
                                 (received, 0, 1, 1))

    def test_C16_real_http_parser_chunked_and_invalid_framing(self):
        for framing, payload, received, valid in (
                ("Transfer-Encoding: chunked", b"2\r\nab\r\n2\r\ncd\r\n0\r\n\r\n", 4, True),
                ("Transfer-Encoding: chunked", b"5\r\nabcde\r\n0\r\n\r\n", 5, False),
                ("Transfer-Encoding: chunked", b"4\r\nab", 2, False),
                ("Content-Length: 4", b"ab", 2, False),
                ("Content-Length: 5", b"abcde", 0, False),
                ("Content-Length: 4\r\nContent-Length: 4", b"abcd", 0, False),
                ("Content-Length: 4\r\nTransfer-Encoding: chunked", b"abcd", 0, False),
                ("Content-Encoding: gzip", b"abcd", 0, False)):
            client = RangeFile(size=10, cap=5)
            sock = Mock()
            head = f"HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 0-3/10\r\n{framing}\r\n\r\n"
            sock.makefile.return_value = io.BytesIO(head.encode() + payload)
            response = HTTPResponse(sock)
            response.begin()
            with self.subTest(framing=framing, payload=payload), patch.object(
                    client.https, "open", return_value=response):
                if valid:
                    self.assertEqual(client.read(4), b"abcd")
                else:
                    with self.assertRaises((ValueError, IncompleteRead)):
                        client.read(4)
                self.assertEqual((client.received, client.tell(), client.requests),
                                 (received, 4 if valid else 0, 1))

    def test_C16_no_implicit_redirect_or_error_body_read(self):
        for code in (200, 302, 307, 404, 416, 500):
            response = Body(b"x"*20, Location="https://example.invalid/other")
            response.status = response.code = code
            response.msg = "rejected"
            client = RangeFile(size=10, cap=4)
            with self.subTest(code=code), patch("urllib.request.OpenerDirector._open",
                                               return_value=response) as open_response:
                with self.assertRaises(ValueError):
                    client.read(4)
                open_response.assert_called_once()
                self.assertEqual((client.requests, client.received, response.consumed), (1, 0, 0))
                self.assertTrue(response.closed)

    def test_C16_range_tls_retry_and_certificate_failure(self):
        cert_error = ssl.SSLCertVerificationError("expired")
        cert_error.verify_code = 10
        error = urllib.error.URLError(cert_error)
        for succeed in (True, False):
            client = RangeFile(size=10, cap=5)
            context = ssl.create_default_context()
            retry = Body(b"abcd") if succeed else error
            # Do not change sys.platform globally: on Linux ssl would try to
            # enumerate the Windows certificate store before opening the mock.
            with patch("source_https.sys", platform="win32"), \
                    patch.dict(os.environ, SSL_CERT_FILE="", SSL_CERT_DIR=""), \
                    patch("source_https.windows_root_context", return_value=context) as roots, \
                    patch("urllib.request.OpenerDirector.open", side_effect=[error, retry]) as op:
                if succeed:
                    self.assertEqual(client.read(4), b"abcd")
                    self.assertIs(client.https.context, context)
                else:
                    with self.assertRaisesRegex(RuntimeError, "TLS verification failed"):
                        client.read(4)
                    self.assertIsNone(client.https.context)
                roots.assert_called_once()
                self.assertEqual((op.call_count, client.requests, client.received),
                                 (2, 1, 4 if succeed else 0))

    def test_C16_small_zip_range_success(self):
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as archive:
            archive.writestr("data/test.h5", b"test member")
        data = raw.getvalue()
        client = RangeFile(size=len(data), cap=1024)
        bodies = []

        def respond(req, timeout):
            start, end = map(int, req.get_header("Range").removeprefix("bytes=").split("-"))
            body = Body(data[start:end+1], f"bytes {start}-{end}/{len(data)}",
                        **{"Content-Length": str(end-start+1)})
            bodies.append(body)
            return body

        with patch.object(client.https, "open", side_effect=respond), zipfile.ZipFile(client) as archive:
            self.assertEqual(archive.read("data/test.h5"), b"test member")
        self.assertEqual(client.requests, len(bodies))
        self.assertEqual(client.received, sum(b.consumed for b in bodies))
        self.assertLessEqual(client.received, client.cap)


if __name__ == "__main__":
    unittest.main()
