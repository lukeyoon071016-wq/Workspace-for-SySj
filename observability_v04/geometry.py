"""Finite SE(3) and calibration bounds for offline inspection."""
from dataclasses import dataclass, replace
import math

import numpy as np
from scipy.spatial.transform import Rotation

SE3_ATOL = 1e-8
ROW_ATOL = 1e-10


def pose(xyz, quat_xyzw):
    p, q = np.asarray(xyz, float), np.asarray(quat_xyzw, float)
    if p.shape != (3,) or q.shape != (4,) or not np.isfinite(np.r_[p, q]).all():
        raise ValueError("invalid pose")
    with np.errstate(over="ignore"):
        norm = np.linalg.norm(q)
    if not np.isfinite(norm) or abs(norm - 1) > .01:
        raise ValueError("invalid quaternion norm")
    T = np.eye(4)
    T[:3, :3] = Rotation.from_quat(q / norm).as_matrix()
    T[:3, 3] = p
    return validate(T), float(norm)


def validate(T):
    T = np.asarray(T, float)
    if (T.shape != (4, 4) or not np.isfinite(T).all()
            or not np.allclose(T[3], [0, 0, 0, 1], atol=ROW_ATOL, rtol=0)):
        raise ValueError("invalid SE3")
    R = T[:3, :3]
    with np.errstate(over="ignore", invalid="ignore"):
        # Bound the worst row sum of the roundtrip error in either direction.
        if (not np.isclose(np.linalg.det(R), 1, atol=SE3_ATOL, rtol=0)
                or not all(np.linalg.norm(A - np.eye(3), ord=np.inf) <= SE3_ATOL
                           for A in (R.T @ R, R @ R.T))):
            raise ValueError("invalid SE3 rotation")
    # Ignore only permitted representation noise, never compose it as perspective.
    if not np.array_equal(T[3], [0, 0, 0, 1]):
        T = T.copy()
        T[3] = [0, 0, 0, 1]
    return T


def inverse(T):
    T = validate(T)
    U = np.eye(4)
    U[:3, :3] = T[:3, :3].T
    with np.errstate(over="ignore", invalid="ignore"):
        U[:3, 3] = -U[:3, :3] @ T[:3, 3]
        if (not np.isfinite(U).all()
                or not all(np.allclose(A, np.eye(4), atol=SE3_ATOL, rtol=0)
                           for A in (T @ U, U @ T))):
            raise ValueError("invalid SE3 inverse or roundtrip")
    return U


def transform(T, xyz):
    T = validate(T)
    x = np.asarray(xyz, float)
    if x.shape[-1:] != (3,) or not np.isfinite(x).all():
        raise ValueError("invalid xyz")
    with np.errstate(over="ignore", invalid="ignore"):
        out = x @ T[:3, :3].T + T[:3, 3]
    if not np.isfinite(out).all():
        raise ValueError("nonfinite transformed xyz")
    return out


def wrench_at_new_origin(T_new_old, force_old, torque_old):
    # Torque is about the old origin. Caller verifies SI units and reference.
    T = validate(T_new_old)
    f, m = np.asarray(force_old, float), np.asarray(torque_old, float)
    if f.shape != (3,) or m.shape != (3,) or not np.isfinite(np.r_[f, m]).all():
        raise ValueError("invalid wrench")
    with np.errstate(over="ignore", invalid="ignore"):
        F = T[:3, :3] @ f
        M = T[:3, :3] @ m + np.cross(T[:3, 3], F)
    if not np.isfinite(np.r_[F, M]).all():
        raise ValueError("nonfinite transformed wrench")
    return F, M


def _finite_scalar(x):
    if isinstance(x, bool) or not isinstance(x, (int, float, np.integer, np.floating)):
        return False
    try:
        return math.isfinite(x)
    except (TypeError, OverflowError):
        return False


def _bound(x):
    return _finite_scalar(x) and x >= 0


def _unknown(reason, **details):
    return {"status": "UNKNOWN", "reason": reason, "matrix": None,
            "executable": False, **details}


@dataclass(frozen=True)
class Edge:
    parent: str
    child: str
    T: object
    evidence_id: str
    scope: str
    unit: str
    proof: str
    valid_from: float | None
    valid_to: float | None
    translation_error_bound_m: float | None = None
    rotation_error_bound_rad: float | None = None

    def usable(self, scope, t):
        return bool(self.proof == "measured_calibration" and self.evidence_id
                    and self.unit == "m" and self.scope == scope and _finite_scalar(t)
                    and self.valid_from is not None and self.valid_to is not None
                    and self.valid_from <= t <= self.valid_to)

    def as_dict(self):
        return {k: v for k, v in self.__dict__.items() if k != "T"}


def _lever_error(angle, p):
    # ||(R_true - R) p|| <= 2 sin(theta/2) ||p|| <= min(theta, 2) ||p||.
    return min(angle, 2.) * math.hypot(*p) if angle else 0.


