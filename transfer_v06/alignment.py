"""v0.7 M1: put two native recording formats on one table frame and one clock.

Inputs are a recording and the calibration evidence supplied with it. Nothing here
can see reference trajectories, held-out points or defect labels.

normalize() is baseline B: conventional conversion with the same dictionary and fits.
align() is Translator C: the same conversion, released only with supporting evidence.
"""

from math import asin, radians, sqrt

import numpy as np
from scipy.spatial.transform import Rotation

from observability_v04.geometry import Edge, FrameGraph, pose

from .evidence import COMMON, Episode, Sample, carry

LENGTH = {"m": 1.0, "cm": 0.01, "mm": 0.001}
TIME = {"s": 1.0, "ms": 0.001}
FORCE = {"N": 1.0, "gf": 0.00980665}
MAX_POSITION_M = 0.002
MAX_ROTATION_RAD = radians(1)
MAX_CLOCK_S = 0.005
# 60 ms is continuous. Recorder timestamps have a 0.1 ms tick, so split half a tick above it.
MAX_GAP_S = 0.06005
FORCE_CHECK_N = 0.5
REQUIRED = ("left_contact", "right_contact", "finger_force")
OPTIONAL = ("wrist_force",)
KIND = {
    "left_contact": "contact_switch",
    "right_contact": "contact_switch",
    "finger_force": "finger_force",
    "wrist_force": "wrist_force",
}
# Response to known stimuli. A label alone does not prove what a channel measures.
CHECKS = {
    "left_contact": {"idle": False, "press_left": True, "press_right": False, "close_empty": False},
    "right_contact": {"idle": False, "press_left": False, "press_right": True, "close_empty": False},
    "finger_force": {"idle": 0.0, "squeeze_10N": 10.0, "push_wrist_10N": 0.0},
    "wrist_force": {"idle": 0.0, "squeeze_10N": 0.0, "push_wrist_10N": 10.0},
}


class Refused(ValueError):
    """The supplied evidence does not support this conversion."""


def _unit(table, name, what):
    if name not in table:
        raise Refused(f"unknown_{what}_unit")
    return table[name]


def _points(rows, width):
    """Rows of numbers, with a missing row kept as NaN. Infinity is never a missing value."""
    out = np.array([[np.nan] * width if r is None else r for r in rows], float)
    if out.shape != (len(rows), width) or np.isinf(out).any():
        raise Refused("malformed_samples")
    return out


def fit_rigid(native, table):
    """Least-squares proper rotation between paired points, kept about their centroids."""
    if len(native) < 3 or native.shape != table.shape:
        raise Refused("insufficient_fiducials")
    a, b = native.mean(0), table.mean(0)
    u, _, vt = np.linalg.svd((native - a).T @ (table - b))
    sign = np.sign(np.linalg.det(vt.T @ u.T))
    return vt.T @ np.diag([1, 1, sign]) @ u.T, a, b


def _combination(points, target):
    """Weights w with sum(w * points) equal to target, in homogeneous coordinates."""
    system = np.vstack([points.T, np.ones(len(points))])
    weights = np.linalg.pinv(system) @ target
    if not np.allclose(system @ weights, target, atol=1e-9, rtol=0):
        raise Refused("degenerate_calibration")
    return np.abs(weights)


def _agree(residual, accuracy, reason):
    """Least squares cannot leave a larger RMS than the true map does, which is at most accuracy.

    A larger residual means one rigid frame or one linear clock did not produce these points,
    so the error bounds below would not hold.
    """
    if np.sqrt(np.mean(residual**2)) > accuracy + 1e-9:
        raise Refused(reason)


def rigid_bounds(native, table, fit, accuracy):
    """Worst-case position error at the centroid and worst-case rotation error.

    fit and truth differ by at most residual + accuracy at each fiducial. Their difference
    is affine, so any affine combination of fiducials bounds it elsewhere.
    """
    R, a, b = fit
    residual = np.linalg.norm((native - a) @ R.T + b - table, axis=1)
    _agree(residual, accuracy, "fiducials_contradict_one_frame")
    misfit = residual + accuracy
    axes = [_combination(native, np.r_[np.eye(3)[i], 0]) @ misfit for i in range(3)]
    return float(misfit.mean()), 2 * asin(min(1.0, float(np.linalg.norm(axes)) / (2 * sqrt(2))))


