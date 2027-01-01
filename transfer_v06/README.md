# Brown v0.6 — 두 장치의 픽앤플레이스 실험

[설계와 판정 기준](DESIGN.md) · [실측 결과](RESULTS.md) · [기술 수정안 §6](../BROWN_PROJECT_TECHNICAL_REVISION.txt)

목표는 같은 성공률과 안전 조건에 도달하기까지 **대상 로봇에서 새로 기록해야 할 시연 분**을 비교하는 것이다. 실제 로그는 [v0.5.2](../product_v05/README.md)의 변환 검증으로 관측 근거를 점검한다. 물체 움직임과 독립 결과를 확인할 수 있는 실행 비교는 별도 MuJoCo 실험에서 한다. Workbench의 전이 실험 화면으로 연결되지만 로봇 제어나 학습 승인은 제공하지 않는다.

## 확장 실험

`python -m transfer_v06 run .brown-v06-expanded --profile expanded`로 A–E를 실행한다. [확장 기준 결과](reference/expanded/summary.json)는 시드 601–605, 조건별 검증 100장면과 시험 100장면으로 구성된다. `BROWN_EXPANDED_RUN`에 출력 폴더를 지정하면 전체 시험에서 이 결과의 재현 여부도 검사한다. 아래의 기본 CLI 설정과 수치는 종전 A/B/E 실험을 재현하기 위한 것이다.

## 1. 한 번 실행하기

저장소 루트, Python 3.12 권장. CPU만 사용한다. 시뮬레이션에는 원본 다운로드, 외부 로봇 모델, 서버, 화면이 필요 없다.

```sh
python -m pip install -r transfer_v06/requirements.txt
python -m transfer_v06 run .brown-v06
```

Windows에서는 가상환경의 `python.exe`로 같은 명령을 실행할 수 있다. MuJoCo를 불러올 때 DLL 초기화 오류가 나면 Microsoft Visual C++ 2015–2022 x64 런타임과 Python 아키텍처를 확인한다. 검증 환경과 실제 소요 시간은 [runtime.json](reference/runtime.json)에 있다.

출력 경로는 매번 **새 폴더**로 지정한다. 기존 경로라면 종료 코드 2로 중단한다. 기본 장면을 두 장치가 모두 통과해야 실험을 진행한다. 실패하면 `summary.json`에 `STOPPED_PREFLIGHT`와 실패를 남기고 2로 종료한다. 정상 완료 시 콘솔에 시드별 A/B/E 시연 분과 비교 결과가 나온다. `INCONCLUSIVE`도 실험이 정상 종료된 경우다.

| 파일 | 확인할 내용 |
|---|---|
| `summary.json`, `runtime.json` | 장치 사양, 기본 장면, 시드, 예산, 원천 선별, 검증에서 고른 예산과 시험 확인, 절감률·미확정 사유, 실행 환경과 단계별 경과 초 |
| `curves.csv` | 시드·조건·예산별 평가 수, 실제로 실행한 수, 성공 수·비율과 95% 구간, 최악 조건, 실패 사유, 위반, 평균 실행 시간과 권장 시간 미달 수 |
| `demonstrations.jsonl` | 생성 시연별 원래 규격의 관측·명령·표본, 시계, 분할, 독립 판정, 원천 운반 후보와 대상 적용 판단 |
| `selection.json` | 시험 장면을 만들기 전에 동결한 검증 선택 9개 |
| `{validation,test}_scenes.jsonl` | 새 장면 ID, 정책 입력, 별도 모의 환경 설정과 실제 초기 위치 |
| `{validation,test}_trials.jsonl` | 장면별 예측, 모의 실행 시간, 리프트·낙하·충돌, 마지막 위치 오차와 실패 사유 |
| `{validation,test}_curves.jsonl` | 예산별 원천·대상 학습 ID 목록과 질량·마찰 조합별 결과 |

실행 예산 `budget`은 **대상 시연 횟수**다. `target_minutes`는 같은 대상 시연 목록의 앞부분을 실제로 실행한 모의 시간 합계/60이다. `mean_execution_s`는 해당 평가에서 실행된 작업 한 건의 평균 모의 시간이다. `runtime.json`은 PC에서 지난 초다. 이 세 값을 구분한다. 기록된 파일의 `scene`·`outcome`은 결과 확인용이며 학습 모델에는 `Observation`과 명령만 전달한다.

## 2. 구현과 비교군

