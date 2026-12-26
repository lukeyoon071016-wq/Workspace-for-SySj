# Brown v0.4 — observability and original sensor measurement (2026-12-26)

## Verdict

H1 source integrity and join/gate engineering: PASS. Physical observability: **BLOCKED**. H2 conditional endpoint consistency: **NOT_SUPPORTED** under the predeclared negative-control criterion. H3 bounded native audit completed. No new robotic execution, independently verified contact effect, or training cost reduction established.

### H1 actual source acquisition and evidence gate

Official TU Wien poses.zip (89,431 bytes) verified with published MD5 and SHA-256. All 153 board pose JSON entries parse; 149/149 exact match to derivative recording names; four additional entries not present in derivative, preserved as unmatched. 149/149 actual controller-base-to-board frame graph queries correctly return UNKNOWN: the source labels the board a world-frame snapshot, and source code contains a Robot_base transform lookup but the actual pose-write call is commented out in the inspected version. No run-specific proof that mocap frame equals robot controller base, or continuing validity of snapshot. No observed continuous held-object transform, target-hole geometry in board frame, independent contact/effect label, synchronized clock mapping or sufficient calibration uncertainty. Source code for compensated base F/T includes both rotation and translation-induced torque shift: torque about a new origin is not the same physical quantity as torque about the sensor. Actual mounted offset and units not verified for each recording.

The evidence gate enforces the missing requirements rather than deriving false states. The software does not validate the truth of arbitrary external evidence or propagate calibration error into a certified tolerance.

### H2 matched retrospective geometry results

897 actual successful annotated insertion endpoints, 17 target task strings, all held out by recording-group fold, using other-recording task references only. Last-five-row median from the annotated end; not prospective prediction or true hole center. Numbers are in SOURCE NATIVE xyz units, not asserted to be metres.

| Condition | Task-macro mean of median residual |
|---|---:|
| A: native EE coordinates | 0.241452 |
| B: subtract matched board position | 0.285125 |
| C: subtract and inverse-rotate matched board | 0.028089 |
| D: same transform with next recording's board snapshot | 0.028545 |

C vs A reduction 88.37%; C vs adjacent-shuffled D reduction only 1.60%, below the 20% prespecified criterion. **Do not claim calibrated geometry.** Frame/unit identity was an explicit hypothetical condition in the arithmetic, not a verified fact. The full state effect still unobservable.

Post-hoc diagnostic (not confirmatory): 20 deterministic random derangements of recording-to-board mapping had median macro residual 0.284497; median board snapshot translation difference for adjacent shuffle 0.013880 vs random 0.431770 (source native units). Adjacent sessions share similar board snapshots, making the predeclared shuffle a difficult control. This is conditional evidence that board information may be useful across differing placements, not proof of exact transform or physical tolerance. The H2 verdict remains unchanged.

### H3 original asynchronous high-rate sensors

Original official archive: data.zip 58,881,334,586 bytes; 149 indexed HDF5 members. Selected the two smallest compressed eligible recordings excluding all documented issues. 105,605,998 bytes transferred for final extraction (55 successful range requests, includes ZIP metadata); 443,854,471 bytes original HDF5 recovered, CRC and SHA-256 verified on selected members. Additional index request 17,506 bytes; a previous aborted selection request was not used and its transfer count was not retained. Whole archive checksum not verified. 2/2 actual original recordings inspected, all declared numerical streams had valid monotonic clocks and finite data. Source hand-camera cadence sanity check approximately 30 Hz does not independently establish shared clock offset.

| Recording | Measured F/T mean Hz | Compensated F/T mean Hz | Pose mean Hz |
|---|---:|---:|---:|
| 2025-01-09-19-14-15 | 1000.04 | 563.44 | 574.88 |
| 2025-01-13-19-04-46 | 1000.01 | 522.78 | 578.90 |

Mean rate computed (samples-1)/(last-first time). Native instantaneous intervals are irregular; median inverse interval, not equivalent to mean, is recorded in native_results.json. Source numeric timestamp seconds consistent with hand camera cadence. Three insertion windows (one Ethernet, two BNC) examined, 12 stream-window comparisons for four F/T streams. Native peak norm vs regular 30 Hz nearest-neighbor proxy in same annotated interval:

| Stream | Median fractional loss | Largest loss |
|---|---:|---:|
| Measured force | 0.22% | 2.61% |
| Compensated base force | 0.43% | 3.21% |
| Measured torque | 1.57% | 5.11% |
| Compensated base torque | 0.24% | 2.08% |

0/12 comparisons exceeded 10% loss. This is not actual derivative reconstruction and only a tiny selected sample. The tested peak statistic did not establish that high-rate data is required; no claim for short transients, impulse, alignment, control bandwidth or contact classification. No force or torque physical unit masks upgraded on this basis.

### Engineering

18/18 new tests pass (12 property/unit and 6 actual-data). Includes SE(3) invariants, quaternion double-cover, evidence/time/scope, inconsistent graph, immutable edge, wrench origin shift and power preservation for 20 synthetic fixtures, clock/nearest-sample peak bound, real archive CRC/SHA and joined recording checks. Previous v0.1–v0.3 software unmodified and regression tests re-run: 12 Node core + 17 v0.2 Python + 15 v0.3 Python, all pass (62 total including v0.4). Existing browser UI test was not rerun. Source values not fabricated.

### Next gate

Freeze this as data-observability infrastructure. A real calibrated insertion pilot must provide an independent transform and tolerance measurement, target geometry, dynamic object state, force/torque sensor origin, measured clock relationship and independently verified contact/event/effect. Only then can Brown test reuse under different embodiments at equal task success and target demonstrations. Public NIST and Zenodo file retrievals returned HTTP 403, not part of the experimental corpus.
