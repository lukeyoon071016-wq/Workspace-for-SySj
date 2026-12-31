# Brown Project v0.4 — physical observability gate and original sensor audit

v0.5.2: frame queries require both `max_translation_error_m` and `max_rotation_error_rad` from the caller's offline precision budget. Omit either to obtain `UNKNOWN`. Reverse edges and chained rotations include lever-arm error; conflicting paths and nonfinite results cannot authorize use. Absolute numeric tolerances are not sensor calibration values. The ZIP range budget covers response-body bytes read by the client, including rejected payloads, not headers, TLS or transport buffers. A read with uncertain accounting stops further requests.

This step implements a fail-closed physical coordinate/wrench evidence contract, joins original board pose metadata, tests a conditional board-frame hypothesis against shuffled controls, and audits two actual native high-rate HDF5 recordings. It does not train or deploy a robot policy.

## Reproduction

Python 3.11+, versioned dependencies in requirements.txt. First reproduce the v0.3 derivative data and generated records (see contact_v03/README.md). Then from repo root:

```sh
python -m pip install -r observability_v04/requirements.txt
python observability_v04/acquire_pose.py .brown-observability-input
# Optional original archive index via bounded public Range requests (not whole 58.9 GB):
python observability_v04/rangezip.py .brown-observability-input
# Exactly two prespecified members; ~106 MB on wire, ~444 MB unpacked.
python observability_v04/rangezip.py .brown-observability-input/native --select observability_v04/native_selection.json
python observability_v04/audit.py --poses .brown-observability-input/tuwien_poses.zip --raw .brown-contact-input/reassemble --records .brown-contact-output/records.json --out .brown-observability-output
python observability_v04/shuffle_diagnostic.py --poses .brown-observability-input/tuwien_poses.zip --raw .brown-contact-input/reassemble --records .brown-contact-output/records.json --out .brown-observability-output
python observability_v04/native_audit.py .brown-observability-input/native .brown-observability-output
BROWN_V04_RAW=.brown-observability-input BROWN_V04_OUT=.brown-observability-output python -m unittest discover -s observability_v04 -p 'test*.py' -v
```

The original raw files stay local. The range reader requires HTTP 206, exact Content-Range and byte count; it bounds network bytes and refuses a whole-archive response. Python ZIP decompression checks each selected member CRC; checked-in member_manifest.json records member hashes. The **whole data.zip is not downloaded or MD5-verified**. poses.zip is verified against published MD5 and local SHA-256. A previous aborted selection included a documented camera-issue recording; it was stopped before native data inspection, and final selection excludes all ten documented issue recording names, as required by the contract.

On Windows, Python can prefer an expired cached intermediate over the valid chain supplied by the server. If the default HTTPS connection fails specifically with certificate expiration, the acquisition scripts retry once using the Windows `ROOT` store for server authentication. Hostname, chain and validity checks remain enabled. Explicit `SSL_CERT_FILE` or `SSL_CERT_DIR` settings take precedence. No system certificates are changed.

## Interfaces

- geometry.py: SE(3), frame graph with explicit proof type, metric units, calibration validity interval, uncertainty bounds and scope; rejects missing paths and inconsistent paths. Wrench conversion requires SI units, known moment origin and evidence; translates torque via lever arm as well as rotating axes. Exact mathematical tests use synthetic fixtures only; measurements and evidence audit are real. The software checks declarations, not authenticity of arbitrary caller-supplied evidence; it does not propagate metrological covariance or certify task tolerances. No candidate is executable.
- audit.py: exact recording-name join; each known board pose is a static snapshot, not a verified frame bridge. Checks 149 real queries, all unresolved. A/B/C/D endpoint consistency diagnostic uses held recordings, source success annotation, and annotated end boundaries; not a prospective classifier or a known hole centroid.
- shuffle_diagnostic.py: explicitly post-hoc control to explain why adjacent-session shuffle is weak, no change to H2.
- native_audit.py: original clock axes, numerical role and native units, regular 30 Hz nearest-neighbor proxy; no implicit cross-stream synchronization or contact truth. Preserves raw sensor sample lineage and peak indices.
- source_evidence.json: actual official record, pinned source-code Git blobs, availability and specific unresolved semantics. Defaults in code are not actual run-specific calibration.
- results.json, endpoint_residuals.csv, native_results.json: aggregate and per-record evidence; no raw datasets redistributed.

## Source attribution

REASSEMBLE: Daniel Sliwowski, Shail Jadav, Sergej Stanovcic, Jędrzej Orbik, Johannes Heidersberger, Dongheui Lee; [DOI 10.48436/0ewrv-8cb44](https://doi.org/10.48436/0ewrv-8cb44), [paper](https://arxiv.org/abs/2502.05086), [source code](https://github.com/TUWIEN-ASL/REASSEMBLE). Original pose metadata and native HDF5 selected under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); code inspected under MIT upstream license. The [LeRobot derivative](https://huggingface.co/datasets/robot-lev/reassemble/tree/37d242d3532fb17b6f749a26dad6d7aaacf810cd), CC BY 4.0, is the v0.3 numerical source for matched endpoints. Brown derives aggregate residuals, sensor sampling loss and evidence fields. Neither the original archive nor derivative raw records are redistributed.

NIST DOI 10.18434/T4/1500929 and Zenodo DOI 10.5281/zenodo.6364950 were relevant independent acquisition candidates but file requests returned HTTP 403; no bypass or experimental use.

## Next decision

Core translator may be used as an offline data-quality/audit product. No evidence of learned skill transfer or actual task savings. Require a calibrated, time-valid frame graph in measured SI, known tool/object transform, fixture target geometry, independent contact/effect labels and coverage/uncertainty before testing successful cross-hardware state-transition reuse. Do not scale H2 or assert true calibration from retrospective endpoint consistency.

## TLS 오류가 발생할 때

PC의 날짜·시간과 신뢰하는 인증기관, 네트워크 프록시를 확인하세요. 인증서 검증은 끄지 마세요.
이미 받은 파일 또는 정상적으로 연결되는 PC에서 복사한 파일은 저장소 루트에서 아래와 같이 검증합니다.
첫 명령에는 원본 poses.zip을 .brown-observability-input/tuwien_poses.zip으로 저장하세요.
두 번째 명령은 native_selection.json에 지정된 HDF5 두 파일이 native 폴더에 있을 때만 실행합니다.

```sh
python observability_v04/acquire_pose.py .brown-observability-input --offline
python observability_v04/rangezip.py .brown-observability-input/native --select observability_v04/native_selection.json --offline
```

오프라인 모드는 네트워크 요청 없이 저장소에 고정된 크기와 SHA-256을 대조합니다.
메타데이터를 새로 받지 않으며, 두 센서 파일이 모두 일치하면 로컬 검증 기록으로 member_manifest.json을 갱신합니다.
실패하면 이전 기록이 남아 있을 수 있으므로 다음 분석을 중단하세요. v0.3 입력은 별도로 필요합니다.