def _compose(steps):
    T = np.eye(4)
    distance = angle = 0.
    for edge, reverse in steps:
        U = edge.T
        d = float(edge.translation_error_bound_m)
        a = float(edge.rotation_error_bound_rad)
        if reverse:
            # Inverting the edge also rotates its nominal translation.
            d += _lever_error(a, U[:3, 3])
            U = inverse(U)
        # U is the outer transform, so its rotation acts on the inner origin.
        distance += d + _lever_error(a, T[:3, 3])
        angle += a
        if not math.isfinite(distance) or not math.isfinite(angle):
            raise ValueError("nonfinite calibration bound")
        with np.errstate(over="ignore", invalid="ignore"):
            T = validate(U @ T)
    inverse(T)  # Check the absolute roundtrip of the entire path, including origin.
    return T, distance, angle


class FrameGraph:
    def __init__(self):
        self.edges = []

    def add(self, e):
        if e.proof not in ("measured_calibration", "documented", "conditional", "unknown"):
            raise ValueError("unregistered proof type")
        if not e.parent or not e.child or e.parent == e.child:
            raise ValueError("invalid frame edge")
        if e.proof == "measured_calibration":
            if (not e.evidence_id or e.unit != "m" or not _finite_scalar(e.valid_from)
                    or not _finite_scalar(e.valid_to) or e.valid_from > e.valid_to):
                raise ValueError("verified edge lacks evidence/metric validity")
            if not _bound(e.translation_error_bound_m) or not _bound(e.rotation_error_bound_rad):
                raise ValueError("verified edge lacks nonnegative uncertainty bound")
        if e.T is not None:
            T = validate(e.T).copy()
            T.setflags(write=False)
            e = replace(e, T=T)
        self.edges.append(e)

    def _paths(self, parent, child, scope, t):
        graph = {}
        for e in self.edges:
            if e.T is None or not e.usable(scope, t):
                continue
            graph.setdefault(e.child, []).append((e.parent, e, False))
            graph.setdefault(e.parent, []).append((e.child, e, True))
        queue = [(child, [], {child})]
        while queue:
            node, steps, seen = queue.pop()
            if node == parent:
                yield steps
                continue
            for nxt, edge, reverse in graph.get(node, []):
                if nxt not in seen:
                    queue.append((nxt, steps + [(edge, reverse)], seen | {nxt}))

    def resolve(self, parent, child, scope, t, *, max_translation_error_m=None,
                max_rotation_error_rad=None):
        """Compare worst-case path calibration bounds to explicit offline limits."""
        if not parent or not child or not scope or not _finite_scalar(t):
            return _unknown("invalid frame/scope/time")
        matrix = None
        distance = angle = 0.
        for steps in self._paths(parent, child, scope, t):
            try:
                T, d, a = _compose(steps)
            except (ValueError, ArithmeticError) as exc:
                return _unknown(str(exc))
            if matrix is None:
                matrix = low = high = T
                evidence = [e.evidence_id for e, _ in steps]
            else:
                low, high = np.minimum(low, T), np.maximum(high, T)
                with np.errstate(over="ignore"):
                    if not np.allclose(low, high, atol=SE3_ATOL, rtol=0):
                        return _unknown("inconsistent calibration paths")
            distance, angle = max(distance, d), max(angle, a)
        if matrix is None:
            return _unknown("no verified metric frame path for scope/time")
        bounds = dict(translation_error_bound_m=distance, rotation_error_bound_rad=angle)
        if not _bound(max_translation_error_m) or not _bound(max_rotation_error_rad):
            return _unknown("explicit calibration precision required", **bounds)
        if distance > max_translation_error_m or angle > max_rotation_error_rad:
            return _unknown("calibration exceeds requested precision", **bounds)
        return {"status": "OBSERVABLE", "matrix": matrix, "evidence": evidence,
                "executable": False, **bounds}


def transform_wrench(graph, new_frame, old_frame, scope, t, force, torque, *,
                     force_unit, torque_unit, origin_frame, measurement_evidence,
                     max_translation_error_m=None, max_rotation_error_rad=None):
    if (force_unit != "N" or torque_unit != "N*m" or origin_frame != old_frame
            or not measurement_evidence):
        return _unknown("missing SI wrench unit, physical origin or measurement evidence")
    path = graph.resolve(new_frame, old_frame, scope, t,
                         max_translation_error_m=max_translation_error_m,
                         max_rotation_error_rad=max_rotation_error_rad)
    if path["status"] != "OBSERVABLE":
        return path
    try:
        F, M = wrench_at_new_origin(path["matrix"], force, torque)
    except (ValueError, ArithmeticError) as exc:
        return _unknown(str(exc))
    return {"status": "OBSERVABLE", "force_N": F, "torque_Nm": M,
            "calibration_evidence": path["evidence"], "measurement_evidence": measurement_evidence,
            "translation_error_bound_m": path["translation_error_bound_m"],
            "rotation_error_bound_rad": path["rotation_error_bound_rad"],
            "origin_frame": new_frame, "executable": False}


def capability_report(facts):
 required=("base_to_board_verified","tool_to_object_verified","target_pose_geometry_verified","wrench_unit_frame_origin_verified","clock_alignment_verified","independent_contact_effect_label","calibration_uncertainty_verified")
 missing=[k for k in required if facts.get(k) is not True]
 return {"status":"READY_FOR_OFFLINE_PHYSICAL_REUSE_TEST" if not missing else "BLOCKED","missing":missing,"executable":False}