def fit_clock(native, reference):
    """reference = rate * (native - n0) + r0, from calibration pulses only."""
    if len(native) < 2 or len(native) != len(reference) or np.ptp(native) <= 0:
        raise Refused("insufficient_clock_pulses")
    n0, r0 = native.mean(), reference.mean()
    x = native - n0
    return float(x @ (reference - r0) / (x @ x)), float(n0), float(r0)


def clock_map(clock, native_s):
    rate, n0, r0 = clock
    return rate * (np.asarray(native_s, float) - n0) + r0


def _clock_bound(native, reference, clock, accuracy, query):
    residual = np.abs(clock_map(clock, native) - reference)
    _agree(residual, accuracy, "pulses_contradict_one_clock")
    misfit = residual + accuracy
    return max(float(_combination(native[:, None], np.r_[q, 1]) @ misfit) for q in query)


def _convert(rec, ev):
    """The conversion B and C share. Uses estimates only and judges nothing."""
    length, tick = _unit(LENGTH, rec["units"]["length"], "length"), _unit(TIME, rec["units"]["time"], "time")
    native_s = np.array(rec["time"], float) * tick
    if native_s.ndim != 1 or len(native_s) < 2 or not np.isfinite(native_s).all():
        raise Refused("malformed_time")
    if rec["marker_quat_xyzw"] is None or rec["marker_xyz"] is None:
        raise Refused("pose_not_recorded")
    pulses = [np.array(ev["clock"][k], float) for k in ("native", "reference")]
    pulses[0] = pulses[0] * tick
    clock = fit_clock(*pulses)

    fiducials = [np.array(ev["frame"][k], float).reshape(-1, 3) for k in ("native", "table")]
    fiducials[0] = fiducials[0] * _unit(LENGTH, ev["frame"]["unit"], "length")
    fit = R, a, b = fit_rigid(*fiducials)
    marker = _points(rec["marker_xyz"], 3) * length - a
    quat = _points(rec["marker_quat_xyzw"], 4)
    seen = np.isfinite(marker).all(1) & np.isfinite(quat).all(1)
    if not seen.any() or (abs(np.linalg.norm(quat[seen], axis=1) - 1) > 0.01).any():
        raise Refused("malformed_samples")
    turn = np.full((len(quat), 3, 3), np.nan)
    turn[seen] = Rotation.from_quat(quat[seen]).as_matrix()
    mount, _ = pose(ev["mount"]["xyz_m"], ev["mount"]["quat_xyzw"])
    # Positions below are in the device frame moved to the fiducial centroid.
    tool = marker + turn @ mount[:3, 3]
    part = _points(rec["object_xyz"], 3) * length - a
    if not len(native_s) == len(marker) == len(quat) == len(part):
        raise Refused("unequal_channel_lengths")
    return dict(
        native_s=native_s, clock=clock, pulses=pulses, fiducials=fiducials, fit=fit, mount=mount,
        marker=marker, turn=turn, tool=tool, part=part, time=clock_map(clock, native_s),
        tool_xyz=tool @ R.T + b, tool_R=R @ turn @ mount[:3, :3], object_xyz=part @ R.T + b,
    )


def _values(raw, entry, contact):
    """Converted readings. None stays None; 0 and false are readings."""
    if contact:
        if any(v is not None and type(v) is not bool for v in raw):
            raise Refused("not_boolean")
        return list(raw)
    factor = entry.get("scale") if entry["unit"] == "count" else FORCE.get(entry["unit"])
    if factor is None:
        raise Refused("unknown_force_unit")
    if any(v is not None and (type(v) not in (int, float) or not np.isfinite(v)) for v in raw):
        raise Refused("malformed_samples")
    return [None if v is None else v * factor for v in raw]


def _claims(rec, ev, meaning):
    return [(n, e) for n, e in ev["channels"].items() if e["meaning"] == meaning and n in rec["channels"]]


