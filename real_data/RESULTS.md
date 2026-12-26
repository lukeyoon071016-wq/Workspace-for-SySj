# Brown Project v0.2 — real-data experimental record, 2026-12-26

## Verdict

- H1 **PASS (core semantic conversion)**: all 130 selected original files acquired after retries, 178 episodes converted with zero parsing failures. No invented measurements. 17 Python tests and existing 12 Node core tests pass. The existing UI test could not run because this environment lacks the Playwright browser executable; no new UI verification claimed.
- H2 **NOT SUPPORTED**: all 120 predeclared trajectories are available, all 6 direction/mass folds and 5 seeds per label budget evaluated (480 fitted/evaluated models). At k=2, adding motion/dwell primitives to source+target baseline gives only +0.33 percentage points, below the predeclared +5pp minimum. This is a valuable negative result, not proof that segmentation never helps. No robot control, transfer of executable skills, production economics, or 90% data reduction demonstrated.

## Actual acquisition and conversion

130/130 files, 42,812,362 bytes (42.81 MB decimal). NAD from pinned GitHub revision, ALOHA from pinned LeRobot revision on HF. Includes source metadata. Initial parallel raw requests experienced transient HTTP 503; the final missing file was recovered from the same pinned public GitHub Contents API, with Git blob hash and SHA-256 checked; no records silently substituted.

| Platform | Episodes | Samples | Recorded duration, s | Motion/dwell candidates |
|---|---:|---:|---:|---:|
| OMX | 63 | 52,397 | 894.90 | 8,093 |
| SO-101 | 60 | 38,776 | 621.86 | 2,141 |
| Franka Panda | 5 | 4,666 | 74.49 | 1,253 |
| ALOHA | 50 | 35,000 | 699.00 | not generated (units not declared in metadata) |
| **Total** | **178** | **130,839** | **2,290.25** | **11,487** |

Durations sum per-episode last-minus-first timestamps, not acquisition wall time; samples are not synchronized multimodal frames or independent training examples. Candidate counts are unvalidated kinematic segments; granular segmentation is noisy and does not prove physical comparability.

### Crucial semantic evidence

- Only one OMX sensor recording in the pilot has measured force: 1,626 valid force scalar cells.
- 125 payload-label episodes: 71,243 valid derived/annotated weight scalar cells, 208,258 masked scalar cells. None becomes measured force.
- Two explicit no-force/reference recordings: all 6,390 force cells unavailable. 157,191 reserved gripper-force cells in OMX are masked despite source zeros.
- SO-101 current/load register counts not relabeled as amperes or newtons. Velocity conversion applies 2π/4096 rad per encoder step and voltage applies 0.1 V per decivolt according to source. OMX current mA → A.
- Franka external torque estimated, not direct force. ALOHA has native 14-wide state/action; no unsupported SI conversions. All platforms retain unknown object state; no success inferred from terminal or jaw position.

## H2 recognition results

Balanced accuracy (%), macro mean across held-out mass and robot directions with five deterministic target label draws per fold. 120 actual task-recording episodes: 2 platforms × 2 tasks × 3 payloads × 10 episodes. Train only on other payloads; whole trajectory held out. All four conditions consume the same target example identities for a given draw; 20 target test episodes per fold. Same classifier/scaler; source additions use 40 source episodes. Labels k **per class**.

| k target labels per task | A: target baseline | B: source+target baseline | C: source+target candidate features | D: target candidate features |
|---:|---:|---:|---:|---:|
| 1 | 75.00 | 95.67 | 95.17 | 68.17 |
| 2 (primary) | 94.50 | 97.17 | 97.50 | 95.17 |
| 4 | 97.83 | 97.00 | 97.50 | 98.33 |
| 8 | 99.50 | 97.67 | 97.83 | 99.67 |

Primary C–A +3.00pp, C–B +0.33pp, C–D +2.33pp. Fail both required +5pp improvements; no confirmatory performance claim. At k=1, source augmentation B–A +20.67pp, but adding Brown's current primitive representation makes B 0.50pp worse. The notable observation is that a simple harmonized kinematic representation enables a low-label classifier on these two recorded task families, NOT that a learned skill can be replayed. At higher target-label budgets, source augmentation can hurt. Direction differences reflect distinct robot distributions. Repeated draws share held-out episodes, so do not treat the 480 evaluations as independent samples.

The contract was written before corpus evaluation, after schema samples and literature review. Earlier incomplete runs are developmental diagnostics; the final complete corpus follows the same contract and feature definitions. Independent prospective tasks and external robots remain untested.

## Decisions and next gate

Do not broaden to a model-training platform. Preserve the translator as an interface layer, with measured physical effects plus calibrated frame/tool geometry as the next differentiator. Current learned representation is only joint-motion statistics, not a physical knowledge compiler. Test insert/align on independently held-out geometries and robot embodiments using real force/torque and object pose plus failure labels, with task execution success independent of the policy. Compare raw/normalized baseline, segmentation baseline, and state-transition representation at equal demonstration time. Freeze the threshold and policy before evaluation. If no reduction in required target examples or successful task transfer, remove the primitive layer rather than optimizing it.

Published files: source_manifest.json (exact upstream URLs, revision, license, size, SHA-256; full original bytes NOT redistributed); results.json (aggregates); experiment_results.json (per-draw metrics, confusion matrices and selected target IDs); source, tests, and reproducibility instructions. Zenodo delta assembly HTTP 403; REASSEMBLE, DROID and Open X references not processed. No assertions of comprehensive coverage of public robotics data.
