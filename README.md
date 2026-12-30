good
# Workspace-for-SySj

## 브라운 프로젝트 (Brown Project)

기존 산업 현장의 물리적 경험을 AI 학습용 데이터로 변환하는 프로젝트.

### v0.6 연구판 — 새 로봇에 시연이 얼마나 필요한가?

MuJoCo에서 직교형 로봇과 회전·반경·높이형 로봇이 원통 하나를 집어 옮긴다. 세 시드 모두 대상 시연만 쓴 A는 10회, 일반 정규화 B와 Brown E는 각각 0회에서 기준을 통과했다. **B도 0분이므로 Brown 고유의 추가 절감률은 미확정**이다. 실제 NAD 픽앤플레이스 60건은 관측 근거가 부족해 물리적 전이를 계속 차단한다.

```sh
python -m pip install -r transfer_v06/requirements.txt
python -m transfer_v06 run .brown-v06
```

[실행·산출물](transfer_v06/README.md) · [사전 설계](transfer_v06/DESIGN.md) · [결과와 한계](transfer_v06/RESULTS.md) · [시드별 곡선 CSV](transfer_v06/reference/curves.csv)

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

- **[v0.5.1 Brown Workbench — 로컬 통합 제품 및 실행 방법](product_v05/README.md)**
- [v0.5 실제 데이터 검증·성능 반례·제품 한계](product_v05/RESULTS.md)

- [공동 기술 검토 및 v0.6 이후 연구 계획](BROWN_PROJECT_TECHNICAL_REVISION.txt)
- [v0.5.1 원본 재변환 적격성·분할·운영 결함 수정 및 실증](product_v05/INTEGRITY_RESULTS.md)

- [과거 결함 속성 테스트 및 재현 명령](tests/PROPERTY_REGRESSIONS.md)
- [속성·변이 테스트 실행 결과](tests/property_results.json)
