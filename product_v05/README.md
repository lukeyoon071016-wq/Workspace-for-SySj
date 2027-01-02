# Brown Workbench v0.7 — 로컬 피지컬 AI 데이터 변환 작업대

[통합 실행](../BUILD.md) · [전이 실험](../transfer_v06/README.md). 기존 데이터 카탈로그와 실험은 같은 로컬 서버를 사용한다. 실험 결과와 모의 시연은 실제 학습 승인 기록에 섞이지 않는다.

> [안정화 변경 사항 및 기존 저장소 갱신](STABILITY.md). 이전 재변환 승인은 자동 승계하지 않는다. NAD와 접촉 자료는 원본을 지정하여 다시 가져온다. 내보내기에는 새 파일 이름이 필요하다.

Brown Project의 초기 제품은 **서로 다른 로봇 시스템의 실제 운용 기록을 물리적 의미와 출처를 잃지 않고 AI 학습에 사용할 수 있는 표현으로 만드는 오프라인 소프트웨어**다. 장기 연구 목표인 재사용 가능한 상태 변화/기술 단위 추출은 그대로 유지한다. 지금 제품은 그 기술을 이미 달성했다고 주장하지 않는다.

> **v0.5.1 신뢰성 수정:** [친구의 기술 검토](../BROWN_PROJECT_TECHNICAL_REVISION.txt)의 P0 반례를 재현 후 수정했다. 원본 바이트 해시 일치만으로는 지도학습용 승인을 할 수 없다. 현재는 고정된 NAD 원본 128개 CSV만 원본 재변환·정확한 수치·스키마·행 범위·시계·원본 분할 대조에 통과할 수 있다. 나머지 어댑터는 열람 전용이다. [수정 결과](INTEGRITY_RESULTS.md)와 [불변 조건 계약](INTEGRITY_CONTRACT.md).

## 1. 실행 (Windows / Linux / macOS)

Python 3.11+ (검증 환경 3.12). 저장소 루트에서:

```sh
python -m pip install -r product_v05/requirements.txt
python product_v05/cli.py --store .brown-workbench serve --demo
```

브라우저에서 http://127.0.0.1:8765 를 연다. Windows는 `python` 대신 `py`를 사용할 수 있다. 실행을 중단하려면 터미널에서 Ctrl+C. GPU, API 키, 외부 AI 모델은 필요 없다. 설치/원본 취득 이후 오프라인 작동. Windows에서 Chrome을 사용해 데스크톱 화면과 모바일 크기 화면, 한글 경로, CSV 가져오기, 그래프 범위 지정, 검색·선택, ZIP 다운로드와 재읽기를 확인했다.

첫 실행은 공개 연구 데이터 5기종에서 고른 **30행씩의 실제 수치 발췌(총 150행)**를 로컬에 등록한다. 예시이며 원본 바이트 검증을 하지 않으므로 정식 학습용 관측→명령 파일 내보내기는 막혀 있다. `--demo` 없이 실행하면 기존 로컬 스토어 또는 빈 작업 공간을 열 수 있다. 원본/런타임 파일은 커밋하지 않는다.

## 2. 제품 워크플로

