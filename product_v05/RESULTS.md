# v0.5 실증 결과 — 2026-12-26

> **역사적 v0.5 결과.** 기존 승인 경로에 결함이 발견되었다. 2026-12-27의 [v0.5.1 수정 결과](INTEGRITY_RESULTS.md)를 참조하고, v0.5에서 생성한 지도학습 ZIP은 재검증 없이 사용하지 않는다.

## 판정

**로컬 데이터 번역·QC·내보내기 프로토타입: 구현 완료, 핵심/HTTP 검증 통과. 실제 브라우저 E2E: 환경 제약으로 미실행. 물리적 기술 전이·시연 시간 절약·상업적 ROI: 입증되지 않음.**

별도 구매/판매, 로봇을 직접 제어하는 실험이나 추가 훈련은 수행하지 않았다. 이전 단계에서 수집한 실제 공개 원본을 활용했다. 원본 데이터의 실제 공장 배치 또는 제조사 전체 포맷을 대표한다고 주장하지 않는다.

## H1 — 실제 자료 통합

| 기종 | 원본 종류 | 등록 기록 |
|---|---|---:|
| OpenManipulator-X | NAD CSV | 63 |
| SO-101 | NAD CSV | 60 |
| Franka Panda | NAD CSV 5 + REASSEMBLE 1,139 삽입 prefix + 원본 HDF5 24 native 스트림 | 1,168 |
| ALOHA | 공개 static tape 수치 trajectory | 50 |
| AgileX Piper | 공개 수치 insertion 자료 | 100 |
| 합계 | | 1,441 |

- 278 전체 기록 + 1,139 first-30-row prefix = 1,417개, 215,009 동기/파생 시계열 행.
- 2개 원본 HDF5의 24개 별도 clock native 스트림 = 1,072,686 스트림별 샘플 행. 독립 시연 수 또는 동기된 로봇 셀 데이터 수가 아님.
- 1,441개 모두 원본 파일 SHA-256 일치. 원본 수와 등록 레코드 수는 같지 않다.
- 14,303,348 유효 scalar cells, 371,839 마스킹 scalar cells. 20,917 센서/운동 후보 구간. 후보 실행 가능성은 미인증.
- 전체 다시 등록: 기존 1,441개, 신규 0, 오류 0. 각 저장 artifact digest와 모든 그룹 분할을 다시 검사했다.

## H2 — 실제 학습자료 내보내기

| 검증 | 결과 |
|---|---|
| 다중 하드웨어 경험 번들 (5기종 + native, 6기록) | 61,259 long-format channel rows, 181,660 scalar cells, 5,468 masked |
| 동종 OMX 전체 60기록 관측 arm_joint_position → 기록된 command_joint_position | 49,725 유효 행, 제외 0; train 41,445 / validation 2,599 / test 5,681 |
| HTTP 단일 실제 OMX 기록 export | 751 valid rows |
| 원본 미확인 source claim, preview, 혼합 규격, 잘못된 mask/time, 변경된 기록 | 차단 |

Parquet를 다시 읽어 row count, ZIP manifest의 SHA-256, null/valid 부합, 원본行의 실제 관측/명령 벡터 값과 export 값 일치를 검사했다. 학습된 모델의 제어 능력 혹은 관측→명령 인과관계는 확인하지 않았다.

## 단순한 숫자 읽기 대비 의미 검증

NAD 실제 원본 CSV 128개를 원본 SHA와 대조하여 분석했다. 일반적인 finite 여부만 살피는 숫자 파서와 다음 차이가 있다.

- 숫자로 잘못 읽힐 수 있는 force 결손 sentinel (-999): 214,648 scalar cells.
- 예약 gripper-force의 0: 157,191 cells. Brown은 이 값을 관측값으로 해석하지 않고 **유효 0 / 마스크 157,191**로 기록한다.
- Brown: payload weight annotation 71,243 유효 / 208,258 마스크; 실제 외력 channel 1,626 유효; 측정 없음 channel 6,390 마스크. 각각 측정과 주석을 구분한다.
- 위 sentinel/예약계수와 전체 데이터 마스크는 정의 및 대상이 다르므로 합산하여 독립 오류 건수나 절감 비용으로 해석하지 않는다.

## 오프라인 분류 성능 반례: 단순 정규화가 경쟁력 있음

120 실제 NAD 기록, OMX/SO-101 2대상 방향, 3 held mass, k=1/2/4/8 target labeled data per task, 5 seeds; 360 모델 학습, 동일 feature 요약/분류기. A raw velocity 숫자, B episode p90 scale, C Brown SI velocity. Balanced accuracy 평균:

| k | A | B | C |
|---:|---:|---:|---:|
| 1 | 90.50% | 96.33% | 96.50% |
| 2 | 95.00% | 97.50% | 97.50% |
| 4 | 97.33% | 97.50% | 97.67% |
| 8 | 98.33% | 98.17% | 97.83% |

사전 기준: k=1에서 C가 A와 B 각각을 ≥5%p 앞서야 함. **NOT_SUPPORTED**: C는 B 대비 +0.17%p, 기준 미달. 이것은 개발에 이미 사용한 자료와 2개 작업의 제한된 오프라인 분류 실험이지 실제 제어/시연 절감 확인이 아니다. 통계적 독립 표본으로 360 fits를 해석하지 않는다. 흔히 쓰는 단순한 scale normalization으로 거의 같은 결과를 얻을 수 있으므로 Brown 사업가치는 먼저 오류 방지·출처 추적·정규화 비용의 감소를 입증해야 한다.

## H3 — 로컬 사용성 및 회귀

- 제품 unittest 20/20, HTTP 통합 7/7.
- 원본 v0.2 17/17, v0.3 15/15, v0.4 18/18 및 기존 JS 단위 테스트 12/12 통과 (총 62/62 회귀). 상세 수치 acceptance_results.json.
- JavaScript syntax 검사 통과. HTTP 실제 데이터 업로드·공개 발췌·검색·차트 JSON·학습 파일 다운로드·cross-origin/임의 접근 차단을 검증했다.
- 실제 Chromium 실행 파일 부재로 Playwright UI 테스트/렌더링/모바일 검증은 **미실행**. test_ui.py는 재현 가능하도록 제공한다.
- 검증 장비: Python 3.12.16, numpy 2.3.5, pandas 2.2.3, pyarrow 25.0.1, h5py 3.16.0, sklearn 1.8.0. 이 작업의 테스트 시간은 특정 개발 환경의 벤치마크이며 제조 현장 시간 절감으로 환산하지 않는다.

## 다음 게이트

1. 실제 제조 현장 한 곳의 지원을 받아 하나의 신규 어댑터 온보딩 시간, 교정 데이터의 유효율, 결손/주석 오인 오류, baseline 변환 작업을 비교.
2. 공통 행동 재사용 연구는 관측 가능한 단일 물리 작업으로 축소: 동일 접촉/객체 효과, 동기·좌표계·힘 기준, held geometry와 hardware, 독립 outcome. 같은 성공률에서의 새 시연 시간 측정(목표 10배 절감은 가설).
3. Brown 단독/일반 정규화/현장 수작업 baseline을 동일 조건에서 비교; 독립 증거를 얻기 전에는 제품 범위 확대나 로봇 자율 실행을 하지 않는다.
