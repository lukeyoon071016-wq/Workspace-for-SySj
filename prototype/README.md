# Brown Project v0.1 — Experience Translator

목적: 제조사별 로그를 공통 물리 경험 형식으로 변환하고, 관측된 상태 변화에서 재사용 가능한 행동 단위 후보를 찾을 수 있다는 기술 가설의 최소 구현. 기존 `../BROWN_PROJECT_CORE.txt`의 Translator + 제한된 Abstraction에 집중한다.

## 실행

- 이 디렉터리의 파일을 같은 폴더에 다운로드한 뒤 `index.html`을 브라우저로 연다. 설치·서버·API 키가 필요 없다. 인터넷 요청이 없는 로컬 처리.
- 예시 A/B 어댑터와 합성 로그 탑재. 자신의 동일 규격 파일을 올리거나 입력창에 붙여넣을 수 있다.
- 변환 결과, 품질, 원본 위치, 상태 변화 후보를 확인한 뒤 JSON으로 내보낸다.
- Node.js 18 이상: `node --test prototype/test.js` (저장소 루트에서 실행).
- Node 활용: `const b = require('./prototype/bridge.js'); const data=b.convert(b.example('csv'),'csv',{synthetic:true});`

## 데이터 계약

공개 프로젝트명은 Brown Project. 기존 v0.1 데이터의 호환성을 위해 JSON 스키마 ID `physical-bridge.experience.v0.1`, `physical-bridge.candidates.v0.1`는 변경하지 않는다.

한 파일 = 같은 객체·같은 작업 세션·같은 기준 좌표계의 엄격히 증가하는 시계열. 두 어댑터는 가상 규격이지 ABB/KUKA/FANUC/UR 등 실제 제조사 어댑터가 아니다. 단위·축·offset은 예제의 명시적 규약이며 실제 센서의 물리적 의미와 보정은 별도 검증 필요.

| 필드 | A: CSV | B: JSONL | 공통 |
|---|---|---|---|
| 시간 | `time_ms` | `ts_s` | 첫 시점 기준 초 |
| 도구 위치 | `tool_x_mm,tool_y_mm,tool_z_mm` | `tcp_cm:[x,y,z]` | m, fixture-cell |
| 물체 위치 | `object_x_mm,object_y_mm,object_z_mm` | `object_cm:[x,y,z]` | m, fixture-cell |
| 물체 구속 관측 | `held`: 0/1 | `held`: boolean | boolean/null |
| 힘의 크기 | `force_N` | `force_mN` | N/null |
| 보고된 결과 | `outcome` | `result` | success/failure/intervention/null |

B의 변환: `p_common = 0.01 * [-y, x, z] + [0.5, 0, 0]` m. A는 mm → m. 시간·힘도 동일 SI 단위로 변환. held는 물체 구속 여부에 대한 **입력 제공자의 직접 관측**이어야 하며 그리퍼 닫힘 명령과 동일시하지 않는다. CSV의 timestamp 이외 헤더는 생략 가능. 표준 규격에서 미관측은 null. 부분 위치 벡터는 전체 null로 보존하고 원본 줄을 추적한다. 파일 해시는 브라우저가 읽거나 편집한 UTF-8 텍스트의 SHA-256이며 원본 디스크 바이트의 해시를 보장하지 않는다. CSV 여러 줄 인용 필드는 지원하지 않는다. 누락 자체는 중단 사유가 아니지만 잘못된 타입·역행/중복 시간은 중단한다.

출력: `experience.samples[].observed`의 관측 마스크, 원본 행, 입력 해시, 시간 원점, 변환 규칙, 단위, 샘플 품질 및 `abstraction.candidates`. 데이터셋은 자체 JSON 스키마이며 LeRobot/RLDS 호환을 주장하지 않는다. 명령·관절·영상 데이터나 방향 회전·접촉 법선·물체 재질·정밀도 정보는 아직 없음.

## 상태 변화 추출

- acquire: held false → true.
- carry: 구속과 위치가 계속 관측된 이동 구간에서 최대 0.5초 동안 순변위가 1 mm에 도달하면 해당 구간을 표시하고 연속 후보를 합친다. 정지·결손·해제·긴 간격에서 누적을 초기화한다. 합성 예제용 규칙이다.
- release: held true → false.
- held가 없거나 0.5 s 초과 샘플 간격은 분류하지 않는다. carry는 물체 위치 없으면 분류하지 않는다.
- 이 결정론적 규칙은 병목 검증용 출발점이다. 행동 자동 발견, 접촉·인과 추론, 목표 달성 판정, 일반화, 로봇 제어는 아님. 원본 success/failure/intervention은 별도 관측 필드로 남기며 후보의 성공으로 승격하지 않는다.
- 모든 후보의 전이 상태는 미검증. 힘 누락을 0으로 대체하지 않고 후보의 힘 관측 상태를 표시한다. 실제 환경에서 힘/토크·속도·가동 범위 등 추가 요구조건과 안전 검증 없이 실행할 수 없다.

## 검증 및 다음 단계

가설 H0: 같은 물리 경험을 다른 예시 로그 규격으로 기록해도 공통 표현이 일치하고 관측하지 않은 값을 만들지 않는다.
통과 기준: 두 합성 입력의 8개 공통 샘플 및 3개 행동 후보 일치, 필수 불변 조건에 대한 회귀 시험 100% 통과. 실제 결과: 12/12 테스트 통과 (100개 좌표 변환 사례 포함). `node --test prototype/test.js`로 재현. UI 재현용 `node prototype/test-ui.js`도 제공한다(Playwright 및 실행 가능한 Chromium 필요). 현재 개발 환경에서 Chromium 실행 파일이 없어 실제 브라우저 스모크 테스트는 미완료.

H1 (다음): 권한 있는 실제 장비 로그 2종(작업 하나, 예: 픽앤플레이스) + 데이터 사전/좌표 보정/센서 의미를 확보. 수동 정답과 비교하여 시간·단위·누락 필드 보존 및 후보 구간의 precision/recall 검증.
H2 (그 다음): 동일한 대상 작업·데이터 품질·성공률에서 수동 연동과 변환기 사용의 엔지니어 시간, 추가 시연 시간 및 총 비용 비교. 실제 로봇 학습 전이 검증은 별도. 목표나 경제적 절감률은 아직 측정되지 않음.

지금은 사용자나 파트너가 실제 로봇 로그를 제공해야 한다. 최소 준비물: CSV/JSON 로그와 각 필드 의미, 단위, 시계 정의, 좌표 변환, held 센서 정의, 작업/객체 구분, 사용 권한. 비공개 실데이터는 공개 GitHub에 올리지 않는다.
