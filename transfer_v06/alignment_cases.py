"""Reference trajectories, the two recorders and the scorer for the M1 alignment study.

This file must not import the translator or its geometry. Recordings are written from
declared poses, clock pulses and contact times. Fiducials and pulses given to the
translator are never used for scoring.
"""

from math import asin, atan2, cos, pi, sin, sqrt

import numpy as np

GROUPS = {
    "coordinates": {
        "normal": ("units", "axes", "origin", "rotation", "mount"),
        "blocked": (
            "unregistered_frame", "unknown_length_unit", "wrong_length_unit", "expired_frame", "expired_mount",
            "collinear_fiducials", "imprecise_fiducials", "mount_changed", "no_orientation", "mirrored_frame",
        ),
    },
    "clock": {
        "normal": ("delay", "drift", "delay_and_drift", "gap_40_ms", "gap_60_ms"),
        "blocked": (
            "duplicate", "backwards", "reset", "gap_60_1_ms", "gap_80_to_220_ms",
            "no_pulses", "one_pulse", "pulses_end_early", "other_clock", "clock_step",
        ),
    },
    "sensors": {
        "normal": ("plain", "swapped_documented", "raw_counts", "renamed", "wrist_absent"),
        "blocked": (
            "command_labelled", "command_mislabelled", "wrist_labelled", "wrist_mislabelled",
            "swapped_undocumented", "side_missing", "calibration_expired", "check_missing",
            "missing_samples", "unknown_force_unit",
        ),
    },
}
FORMATS = ("ppp.mm.ms", "rpp.cm.s")
LIMITS = dict(position_m=0.002, rotation_deg=1.0, clock_s=0.005, force_fraction=0.05)
TICK = 0.0001
STEP = 200  # 50 Hz in recorder ticks


def _euler(x, y, z):
    a, b, c, d, e, f = cos(x), sin(x), cos(y), sin(y), cos(z), sin(z)
    return np.array([
        [e * c, e * d * b - f * a, e * d * a + f * b],
        [f * c, f * d * b + e * a, f * d * a - e * b],
        [-d, c * b, c * a],
    ])


def _quat(R):
    """xyzw, from the largest diagonal term."""
    diagonal = [R[0, 0], R[1, 1], R[2, 2]]
    i = int(np.argmax([*diagonal, sum(diagonal)]))
    if i == 3:
        q = [R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1], 1 + sum(diagonal)]
    else:
        j, k = (i + 1) % 3, (i + 2) % 3
        q = [0.0] * 4
        q[i] = 1 + R[i, i] - R[j, j] - R[k, k]
        q[j], q[k] = R[j, i] + R[i, j], R[k, i] + R[i, k]
        q[3] = R[k, j] - R[j, k]
    size = sqrt(sum(v * v for v in q))
    return [v / size for v in q]


def _ball(rng, radius, n=None):
    """Displacements that never exceed the declared accuracy."""
    v = rng.normal(size=(n or 1, 3))
    v *= radius * rng.random((len(v), 1)) / np.linalg.norm(v, axis=1, keepdims=True)
    return v if n else v[0]


def _tilt(rng, limit):
    return _euler(*(_ball(rng, limit)))


def _smooth(t, a, b):
    s = min(1.0, max(0.0, (t - a) / (b - a)))
    return s * s * (3 - 2 * s)