1. **가져오기:** NAD 사양 CSV(OMX, SO-101, Franka), v0.2/v0.3 JSON+NPZ, v0.1 예시 JSON. 전체 v0.2/v0.3 및 원본 HDF5는 CLI에서 일괄 등록한다. 사용자 업로드는 규격과 힘의 의미를 사용자가 선언하는 방식이며, 원본 공식 인증을 자동 부여하지 않는다.
2. **번역·검증:** 원본 시계열, 실제 센서 측정, 기록된 명령, 추정/주석, 예약 필드를 구분한다. 단위·프레임·채널 폭·값 마스크·원본 바이트 SHA-256·원본 행을 기록한다. 알려지지 않은 단위/좌표계는 보존하고 결손은 null, 물리적 의미가 없는 예약값은 마스크한다.
3. **경험 탐색:** 로봇, 기록 종류, 작업 검색, 동일 규격 선택, 센서 그래프(최대 6축, 구간별 극값·결손 위치 보존, 원본 샘플 범위 확대), QA·출처, 상태 변화 후보 최대 30개 미리보기. 전체 후보는 export 메타데이터에 저장한다. 후보는 기술/성공/실제 접촉으로 인증하지 않는다.
4. **내보내기:** Arrow/Parquet ZIP. `data.parquet`, `records.jsonl`, `manifest.json`, `observability.json`. 일반 경험 모드는 마스크·unit·frame·원본 행과 선언된 역할(declared_role), 역할 검증 상태(role_status)를 보존한다. 미검증 기록의 role은 unverified이다. 지도학습 준비 모드는 동일 규격의 현재 NAD 원본 재변환 검증 증거와 원본 분할이 있는 전체 기록만, 실제 관측과 기록 명령의 유효한 행 쌍만 추출한다. 로봇 실행·인과적 행동 타이밍·LeRobot/RLDS 직접 호환은 인증하지 않았다.
5. **학습 분할:** 등록된 원본 분할(train/validation/test)을 보존한다. 분할 근거 없는 기록은 unassigned이며 자동 학습 분할을 만들지 않는다. 같은 원본의 파생 prefix/native 기록은 그룹 단위로 묶인다. 다른 파일에 걸친 동일 배치/동일 물체/운영 조건까지 완전 독립임을 보장하지 않는다.

ZIP에 여러 분할이 함께 들어갈 수 있다. 학습에는 `split == "train"`만 사용한다. `manifest.json`에 비어 있는 분할과 미배정 기록 수가 남는다. `observability.json`은 선택한 모든 기록의 원본이 확인되고 관측 보고서의 세션 목록에 포함될 때만 해당 보고서를 담는다. 기존 저장소에 세션 목록이 없으면 아래 `audit` 명령으로 보고서를 다시 등록한다.

CLI는 대용량, UI는 작은 묶음에 적합하다. UI의 요청 38 MiB, 단일 업로드 25 MiB, 최대 500 기록/20만 source rows, 128 MiB ZIP 제한을 넘어가면 CLI를 이용한다. SQLite+NPZ 로컬 카탈로그이며 멀티유저 서버 또는 현장 실시간 로봇 제어용이 아니다.

## 3. 전체 데이터 재현

먼저 [v0.2](../real_data/README.md), [v0.3](../contact_v03/README.md), [v0.4](../observability_v04/README.md)의 공개 원본 취득과 변환을 수행한다. 각 단계의 원본 출처 및 SHA-256 기록을 보존한다.

```sh
python product_v05/cli.py --store .brown-actual ingest .brown-output --raw .brown-input
python product_v05/cli.py --store .brown-actual ingest .brown-contact-output/segments --raw .brown-contact-input/reassemble
python product_v05/cli.py --store .brown-actual ingest .brown-contact-output/piper --raw .brown-contact-input/piper
python product_v05/cli.py --store .brown-actual native .brown-observability-input/native/member_manifest.json
python product_v05/cli.py --store .brown-actual audit observability_v04/results.json
python product_v05/cli.py --store .brown-actual stats
python product_v05/cli.py --store .brown-actual serve
```

v0.4는 독립된 native 스트림의 시간을 별도로 보존한다. v0.3 30 Hz 파생본과 중복되는 기록이며 원본 시간을 임의로 맞추거나 샘플 수를 독립적인 시연 횟수로 세지 않는다.

CLI export 예시 (실제 원본 수집 후):

```sh
python product_v05/cli.py --store .brown-actual list --robot omx
python product_v05/cli.py --store .brown-actual export command_data.zip --signature d28794adb021b5f10f00 --mode command_supervision --feature arm_joint_position --target command_joint_position
```

정확한 재현은 기존 manifests와 같은 원본 취득 집합이 필요하다. 해시 일치는 바이트 동일성, 재변환 검증은 승인된 데이터 사전과 수치 대응을 확인하는 것이다. 센서 교정, 안전성과 실제 제어 능력은 인증하지 않는다.

