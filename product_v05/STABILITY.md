# Brown Workbench v0.5.2

기존 카탈로그 원본을 복사해 보관한 뒤 새 저장소에서 가져오기를 권장한다. 재변환기, 고정 목록 및 NPZ 파일 상태에 묶인 증거는 변경 시 다시 발급해야 한다. 같은 원본과 배열이면 기존 저장소에도 `ingest --raw`로 재등록할 수 있다. 파일이 없거나 손상된 경우에는 새 저장소에서 복구한다.

```sh
python -m pip install -r product_v05/requirements.txt
python product_v05/cli.py --store .brown-actual ingest .brown-output --raw .brown-input
python product_v05/cli.py --store .brown-actual ingest .brown-contact-output/segments --raw .brown-contact-input/reassemble
python product_v05/cli.py --store .brown-actual ingest .brown-contact-output/piper --raw .brown-contact-input/piper
python product_v05/cli.py --store .brown-actual native .brown-observability-input/native/member_manifest.json
python product_v05/cli.py --store .brown-actual serve
```

## 증거 수준

- `CLAIMED`: 예시·업로드·검증되지 않은 선언. 원본 없는 접촉 자료는 격리하고 내보내지 않는다.
- `BYTES_CHECKED`: 원본 바이트 대조. 변환 결과나 현장 효과를 증명하지 않는다.
- `NORMALIZED_REPLAY_VERIFIED`: 원본으로부터 매핑·배열·마스크·후보를 재현했다. 접촉 기록은 열람과 경험 내보내기만 가능하다. 지도학습은 고정 NAD와 등록된 분할·채널만 허용한다. `replay_verified`는 이전과 같이 지도학습용 NAD 카운트다.
- `PHYSICAL_VALIDATED`: 독립 실물 시험 증거가 필요한 예약 단계. 자동 발급 경로가 없다.

## 수정 전후

`f0bd831`의 [감사 도구](audit/run_invariants.py)를 해당 커밋에서 `--evaluate-permutation`과 함께 실행해 19개 사례를 재현했다. 기존 감사 도구는 결함의 존재를 단언하는 역사적 도구이며, 현재 빌드의 통과 조건에는 아래 회귀 시험을 사용한다.

| 항목 | 수정 전 | 수정 후 검증 |
|---|---|---|
| C03 | ZIP으로 기록 덮어쓰기 | 기존 경로는 원본·사용자 파일 모두 거절. 게시 경쟁도 배타적 생성으로 차단 |
| C06 | 소수 경계와 정수 실행 플래그 통과 | 정수 경계, 원본 행·시각 및 명시된 실행 플래그의 정확한 타입 확인 |
| C10 | 101:11의 힘 0.08921을 1.08921로 변경하고 거짓 접촉 및 행을 내보냄 | REASSEMBLE/Piper 원본 재변환과 값·의미 대조. 불일치 거절. 무증거 격리 |
| C18 | SQLite INSERT 실패 후 NPZ 1개 잔류 | INSERT, 쓰기, 지연 제약 COMMIT 실패 주입. 재시작 시 미등록 NPZ와 전용 임시 파일을 `recovery/`에 격리하고 등록된 파일은 유지 |
| C19 | 특징 1,139행을 회전해도 평가 실행 | 레코드별 ID·라벨·변환기와 두 특징 행 결합 및 고정 원본 전체 재생. 재결합한 변조도 학습 전 거절 |
| C01·02·07 | 추가 주장·미존재 파일·호출자 확인 문자열 신뢰 | NAD 원본 명세 대조, 표시 시 저장 파일 해시 확인, 직접 승인 거절 |
| C04·05·08·09 | 손실 변환, 시간 중복, 형식 불일치 허용 | float64 왕복, int64 범위, 원점 이동 후 순서, 좌표계·필드 타입 검사 |
| C11·12 | 동치 자세의 부호 및 긴 공백에 취약 | 부호 불변, 30 Hz 파생 표본의 최대 간격 50 ms. 원시 센서 정밀도 보증 아님 |
| C13·14·15 | 상대 허용오차, 넘침, 누적 오차 누락 | 회전 절대 오차 1e-8, 유한성 및 경로별 오차 상한. 작업에서 요구한 공차가 없으면 UNKNOWN |
| C16·17 | 실패 응답 본문 미계상, 중복 키 최종값 채택 | 읽은 본문 예산과 실패 중지, 이스케이프된 중복 JSON 키 거절 |

`test_stability.py`, `test_properties.py`, `../contact_v03/test_contact_replay.py`, `../observability_v04/test_invariants.py`, `../real_data/test_real_data.py`, `../prototype/test.js`에 회귀 사례가 있다. 로컬에서 신뢰하는 프로그램과 저장소, 같은 파일시스템의 원자적 이름 생성이 전제다. 프로세스 중단 시 복구와 전원 차단 시의 파일시스템 내구성은 다르다.

## 시험

Python 3.12, Node 22 이상, `python -m pip install playwright` 후 루트에서 `python tests/regression.py`. 실자료를 별도로 내려받지 않는 기본 시험이다. 실제 자료는 `BROWN_RAW`, `BROWN_NORMALIZED`, `BROWN_CONTACT_RAW`, `BROWN_CONTACT_NORMALIZED`, `BROWN_V04_RAW`, `BROWN_V04_OUT`, `BROWN_ACTUAL`을 지정하고 `--full`을 붙인다. v0.3 정규화 결과는 [재생 절차](../contact_v03/README.md)에 따라 갱신한다. 별도 Chrome 시험은 `python product_v05/test_ui.py --actual .brown-actual --raw .brown-input --out .brown-ui --chromium "C:/Program Files/Google/Chrome/Application/chrome.exe"`로 실행한다.