class Reference:
    """Declared motion in the table frame: approach, grip, lift, carry, lower, release."""

    def __init__(self, rng):
        self.pick = np.array([rng.uniform(0.20, 0.26), rng.uniform(-0.13, -0.06), 0.028])
        self.place = np.array([rng.uniform(0.34, 0.40), rng.uniform(0.06, 0.13), 0.028])
        self.lift = rng.uniform(0.06, 0.10)
        self.angles = rng.uniform(-0.12, 0.12, (2, 3)) + [[pi, 0, 0]]
        self.on = {"left": rng.uniform(0.54, 0.58), "right": rng.uniform(0.58, 0.63)}
        self.off = {"left": rng.uniform(2.41, 2.45), "right": rng.uniform(2.45, 2.49)}
        self.force = rng.uniform(8, 14)
        self.push = rng.uniform(1, 3)
        self.part = np.array([rng.uniform(-0.002, 0.002), rng.uniform(-0.002, 0.002), -0.003])

    def tool(self, t):
        up = 1 - _smooth(t, 0, 0.4) + _smooth(t, 0.7, 1.1) - _smooth(t, 1.9, 2.3) + _smooth(t, 2.5, 2.8)
        p = self.pick + (self.place - self.pick) * _smooth(t, 1.1, 1.9)
        angles = self.angles[0] + (self.angles[1] - self.angles[0]) * _smooth(t, 0.4, 2.3)
        return p + [0, 0, self.lift * up], _euler(*angles)

    def object(self, t):
        return self.tool(min(max(t, 0.6), 2.4))[0] + self.part

    def contact(self, side, t):
        return bool(self.on[side] <= t < self.off[side])

    def grip(self, t):
        return self.force if self.contact("left", t) and self.contact("right", t) else 0.0


def _proper_axes(rng):
    while True:
        R = np.eye(3)[rng.permutation(3)] * rng.choice([-1, 1], 3)
        if np.linalg.det(R) > 0:
            return R