**기존 v0.5 스토어 전환:** 자동 이전은 승인되지 않는다. 기존 자료 열람은 가능하지만 지도학습은 차단된다. 동일한 원본과 JSON/NPZ 쌍을 다시 `ingest ... --raw ...`하면 수치가 일치하는 NAD 기록에만 별도 replay evidence가 등록된다. 동일 ID와 다른 artifact가 충돌하면 기존 기록을 덮어쓰지 않고 오류를 반환한다. 필요하면 새로운 작업 스토어에서 정규화부터 다시 수행한다. 이전에 내보낸 v0.5 지도학습 ZIP은 검증 증거가 없으므로 폐기 또는 재검증한다. V0.5.1 Parquet는 새 role_status/declared_role 스키마를 사용한다.

## 4. 검증

```sh
python -m unittest discover -s product_v05 -p "test_product.py" -v
python -m unittest discover -s product_v05 -p "test_http.py" -v
python -m unittest discover -s product_v05 -p "test_integrity.py" -v
node --check product_v05/static/app.js
```

실제 수집 데이터를 포함한 검사: 환경변수 `BROWN_ACTUAL=.brown-actual`, `BROWN_RAW=.brown-input`을 지정 후 위 세 명령을 실행한다. 미설정 시 전체 데이터 의존 검사는 skip된다. Playwright가 설치된 환경에서는 다음을 실행해 브라우저 E2E 및 스크린샷을 검증한다.

```sh
python -m pip install playwright
python -m playwright install chromium
python product_v05/test_ui.py --actual .brown-actual --raw .brown-input
python product_v05/benchmark.py .brown-actual .brown-input benchmark_local.json
python product_v05/benchmark.py .brown-actual .brown-input benchmark_legacy.json --legacy
```

기본 평가는 원본 학습 분할에서 보류 질량을 제외하고 해당 질량의 원본 시험 분할만 평가한다. 검증 분할은 사용하지 않는다. 개발에 사용한 자료이며 시드 5개가 같은 시험 에피소드 12건을 반복 사용하므로 `DESCRIPTIVE_ONLY`로 기록한다. `--legacy`는 이전 질량 분할과 +5%p 기준을 재현한다. `maximum_improvement`는 두 비교군 중 높은 점수에서 100%까지 남은 폭이다. 두 평가 모두 오프라인 작업 분류에 한정된다.

[v0.5.1 수정 결과](INTEGRITY_RESULTS.md) · [v0.5 역사적 실험 보고서](RESULTS.md) · [수치 근거 및 다운로드 검증](acceptance_results.json) · [벤치마크 원시 결과](benchmark_results.json) · [검증 계약](CONTRACT.md).

## 5. 제품 정책

- 원본 데이터의 확인되지 않은 물리적 값을 합성하거나 보간하지 않는다. 잘못된 시간/스키마/마스크는 거부한다. 사용자 선언, 해시 주장, 실제 바이트 확인을 구분한다.
- 원본 없이 업로드한 정규화 파일은 출처 주장일 뿐이다. 사용자 선언 역할은 열람 전용으로 표시된다. `--raw` 해시 매칭만으로 학습 승인을 받지 않는다. 신규 제조사 데이터 역시 검증 어댑터가 마련될 때까지 열람 전용이다.
- 물리적 기술 재사용은 **BLOCKED**. 실제 물체의 변위, 구속, 접촉, 좌표 계측, 시간 정합, 역학 및 독립 성공의 측정값이 없는 환경에서 실행을 허용하지 않는다.
- v0.1~0.4 기존 연구는 그대로 유지한다. Brown Workbench는 공장 PLC 전부를 지원하는 범용 어댑터가 아니며, 산업 데이터 파일럿 1곳과 신규 규격 1개로 온보딩 시간·QC 오류·같은 성공률의 실제 새 시연 시간 절감을 실측하는 것이 다음 단계다.

데모 발췌의 출처와 라이선스: [demo/ATTRIBUTION.md](demo/ATTRIBUTION.md).