1. [simulator.py](simulator.py): 직접 작성한 PPP(직교 3축)와 RPP(회전·반경·높이)의 위치 서보, 평행 그리퍼 두 손가락, 지름 36 mm·높이 50 mm인 원통과 윗면이 평평한 상자 테이블. 물체에는 자유 관절을 두고 2 ms마다 접촉·마찰·중력을 적분한다. 제약으로 붙이거나 경로를 따라 물체 좌표를 재설정하지 않는다.
2. [evidence.py](evidence.py): PPP의 mm·ms·XYZ, RPP의 cm·s·(Y,−X,Z)를 작업대 m·s·XYZ로 바꾼다. 시연은 50 Hz, 위치 해상도 0.5 mm, 양쪽 모의 접촉 스위치 각각 0.1 N 초과로 기록한다. 운반 후보는 양쪽 접촉, 도구-물체 중심 거리 ≤12 mm, 0.25초 이상, 수평 순변위 ≥40 mm, 상승 ≥25 mm를 요구한다. 미관측값과 60 ms 초과 공백에서 구간을 끊는다. 원천 ID 및 시작·끝 표본(0부터, 양 끝 포함)과 시각을 보존한다.
3. [policy.py](policy.py): A는 대상 명령, B는 같은 대상 명령과 원천의 정규화 명령, E는 같은 대상 명령과 재구성한 원천 예를 쓴다. E는 물체 사양 상한 120 g, 그리퍼 폭, 도달 범위와 높이를 확인한다. 원천의 집기 명령에 관측한 물체 순변위를 더해 놓기 위치를 구하고 관측한 상승량으로 높이를 정한다. 3차 보간의 최대 기울기와 RPP 회전 반경으로 권장 이동 시간을 계산한다. 부적합은 `INCOMPATIBLE`, 근거 부족은 `NEEDS_EVIDENCE`, 통과는 `SIMULATION_ONLY`다.
4. [experiment.py](experiment.py): 시드마다 서로 다른 난수 스트림으로 훈련·검증·시험 장면을 만든다. 물체 시작점과 목표는 X 0.20–0.43 m, Y ±0.155 m, 이동 거리 ≥100 mm다. 시작점 관측에 축별 표준편차 1.2 mm의 정규 잡음을 더하고 XY 입력은 1 mm 단위로 표시한다. 질량과 마찰 조합은 [summary.json](reference/summary.json)의 `splits`에 `[스트림, 장면 수, [[kg, 마찰계수], …]]`로 기록한다. 각 조합을 순환 배정한다.
5. 모든 조건이 동일하게 정규화한 위치·거리와 동일한 ridge 회귀를 사용한다. 집기·놓기 XY, 들어 올릴 높이, 이동 시간을 예측한다. 공통 순서와 역기구학은 제공하고, 그리퍼를 예측한 집기 지점 상공에서 시작한다. 작업 범위를 벗어나거나 예측한 이동 시간이 0.1–5초를 벗어나면 실행 전 거부하고 실패로 센다. E 학습 예에 적용한 **권장** 시간은 회귀 출력의 강제 제한이 아니다.
6. 독립 채점기는 500 Hz에서 양쪽 물체 접촉 중 30 mm 이상 상승과 해제 후 마지막 0.25초 안정성을 확인한다. 허용 오차는 [설계서](DESIGN.md) 참고. 리프트 후 테이블 위 8 mm를 초과한 높이에서 양쪽 접촉과 테이블 지지를 모두 잃으면 낙하, 손가락이 테이블에 닿으면 충돌이다. 위치 추적·촉각 기록과 분리한 접촉 쌍, 자세, 속도로 판정한다.

## 3. 실제 NAD 60건 재검증 (선택)

[v0.2 원본 취득과 변환](../real_data/README.md)으로 `.brown-input`과 `.brown-output`을 준비한다. 이미 있다면 내려받기를 반복하지 않는다.

```sh
python -m pip install -r product_v05/requirements.txt
python -m transfer_v06 audit .brown-output --raw .brown-input --out .brown-v06-nad.json
```

[nad.py](nad.py)는 [고정 목록](../real_data/source_manifest.json)의 OMX·SO-101 `pick_place` payload 60건만 읽는다. 각 CSV와 JSON/NPZ 쌍을 v0.5.2 `normalize_pair`, `validate`, `verify_nad`로 재대조한다. 일부만 있거나 값·원본·분할·단위가 다르면 정상 보고서를 쓰지 않는다. 원본 메타데이터도 고정 목록과 일치해야 하므로 재취득 경로가 달라진 경우 `retrieval_url` 등도 확인한다. 출력 파일도 새 이름이어야 한다. 현재 승인 매핑에 물체 궤적, 양쪽 접촉, 공통 작업대 좌표, 독립 결과가 없어 `NEEDS_EVIDENCE`로 남는다. 이 경로는 카탈로그와 시뮬레이션을 변경하지 않는다.

## 4. 검증

```sh
# 짧은 단위·물리 실행 시험
python -m unittest transfer_v06.test_transfer transfer_v06.test_experiment -v
# 전체 모의실험 재실행과 저장소 기준 곡선 대조 포함
python -m unittest discover -s transfer_v06 -t . -v
```

실제 파일까지 검사하려면 두 번째 명령 전에 PowerShell에서 `$env:BROWN_RAW=".brown-input"`과 `$env:BROWN_NORMALIZED=".brown-output"`을 설정한다. 다른 셸에서는 같은 이름의 환경 변수를 지정한다. 둘 중 하나라도 없으면 NAD 의존 시험 2건만 건너뛴다. `test_reproduction.py`는 시드별 판정·곡선, 검증 선택 시점, 평가 장면 수와 짝, NAD 근거, 손상한 사본의 거절을 확인한다. 장면별 성공 여부, 선택과 판정은 [기준](reference/outcomes.json)과 정확히 같아야 한다. 실패한 시행의 세부 유형만 연산 환경에 따라 달라질 수 있으며, 다르면 시험 출력에 표시한다([설계](DESIGN.md#기준-결과-이후의-변경--탁자-형상)).