def make_case(seed, group, fmt, normal, index):
    """One recording with evidence, and a separate answer that the translator never receives."""
    kinds = GROUPS[group]["normal" if normal else "blocked"]
    kind = kinds[index % len(kinds)]
    rng = np.random.default_rng([seed, list(GROUPS).index(group), FORMATS.index(fmt), int(normal), index])
    ref = Reference(rng)
    millimetres = fmt == FORMATS[0]
    length, tick = (0.001, 0.001) if millimetres else (0.01, 1.0)
    names = dict(length="mm" if millimetres else "cm", time="ms" if millimetres else "s")

    # Device frame: p_table = base @ p_device + origin. RPP records (y, -x).
    base = np.eye(3) if millimetres else np.array([[0.0, -1, 0], [1, 0, 0], [0, 0, 1]])
    origin = np.zeros(3)
    if kind == "axes":
        base = base @ _proper_axes(rng)
    if kind == "origin" or group != "coordinates" or not normal:
        origin = rng.uniform([-0.3, -0.3, -0.1], [0.3, 0.3, 0.1])
    if kind == "rotation" or group != "coordinates" or not normal:
        base = base @ _euler(*rng.uniform([-0.1, -0.1, -pi], [0.1, 0.1, pi]))
    mount_R, mount_p = np.eye(3), np.array([0.02, 0.0, 0.08])
    if kind == "mount":
        mount_R = _euler(*rng.uniform(-0.35, 0.35, 3))
        mount_p = mount_p + rng.uniform(-0.03, 0.03, 3)
    flip = np.array([-1.0, 1, 1]) if kind == "mirrored_frame" else np.ones(3)

    def device(points):
        return (np.asarray(points) - origin) @ base * flip

    def written(points, accuracy):
        """Recorder noise and 0.01 mm resolution, together within the declared accuracy."""
        noisy = points + _ball(rng, accuracy - 1e-5, len(points))
        return np.round(np.round(noisy, 5) / length, 6).tolist()

    # Recorder clock: native = (1 + drift) * reference + delay, on a 0.1 ms tick.
    delay = 0.0 if kind == "drift" else rng.uniform(-0.020, 0.020)
    drift = 0.0 if kind == "delay" else rng.uniform(-1e-4, 1e-4)
    begin = rng.uniform(35, 85)
    ticks = round(((1 + drift) * begin + delay) / TICK) + STEP * np.arange(141)
    cut = int(rng.integers(66, 80))  # inside the carry, away from contact changes
    lost = {"gap_40_ms": 1, "gap_60_ms": 2, "gap_60_1_ms": 2}.get(kind, 0)
    if kind == "gap_80_to_220_ms":
        lost = int(rng.integers(3, 11))
    ticks = np.delete(ticks, np.arange(cut, cut + lost))
    if kind == "gap_60_1_ms":
        ticks[cut:] += 1
    true = (ticks * TICK - delay) / (1 + drift)
    local = true - begin
    stamps = ticks.copy()
    if kind == "duplicate":
        stamps[cut] = stamps[cut - 1]
    elif kind == "backwards":
        stamps[[cut - 1, cut]] = stamps[[cut, cut - 1]]
    elif kind == "reset":
        stamps[cut:] -= stamps[cut]

    poses = [ref.tool(t) for t in local]
    parts = np.array([ref.object(t) for t in local])
    marker, quats = [], []
    for p, R in poses:
        turn = R @ mount_R.T
        marker.append(p - turn @ mount_p)
        quats.append([round(v, 8) for v in _quat(base.T @ _tilt(rng, 0.0008) @ turn)])

    def evidence(name, **more):
        return dict(evidence=name, valid_from=-10.0, valid_to=200.0, **more)

    corners = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)])
    points = [0.30, 0, 0.10] + corners * [0.25, 0.25, 0.12] + rng.uniform(-0.02, 0.02, (8, 3))
    if kind == "collinear_fiducials":
        points = [0.30, 0, 0.10] + np.linspace(-0.25, 0.25, 8)[:, None] * [0.6, 0.8, 0]
    touched = points + _ball(rng, 0.00005, 8)
    if kind == "imprecise_fiducials":
        v = rng.normal(size=(8, 3))
        touched = points + v / np.linalg.norm(v, axis=1, keepdims=True) * rng.uniform(0.005, 0.010, (8, 1))
    frame = evidence("cal-frame", frame="F1", unit=names["length"], accuracy_m=0.0001,
                     native=written(device(points), 0.00005), table=np.round(touched, 9).tolist())
    mount = evidence("cal-mount", mount="M1", xyz_m=(mount_p + _ball(rng, 0.0001)).tolist(),
                     quat_xyzw=_quat(mount_R @ _tilt(rng, 0.0005)), position_bound_m=0.0001,
                     rotation_bound_rad=0.0005)

    def pulse(reference):
        reading = (1 + drift) * reference + delay + rng.uniform(-0.0003, 0.0003, len(reference))
        return np.round(np.round(reading / TICK) * TICK, 4)

    shots = np.array([0.0, 30, 60, 90, 120])
    readings = pulse(shots)
    if kind == "clock_step":
        readings[int(rng.integers(1, 5)):] += round(rng.uniform(0.020, 0.060), 4)
    keep = {"no_pulses": 0, "one_pulse": 1, "pulses_end_early": int((shots < begin).sum())}.get(kind, 5)
    clock = evidence("cal-clock", clock="C1", accuracy_s=0.0005,
                     native=np.round(readings[:keep] / tick, 6).tolist(),
                     reference=np.round(shots[:keep] + rng.uniform(-0.0001, 0.0001, keep), 7).tolist())
    held_out = np.sort(np.r_[rng.uniform(5, 25), rng.uniform(35, 55), rng.uniform(65, 85), rng.uniform(95, 115)])

    # Physical signals, their reaction to known stimuli, then the wiring and dictionary.
    count = rng.uniform(0.004, 0.02)
    unit = "count" if kind == "raw_counts" else "N" if millimetres else "gf"
    factor = {"N": 1.0, "gf": 0.00980665, "count": count}[unit]

    def force(values):
        return [round(v * (1 + rng.uniform(-0.01, 0.01)) / factor, 0 if unit == "count" else 3) for v in values]

    left, right = ([ref.contact(s, t) for t in local] for s in ("left", "right"))
    touch = ("idle", "press_left", "press_right", "close_empty")
    load = ("idle", "squeeze_10N", "push_wrist_10N")
    signals = {
        "left_contact": (left, dict(zip(touch, (False, True, False, False)))),
        "right_contact": (right, dict(zip(touch, (False, False, True, False)))),
        "close_command": ([bool(0.5 <= t < 2.4) for t in local], dict(zip(touch, (False, False, False, True)))),
        "finger_force": (force([ref.grip(t) for t in local]), dict(zip(load, force([0, 10, 0])))),
        "wrist_force": (force([ref.push] * len(local)), dict(zip(load, force([0, 0, 10])))),
    }
    wires = dict(zip(signals, ("ch1", "ch2", "ch3", "ch4", "ch5")))
    if kind == "swapped_documented":
        wires.update(left_contact="ch2", right_contact="ch1")
    if kind == "renamed":
        wires = {k: f"x{i}" for k, i in zip(signals, rng.permutation(90)[:5] + 10)}
    kinds_of = dict(left_contact="contact_switch", right_contact="contact_switch", close_command="command",
                    finger_force="finger_force", wrist_force="wrist_force")
    dictionary = {}
    for name, (_, checks) in signals.items():
        is_force = name.endswith("force")
        dictionary[wires[name]] = evidence(
            "cal-" + wires[name], meaning=name, kind=kinds_of[name], unit=unit if is_force else "bool",
            scale=count if is_force and unit == "count" else None, checks=checks,
        )
    channels = {wires[name]: list(values) for name, (values, _) in signals.items()}
    bad, absent = set(), set()
    if kind == "wrist_absent":
        del dictionary[wires["wrist_force"]], channels[wires["wrist_force"]]
        absent = {"wrist_force"}
    elif kind.startswith(("command_", "wrist_")) and group == "sensors":
        actual, claimed = (
            ("close_command", "left_contact") if kind.startswith("command") else ("wrist_force", "finger_force")
        )
        del dictionary[wires[claimed]]
        entry = dictionary[wires[actual]]
        entry["meaning"] = claimed
        if kind.endswith("mislabelled"):
            entry["kind"] = kinds_of[claimed]
        bad = {claimed}
        absent = {actual} - {"close_command"}
    elif kind == "swapped_undocumented":
        a, b = dictionary[wires["left_contact"]], dictionary[wires["right_contact"]]
        a["meaning"], b["meaning"] = b["meaning"], a["meaning"]
        bad = {"left_contact", "right_contact"}
    elif kind == "side_missing":
        dictionary[wires["left_contact"]]["meaning"] = "contact"
        bad = {"left_contact"}
    elif kind in ("calibration_expired", "check_missing"):
        name = ("left_contact", "right_contact", "finger_force")[int(rng.integers(3))]
        entry = dictionary[wires[name]]
        if kind == "check_missing":
            entry["checks"] = {}
        else:
            entry["valid_to"] = begin - rng.uniform(1, 20)
        bad = {name}
    elif kind == "missing_samples":
        name = ("left_contact", "right_contact")[int(rng.integers(2))]
        for i in range(cut, cut + int(rng.integers(1, 9))):
            channels[wires[name]][i] = None
        bad = {name}
    elif kind == "unknown_force_unit":
        dictionary[wires["finger_force"]]["unit"] = None
        bad = {"finger_force"}

    recording = dict(
        id="", units=names, frame="F1", clock="C1", mount="M1",
        accuracy=dict(position_m=0.0001, rotation_rad=0.0009),
        time=np.round(stamps * TICK / tick, 6).tolist(),
        marker_xyz=written(device(marker), 0.0001), marker_quat_xyzw=quats,
        object_xyz=written(device(parts), 0.0001), channels=channels,
    )
    if kind == "unregistered_frame":
        recording["frame"] = "F2"
    elif kind == "mount_changed":
        recording["mount"] = "M2"
    elif kind == "other_clock":
        recording["clock"] = "C2"
    elif kind == "unknown_length_unit":
        recording["units"] = dict(names, length=None)
    elif kind == "wrong_length_unit":
        other = "cm" if millimetres else "mm"
        recording["units"], frame["unit"] = dict(names, length=other), other
    elif kind == "no_orientation":
        recording["marker_quat_xyzw"] = None
    elif kind == "expired_frame":
        frame["valid_to"] = begin - rng.uniform(1, 20)
    elif kind == "expired_mount":
        mount["valid_to"] = begin - rng.uniform(1, 20)

    gap = kind in ("gap_60_1_ms", "gap_80_to_220_ms", "duplicate", "backwards", "reset", "missing_samples")
    answer = dict(
        group=group, format=fmt, normal=normal, kind=kind, time=true,
        tool_xyz=np.array([p for p, _ in poses]), tool_R=np.array([R for _, R in poses]), object_xyz=parts,
        left_contact=left, right_contact=right, finger_force=[ref.grip(t) for t in local],
        transitions={s + "_contact": (begin + ref.on[s], begin + ref.off[s]) for s in ("left", "right")},
        pulses=(pulse(held_out), held_out), bad=bad, absent=absent, break_at=cut if gap else None,
    )
    return recording, dict(frame=frame, mount=mount, clock=clock, channels=dictionary), answer


