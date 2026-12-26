# Brown v0.3 — empirical contact-rich insertion pilot (2026-12-26)

**H1 core conversion and integrity: PASS. H2 early success recognition with added state-transition features: NOT_SUPPORTED.** No stable physical intervention, actual execution, robot-to-robot skill transfer, or target demo savings shown. Do not scale the current primitive implementation as if validated.

## Actual source evidence

| Source | Acquired files | Source recordings | Tabular frames verified | Output |
|---|---:|---:|---:|---|
| REASSEMBLE 30 Hz derivative / Franka | 15/15 | 149 | 1,433,406 | 1,139 insertion prefixes (34,170 rows) |
| AgileX Piper source native | 102/102 | 100 | 50,000 | 100 native episodes |
| Total | 117/117 | 249 | 1,483,406 | 84,170 rows materialized |

463,277,237 bytes acquired; all selected files checked against pinned upstream Git/LFS hash and sizes and local SHA-256. No failures. Source derivative has 4,845 contiguous nonnegative annotated blocks (not necessarily equivalent to the original paper's 4,551 demonstrations). Of 1,163 insertion blocks, 22 excluded from five documented problematic recordings and 2 shorter than 30 rows. 1,139 remaining, 897 success/242 failure as source labels. 9,430 sensor-change candidate intervals extracted; no contact ground-truth labels or object-state/effect verification. Finite-value masks on all declared numerical channels show zero nonfinite cells in this derivative, not proof of valid original sensor values, because resampling/imputation may conceal missingness.

The Piper derivative has no verified wrist force or success field; 14-wide effort is not a Cartesian wrench. No cross-robot success classifier was attempted.

## Prespecified H2 early prefix results

Balanced accuracy macro across eligible held groups. Identical classifier and underlying first 30 rows; training excludes test session folds AND held task/family. A = ordinary axis-wise statistics/bins; B = A + relative displacement/rotation/wrench magnitudes and candidate transitions. Tests require >=5 successes/5 failures per pooled group and >=2 per fold class. Primary support threshold +5pp.

| Split | Eligible groups | Evaluated S/F | A | B | B–A |
|---|---:|---:|---:|---:|---:|
| Held task string + held recordings (primary) | 16 | 660/226 | 49.94% | 46.78% | -3.16 pp |
| Held object family + held recordings (stricter) | 9 | 824/238 | 49.55% | 48.70% | -0.85 pp |

118 + 76 = 194 fitted/evaluated classifiers; 26 primary and 7 stricter folds excluded per frozen sparse-class criteria. Same recording is never in both training and test within a fold. Folds and repeated grouping are not independent. Held family is a semantic proxy, no measured geometry available. Both conditions near chance; the data and representation do not support the early-outcome hypothesis. We do not conclude that all possible early predictors fail.

## Post-hoc observability diagnostic (NOT a prospective test)

After H2 was examined, compare final 30 rows of the same 1,139 segments. Fixed same models/splits; last-window boundaries are annotated and outcome-correlated, unavailable at onset. Do not treat this as early prediction, data efficiency, or proof of causal timing. All records matched.

| Held group | Early A | Late A | Early B | Late B |
|---|---:|---:|---:|---:|
| Task string | 49.94% | 69.38% | 46.78% | 65.15% |
| Object family | 49.55% | 69.80% | 48.70% | 66.69% |

The late-sensor windows contain more discriminative outcome-correlated information for this classifier; added candidate features do not provide a gain even in the retrospective diagnostic. This is evidence to prioritize observability, not to tune the failed primary test.

## Engineering

15/15 Python tests passed (8 property/unit checks, 7 actual-data checks), including 15 random rigid rotations/translations of added invariant features, quaternion sign equivalence, no fabricated timestamps, candidate source intervals, exact upstream hashes, role separation and held-recording disjointness. The complete corpus was re-converted after adding provenance-bearing pre/post/delta descriptions to the candidate output. Re-evaluation matched the original results bit for bit; no classifier features were changed after inspecting H2. v0.2 retained. No UI work or hardware control performed.

## Frozen next gate

No business/data-savings claim yet. To continue, require explicit object/fixture relative pose, calibrated wrench units/frame and valid contact/outcome evidence rather than mere device trajectories. A small future benchmark should compare actual task execution at equal demonstration time across distinct robot hardware; evaluate held-out target geometry and safety separately. If physical state transitions cannot be independently observed, return unknown rather than fabricate abstractions. Stop optimizing present first-second outcome classifier: failed hypothesis in this test, no technical advantage shown.