def _refusal(reason):
    return dict(accepted=False, status="BLOCKED", reasons=[reason], rows=[], channels={}, values={},
                breaks=[], bounds=None, clock=None, candidate=None)


def _output(conv, rows, **extra):
    return dict(
        rows=[int(i) for i in rows], clock=conv["clock"],
        **{k: conv[k][rows] for k in ("time", "tool_xyz", "tool_R", "object_xyz")}, **extra,
    )


def normalize(rec, ev):
    """B: convert by dictionary label, sort by time, drop repeated timestamps."""
    try:
        conv = _convert(rec, ev)
    except Refused as error:
        return _refusal(str(error))
    _, rows = np.unique(conv["native_s"], return_index=True)
    channels, values = {}, {}
    for meaning in (*REQUIRED, *OPTIONAL):
        found = _claims(rec, ev, meaning)
        try:
            if not found:
                raise Refused("absent")
            name, entry = found[0]
            series = _values(rec["channels"][name], entry, meaning.endswith("contact"))
        except Refused as error:
            channels[meaning] = dict(usable=False, reason=str(error), observed=0)
            continue
        values[meaning] = [series[i] for i in rows]
        channels[meaning] = dict(usable=True, reason=None, observed=sum(v is not None for v in series))
    reasons = [f"{m}:{channels[m]['reason']}" for m in REQUIRED if not channels[m]["usable"]]
    return _output(conv, rows, accepted=not reasons, status="REJECTED" if reasons else "NORMALIZED",
                   reasons=reasons, channels=channels, values=values, breaks=[], bounds=None, candidate=None)


def _channel(rec, ev, meaning, span):
    """Readings of one channel, if its kind, unit, validity and stimulus checks agree."""
    found = _claims(rec, ev, meaning)
    if not found:
        raise Refused("absent")
    if len(found) > 1:
        raise Refused("ambiguous")
    name, entry = found[0]
    contact = meaning.endswith("contact")
    if entry["kind"] != KIND[meaning]:
        raise Refused(f"measures_{entry['kind']}")
    series = _values(rec["channels"][name], entry, contact)
    if not entry["evidence"] or not entry["valid_from"] <= span[0] <= span[1] <= entry["valid_to"]:
        raise Refused("calibration_not_valid")
    expected = CHECKS[meaning]
    if not set(expected) <= set(entry["checks"]):
        raise Refused("stimulus_check_missing")
    keys = list(expected)
    for key, value in zip(keys, _values([entry["checks"][k] for k in keys], entry, contact)):
        if value is None or (value != expected[key] if contact else abs(value - expected[key]) > FORCE_CHECK_N):
            raise Refused("stimulus_check_contradicts")
    return series


def _edges(rec, ev, conv, span):
    """Static calibration and the recorded pose with the longest lever arm, as one path."""
    frame, mount = ev["frame"], ev["mount"]
    R, _, b = conv["fit"]
    if frame["accuracy_m"] is None:
        raise Refused("calibration_accuracy_unknown")
    distance, angle = rigid_bounds(*conv["fiducials"], conv["fit"], frame["accuracy_m"])
    base = np.eye(4)
    base[:3, :3], base[:3, 3] = R, b
    graph = FrameGraph()

    def add(parent, child, T, evidence, valid, d, a):
        graph.add(Edge(parent, child, T, evidence, "recording", "m", "measured_calibration", *valid, d, a))

    add("table", "device:" + frame["frame"], base, frame["evidence"],
        (frame["valid_from"], frame["valid_to"]), distance, angle)
    add("marker:" + mount["mount"], "tool", conv["mount"], mount["evidence"],
        (mount["valid_from"], mount["valid_to"]), mount["position_bound_m"], mount["rotation_bound_rad"])
    device = "device:" + rec["frame"]
    far = int(np.nanargmax(np.linalg.norm(conv["tool"], axis=1)))
    seen = np.eye(4)
    seen[:3, :3], seen[:3, 3] = conv["turn"][far], conv["marker"][far]
    accuracy = rec["accuracy"]
    add(device, "marker:" + rec["mount"], seen, "recording", span, accuracy["position_m"], accuracy["rotation_rad"])
    part = np.eye(4)
    part[:3, 3] = conv["part"][int(np.nanargmax(np.linalg.norm(conv["part"], axis=1)))]
    add(device, "object", part, "recording", span, accuracy["position_m"], 0.0)
    return graph


