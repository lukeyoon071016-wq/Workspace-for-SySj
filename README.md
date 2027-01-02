# Workspace-for-SySj

## 브라운 프로젝트 (Brown Project)

기존 산업 현장의 물리적 경험을 AI 학습용 데이터로 변환하는 프로젝트.

### Brown Workbench v0.7

Windows 패키지는 압축을 풀고 `Start-Brown.cmd`를 실행한다. [설치·빌드](BUILD.md) · [v0.5.2 무결성 및 이전 저장소](product_v05/STABILITY.md) · [확장 실험](transfer_v06/RESULTS.md)

기존 작업대의 ‘전이 실험’에서 MuJoCo의 모의시연과 실험 결과를 비교하고 새 실험을 실행한다. 처음 열면 v0.7 본시험이 나온다. **두 가설 모두 지지되지 않은 결과**이며, 실패한 시드와 장면부터 원천 기록까지 [화면에서 추적할 수 있다](docs/v0.7/WORKBENCH.md). v0.6 결과도 같은 화면에서 그대로 열린다. v0.6 확장판의 독립 시드 5개에서 대상 시연만 사용한 A는 각 10회, 일반 정규화 B는 각 0회, Brown E도 각 0회가 필요했다. B가 이미 0초이므로 Brown 고유의 추가 절감률은 정의되지 않는다. 실제 NAD 픽앤플레이스 60건은 물리적 전이 근거가 부족하다.

```sh
python -m pip install -r product_v05/requirements.txt -r transfer_v06/requirements.txt
python launch.py
```

[실행·산출물](transfer_v06/README.md) · [실험 설계](transfer_v06/DESIGN.md) · [결과와 한계](transfer_v06/RESULTS.md) · [시드별 곡선 CSV](transfer_v06/reference/expanded/curves.csv)

### v0.7 · 물리적 제약이 달라질 때의 경험 전이

일반 정규화에 같은 경로 계획기를 붙여도 Brown이 신규 시연 시간을 더 줄일 수 있는지 검증한다. 먼저 두 기록의 단위·시계·좌표·센서 의미를 독립 기준과 대조한 뒤, 6축에서 7축으로 원통 운반 경험을 옮기는 모의실험으로 비교했다. 첫 단계인 합성 자료의 정렬 시험(M1)은 두 번째 본시험에서 통과했다. 6축·7축 로봇의 공통 작업(M2)도 파일럿을 [통과했다](docs/v0.7/WORKCELL.md). 기존 기록을 쓰는 일곱 가지 방법을 비교한 [본시험(M4)](docs/v0.7/TRANSFER.md)에서는 Brown이 10개 시드 중 1개에서 목표 성능을 확인하지 못해 **두 가설 모두 지지되지 않았다.** v0.6 결과(M0)는 Windows·Linux CI 장비 6대에서도 장면별 성공 여부까지 [재현됐다](docs/v0.7/ALIGNMENT.md#m0-재현-상태).

[해결한 것과 남은 것](docs/v0.7/README.md#v07에서-해결한-것과-남은-것) · [본시험 결과와 원인](docs/v0.7/TRANSFER.md) · [화면과 보고서](docs/v0.7/WORKBENCH.md) · [개발 순서와 완료 조건](docs/v0.7/README.md) · [비교 실험과 비용 판정 기준](docs/v0.7/EXPERIMENT.md) · [정렬 시험 결과](docs/v0.7/ALIGNMENT.md)

### v0.8 방향 · 움직임이 아니라 한계를 옮긴다

실패한 기록까지 써서 어디까지 안전한지를 찾아 새 로봇에 옮기는 [방향 제안](docs/v0.8/README.md)이다. 구현과 실험은 시작하지 않았다.

### 프로젝트 문서와 이전 버전

- [핵심 미션](BROWN_PROJECT_CORE.txt)
- [제품 정의 및 실증 명세](BROWN_PROJECT_PRODUCT_SPEC.md)
- [v0.1 프로토타입 및 실행 방법](prototype/README.md)
- [v0.2 실제 로봇 데이터 실험 및 재현 방법](real_data/README.md)
- [v0.2 실험 결과](real_data/RESULTS.md)
- [v0.3 정밀 조립·접촉 상태 전이 실험](contact_v03/README.md)
- [v0.3 실험 결과 및 한계](contact_v03/RESULTS.md)
- [v0.4 관측 가능성·좌표계·원본 센서 검증](observability_v04/README.md)
- [v0.4 실험 결과 및 기술적 한계](observability_v04/RESULTS.md)

- [Brown Workbench — 로컬 통합 제품 및 실행 방법](product_v05/README.md)
- [v0.5 실제 데이터 검증·성능 반례·제품 한계](product_v05/RESULTS.md)

- [공동 기술 검토 및 v0.6 이후 연구 계획](BROWN_PROJECT_TECHNICAL_REVISION.txt)
- [v0.5.1 원본 재변환 적격성·분할·운영 결함 수정 및 실증](product_v05/INTEGRITY_RESULTS.md)

- [과거 결함 속성 테스트 및 재현 명령](tests/PROPERTY_REGRESSIONS.md)
- [속성·변이 테스트 실행 결과](tests/property_results.json)
