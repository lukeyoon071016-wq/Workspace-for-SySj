# Brown Project / Physical Bridge — v0.2 real-data pilot

Converts permissioned public robot logs into explicitly typed, provenance-bearing experiences and emits **kinematic candidate** motion/dwell segments. A candidate is not an executable skill, an observed contact, a successful grasp or evidence of robot-independent transfer. Keep the Brown Project's longer-term state-transition and reusable-skill objective distinct from this first experiment.

## Reproduce locally

Python 3.11+; install the tested package versions (see requirements.txt). From the repository root:

```sh
python -m pip install -r real_data/requirements.txt
python real_data/acquire.py .brown-input --workers 4
# Repeat acquisition if transient errors occur; inspect manifest.json.
python real_data/convert.py .brown-input .brown-output
python real_data/experiment.py .brown-input experiment_results_local.json
python real_data/experiment.py .brown-input historical_replay.json --legacy
BROWN_RAW=.brown-input python -m unittest discover -s real_data -p 'test*.py' -v
node prototype/test.js
```

The acquisition is pinned to immutable upstream revisions. Raw data and generated full NPZ files are deliberately not committed. The checked-in `source_manifest.json` acquisition manifest identifies the actual fetched set, errors, checksums, and licenses. Downloads require network, ~43 MB for this pilot. Keep generated data outside Git. ALOHA video streams are not fetched. For an exact reported result use the manifest's acquired set and verify SHA-256; subsequent retries can add previously missing files and change the experimental sample.

## Interfaces

- `acquire.py`: requests actual source files; emits per-file URL, revision, SHA-256, byte count, status; never creates synthetic replacements.
- `convert.py`: checks byte integrity and source time/order, produces JSON metadata + compressed NPZ (numeric value and validity mask per channel), source row provenance, distinct measurement/command/annotation/estimate/derived/native/reserved categories. Unknown units and frames stay unknown. Each episode metadata contains source record and candidates. `summary.json` includes failures; ALOHA parses the official parquet with per-episode cardinality checks.
- `experiment.py`: the default descriptive audit trains only on original training episodes outside the held mass and scores original test episodes of that mass. Validation is reserved. The five seeds reuse the same 12 test episodes across the six folds. `--legacy` reproduces the frozen mass-only H2 comparison and its original threshold. Both report whether the observed baselines leave 5 percentage points of headroom. Incomplete inventories cannot support H2. Neither evaluation measures robot execution or training savings.
- `test_real_data.py`: tests original-source cardinality, every NAD source column, unit transformations, mask correctness, feature isolation, candidate lineage, and failure behavior. No data parsing tests silently skip missing real input.
- `RESULTS.md`: actual results, limitations, next gate.

## Data register

| Public source | What we actually access | Rights and limits |
|---|---|---|
| [NAD paper](https://arxiv.org/abs/2607.11734) / [pinned dataset specification](https://github.com/Frank-ZY-Dou/Dynamics-Modeling/blob/101d5e4cb2cd866b30c93af6913e32b2fdce09a8/NeuralActuator/docs/dataset.md) | OpenManipulator-X, SO-101, Franka Panda hardware CSV trajectories | MIT per upstream; no claim that raw research recordings are factory production logs |
| [ALOHA static tape](https://huggingface.co/datasets/lerobot/aloha_static_tape/tree/92955878beb0da15eee5d4d869841577f87e903e) | State/action parquet and metadata, 50 episodes; no video | Apache-2.0 per dataset card; no physical unit/axis conversion without authoritative mapping |
| [Zenodo Delta wheel assembly](https://zenodo.org/records/13641620) | Catalog metadata only; file/API HTTP 403 | CC BY 4.0 per catalog; excluded from experiments, known label quality issue |
| [REASSEMBLE](https://arxiv.org/abs/2502.05086) | Paper/catalog only; HDF5 multimodal assembly candidate | Not acquired; verify file access and rights before ingest |
| [DROID](https://droid-dataset.github.io/) / [Open X-Embodiment](https://robotics-transformer-x.github.io/) | Catalog references; future adapter targets | No actual sample processed here; review each constituent dataset's license and conventions |

## Degraded mode / boundaries

No world-state observation => no claim of held/inserted/assembled/success. No known calibration => no common Cartesian coordinate frame. Unknown ALOHA units => retain native state/action; no kinematic segmentation. Missing force => masked NaN, never zero. Corrupted time/channel layout => reject the episode and record why. No autonomous actuation is implemented. Hardware transfer requires physical limits, kinematics, action mapping, safety interlocks, and independent real control trials.

The next meaningful experiment adds full multimodal evidence for a *single* contact-rich skill (e.g. insert/align) with real success and failure labels; compare held-out object geometry and unseen robot, using task performance and collection effort rather than classification accuracy. Do not scale the dataset or automate ingestion until the semantic contract and transfer hypothesis justify it.