def align(rec, ev):
    """C: release aligned records, a partial record with breaks, or a refusal with reasons."""
    try:
        conv = _convert(rec, ev)
        if rec["clock"] != ev["clock"]["clock"] or not ev["clock"]["evidence"]:
            raise Refused("unregistered_clock")
        native = conv["native_s"]
        step = np.diff(native)
        if (step <= 0).any():
            refusal = _refusal("non_increasing_time")
            refusal["breaks"] = [int(i) + 1 for i in np.flatnonzero(step <= 0)]
            return refusal
        ends, pulses = (native[0], native[-1]), conv["pulses"]
        if not pulses[0].min() <= ends[0] or not ends[1] <= pulses[0].max():
            raise Refused("clock_evidence_does_not_cover_recording")
        clock_bound = _clock_bound(*pulses, conv["clock"], ev["clock"]["accuracy_s"], ends)
        if clock_bound > MAX_CLOCK_S:
            raise Refused("clock_precision_exceeded")
        span = tuple(float(t) for t in conv["time"][[0, -1]])
        if not ev["clock"]["valid_from"] <= span[0] <= span[1] <= ev["clock"]["valid_to"]:
            raise Refused("clock_calibration_not_valid")
        graph = _edges(rec, ev, conv, span)
        position = angle = 0.0
        for child in ("tool", "object"):
            for t in span:
                path = graph.resolve("table", child, "recording", t, max_translation_error_m=MAX_POSITION_M,
                                     max_rotation_error_rad=MAX_ROTATION_RAD)
                if path["status"] != "OBSERVABLE":
                    raise Refused(f"{child}_path: {path['reason']}")
                position = max(position, path["translation_error_bound_m"])
                angle = max(angle, path["rotation_error_bound_rad"])
    except Refused as error:
        return _refusal(str(error))

    channels, values = {}, {}
    missing = ~(np.isfinite(conv["tool"]).all(1) & np.isfinite(conv["part"]).all(1))
    blocked = []
    for meaning in (*REQUIRED, *OPTIONAL):
        try:
            series = _channel(rec, ev, meaning, span)
        except Refused as error:
            channels[meaning] = dict(usable=False, reason=str(error), observed=0)
            if meaning in REQUIRED:
                blocked.append(f"{meaning}:{error}")
            continue
        if len(series) != len(native):
            return _refusal("unequal_channel_lengths")
        gone = np.array([v is None for v in series])
        channels[meaning] = dict(usable=not gone.any(), reason="missing_samples" if gone.any() else None,
                                 observed=int((~gone).sum()))
        values[meaning] = series
        if meaning in REQUIRED:
            missing |= gone
    gaps = np.flatnonzero(step > MAX_GAP_S) + 1
    breaks = sorted({int(i) for i in (*gaps, *np.flatnonzero(missing))})
    reasons = blocked + ["gap_over_60_ms"] * bool(len(gaps)) + ["missing_samples"] * bool(missing.any())
    status = "BLOCKED" if blocked else "PARTIAL" if breaks else "ALIGNED"
    candidate = None
    if not blocked:
        samples = tuple(
            Sample(t, None if gone else tuple(p), None if gone else tuple(q), left, right)
            for t, p, q, left, right, gone in zip(
                conv["time"].tolist(), conv["object_xyz"].tolist(), conv["tool_xyz"].tolist(),
                values["left_contact"], values["right_contact"], missing.tolist(),
            )
        )
        event = carry(Episode(rec["id"], COMMON, None, None, samples), max_gap=MAX_GAP_S)
        candidate = (event.first, event.last) if event else None
    return _output(
        conv, np.arange(len(native)), accepted=status == "ALIGNED", status=status, reasons=reasons,
        channels=channels, values=values, breaks=breaks, candidate=candidate,
        bounds=dict(position_m=position, rotation_rad=angle, clock_s=clock_bound),
    )