def _angles(A, B):
    """Accurate near zero, unlike acos of the trace."""
    chord = np.linalg.norm(A - B, axis=(1, 2)) / (2 * sqrt(2))
    return np.array([2 * asin(min(1.0, c)) for c in chord])


def score(result, answer):
    """Compare one translator output with the declared reference."""
    row = dict(
        group=answer["group"], format=answer["format"], expected="usable" if answer["normal"] else "refuse",
        kind=answer["kind"], status=result["status"], accepted=result["accepted"],
        reasons=";".join(result["reasons"]),
    )
    crossing = result["candidate"] is not None and answer["break_at"] is not None and (
        result["candidate"][0] < answer["break_at"] <= result["candidate"][1]
    )
    row.update(candidate=result["candidate"] is not None, candidate_crosses_break=crossing)
    channels = result["channels"]
    row["channels_wrongly_passed"] = sum(channels.get(c, {}).get("usable", False) for c in answer["bad"])
    row["channels_wrongly_refused"] = None
    if channels:
        good = {"left_contact", "right_contact", "finger_force", "wrist_force"} - answer["bad"] - answer["absent"]
        row["channels_wrongly_refused"] = sum(not channels[c]["usable"] for c in good)
    errors = dict.fromkeys((
        "position_mm", "object_mm", "rotation_deg", "sample_clock_ms", "pulse_ms", "contact_mismatches",
        "transition_ms", "force_fraction", "unsourced_rows", "bound_position_mm", "bound_rotation_deg",
        "bound_clock_ms", "bound_violations",
    ))
    if answer["normal"] and result["accepted"]:
        rows = np.array(result["rows"])
        distance = {k: np.linalg.norm(result[k] - answer[k][rows], axis=1).max() for k in ("tool_xyz", "object_xyz")}
        angle = _angles(result["tool_R"], answer["tool_R"][rows]).max()
        late = np.abs(result["time"] - answer["time"][rows])
        rate, n0, r0 = result["clock"]
        native, reference = answer["pulses"]
        pulse = np.abs(rate * (native - n0) + r0 - reference).max()
        mismatches, edges = 0, []
        for name, truth in answer["transitions"].items():
            seen = result["values"][name]
            mismatches += sum(a is not answer[name][i] for a, i in zip(seen, rows))
            change = [i for i in range(1, len(seen)) if seen[i] != seen[i - 1]]
            if len(change) != 2:
                mismatches += 1
                continue
            # A switch changed somewhere between two samples. Use the middle.
            edges += [abs((result["time"][i] + result["time"][i - 1]) / 2 - t) for i, t in zip(change, truth)]
        grip = answer["finger_force"]
        errors.update(
            position_mm=1000 * distance["tool_xyz"], object_mm=1000 * distance["object_xyz"],
            rotation_deg=angle * 180 / pi, sample_clock_ms=1000 * late.max(), pulse_ms=1000 * pulse,
            contact_mismatches=mismatches, transition_ms=1000 * max(edges, default=0.0),
            force_fraction=max(
                abs(v - grip[i]) / max(grip) for v, i in zip(result["values"]["finger_force"], rows)
            ),
            unsourced_rows=len(rows) - len(set(result["rows"])) + len(result["time"]) - len(rows),
        )
        bounds = result["bounds"]
        if bounds:
            errors.update(
                bound_position_mm=1000 * bounds["position_m"], bound_rotation_deg=bounds["rotation_rad"] * 180 / pi,
                bound_clock_ms=1000 * bounds["clock_s"],
                bound_violations=sum((
                    max(distance.values()) > bounds["position_m"], angle > bounds["rotation_rad"],
                    late.max() > bounds["clock_s"],
                )),
            )
    return row | errors
