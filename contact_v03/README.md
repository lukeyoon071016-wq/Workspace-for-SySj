# Brown v0.3 — contact-rich state transition pilot

This is the next empirical layer of Brown Project: a contact-rich data reader and evidence-bearing transition-candidate generator. It is not a controller, no new skill is executed, and no training savings are established. v0.2 remains intact.

## Reproduce

v0.5.2: regenerate `features.npz`, `records.json` and `reassemble_summary.json` together. Evaluation now requires pinned source Parquet and metadata for a full row-by-row replay, even when the cached feature binding matches. The 30 Hz derivative window requires at most 50 ms per interval for pose, compensated force and torque. This checks the resampled table only; it cannot establish native sensor continuity. Quaternion signs are canonicalized before enforcing continuity.

`evaluation.json` now includes `retrospective_failure_review` for each model. These are pooled counts on included held-out segments with failure as the positive class. Exclusions are reported by outcome. Precision, recall and prevalence describe the annotated sample; they do not establish warning lead time or recovery success. The original group-macro balanced accuracy and decision rule remain unchanged.

Run from repository root with Python 3.11+ and a local scratch directory. Tested package versions in requirements.txt. Acquisition uses original public repository revisions and tabular files only (~463 MB), verifies immutable upstream SHA/Git blob hashes and local SHA-256; no image/video/audio download.

```sh
python -m pip install -r contact_v03/requirements.txt
python contact_v03/acquire.py .brown-contact-input --dataset reassemble --workers 4
python contact_v03/acquire.py .brown-contact-input --dataset piper --workers 6
python contact_v03/contact.py .brown-contact-input .brown-contact-output --dataset reassemble
python contact_v03/contact.py .brown-contact-input .brown-contact-output --dataset piper
OPENBLAS_NUM_THREADS=1 python contact_v03/evaluate.py .brown-contact-output --raw .brown-contact-input
OPENBLAS_NUM_THREADS=1 python contact_v03/diagnostic.py .brown-contact-input .brown-contact-output
BROWN_RAW=.brown-contact-input BROWN_OUT=.brown-contact-output python -m unittest discover -s contact_v03 -p 'test*.py' -v
```

Raw inputs and generated outputs stay local. The checked-in source_manifest.json gives full acquisition and upstream integrity records. record_index.csv maps every eligible annotated window to the original shard/global row indices (inclusive). predictions.csv contains both task and family held-out outputs. results.json contains all fold metrics and diagnostic summaries; re-run code for full NPZ/JSON and detailed folds. Guardrail: no controller can consume a candidate as executable by default.

## Interfaces and scope

- **Reassemble**: verify all 1,433,406 frames across 149 source recordings against episode metadata, inspect all nine numeric channel families. Materialize only eligible first 30 rows of insertion segments into typed NPZ+JSON. Pose (xyz+wxyz), measured F/T and compensated base F/T are distinct, source units & frames unregistered (card does not explicitly establish units or common calibration). Native position and wrench norms are not claimed as meters / newtons. Rotation delta uses documented quaternion representation and radians. Next EE target is source-derived, not claimed to be original actuator command.
- **Piper**: materialize the 100 native state/action/effort recordings with masks; 14 channels per array, terminal marker separate. No claim of wrist wrench, outcome or common kinematics from metadata. Source card title says “Pick Blue Cube” but its body describes square insertion; no independent video/geometry verification because visual data are intentionally not acquired. Treat task and hardware claims as source annotations.
- **Transition**: prefix-local candidate states = two binary observations (relative force norm change, relative movement); each includes before/after measurements, native-coordinate path/net displacement, orientation delta, source row boundaries, masked values, and explicit unknown contact/object effect. No physical threshold calibrated, no contact truth. EXAMPLE.json is a small attributed derivative illustrating the representation; includes actual measured values from the published dataset.
- **Evaluation**: fixed first 30 rows, task/recording-group disjoint, source success annotation only as target. No full segment duration or end used in classifier features. The later-window diagnostic is post hoc, uses an annotated end boundary and is NOT deployable early prediction.

## Attribution and license

REASSEMBLE: Daniel Sliwowski, Shail Jadav, Sergej Stanovcic, Jedrzej Orbik, Johannes Heidersberger, Dongheui Lee, “REASSEMBLE: A Multimodal Dataset for Contact-rich Robotic Assembly and Disassembly” ([arXiv:2502.05086](https://arxiv.org/abs/2502.05086), [TU Wien dataset DOI 10.48436/0ewrv-8cb44](https://doi.org/10.48436/0ewrv-8cb44)). We used [robot-lev/reassemble](https://huggingface.co/datasets/robot-lev/reassemble/tree/37d242d3532fb17b6f749a26dad6d7aaacf810cd), a CC BY 4.0 **derivative** nearest-neighbour 30 Hz representation, not the original 54.8 GiB multirate HDF5 archive. Our processing selects numerical prefixes, derives features and candidate intervals, and retains provenance. Example and data-derived outputs attributed to authors and derivative under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
[Josephzzz/eval_peg-in-hole](https://huggingface.co/datasets/Josephzzz/eval_peg-in-hole/tree/24c2b3f11b65cb4b247f59c84b7971a47860d32c), Apache-2.0 according to card. Raw data not redistributed. No claims of comprehensive industry coverage.

## Next decision

Do not proceed to autonomous training or increase model complexity based on these results. Need calibrated relative object/fixture pose, force/torque frame, contact regime, synchronized native high-rate data, and independent outcome/effect measurements. First build an observability contract and source-level QC on those measured inputs. Only then test genuine reusable state-change primitives, held-out geometry and new hardware with actual execution. No assumption that early failure prediction is physically possible from present observations.
