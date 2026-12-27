# Brown Project — 불변조건 감사 및 반례 보고서

2026-12-27 · 감사 기준 커밋 `bc66ce2ba2c16132694b28fe09e05e0e4e61705c`  
v0.1–v0.5.1의 실제 변환·원본 증거·학습 승인·수치 계산·저장·실험 평가·운영 경계를 검토했다. 이 커밋은 **감사 코드 및 보고서**이며 제품 수정이나 물리적 전이 성과를 주장하지 않는다.

## 0. 판정 방법 및 신뢰 경계

"모든"은 무한한 입력·운영 환경에 대한 전 프로그램 완전 검증을 뜻할 수 없다. 여기서는 기존 명세 및 실제 코드 인터페이스에서 도출한 50개 계약을 열거하고 각 계약의 지위를 명시한다.

- **P**: 명시한 전제 아래 코드/수학에서 도출되는 일반 증명. 해시 충돌 부재, 로컬 코드/저장소 신뢰, 언어 및 라이브러리 동작 등 전제를 숨기지 않는다.
- **B**: 유한 상태 전수 검사, 실제 코퍼스 또는 회귀 테스트. 범위 밖에 대한 완전 증명은 아니다.
- **C**: 실행 가능한 반례가 있다. 감사 대상 구현의 계약을 강화해야 한다.
- **U**: 필요하지만 현 증거로는 결정할 수 없는 물리·플랫폼·운영 가정. 실패/성공으로 간주하지 않는다.

P와 B는 실제 물리적 행동 성공 및 안전과 동치가 아니다. 원본 SHA-256은 바이트 동일성의 계산적 증거일 뿐이다. 임의 로컬 코드 실행자나 DB/프로그램을 함께 변조하는 공격자에 대한 보안 인증은 범위 밖이다. 실제 Windows, Chromium E2E, 장기적인 실기 배포는 아직 완전 검증되지 않았다.

## 1. 정상 불변조건의 형식적 증명

### T1: NAD 학습 승인 — 조건부 건전성

원본 바이트 (b), 고정 등록부 (R), 검토된 변환기 (F), 정규화 배열 (a), 정규 메타데이터 (m), 아티팩트 다이제스트 (d)를 정의한다. 승인된 기록의 필수조건:

```text
Q(m,a) =
   pinned_source_identity(m,R)
 ∧ SHA256(b) = R[source].sha256
 ∧ a = F(b,R[source]).arrays           # shape, dtype, 값, mask, row, time
 ∧ channels(m) = F(b,R[source]).channels
 ∧ candidates(m) = F(b,R[source]).candidates
 ∧ permitted_truth_and_lineage(m)
 ∧ stored_evidence(d,R,F,source,split,row_count,version)
 ∧ original_split ∈ {train,validation,test}
```

`verify_nad`는 앞의 조건들을 검사하고 그 뒤에만 evidence를 반환한다. `Catalog.register`는 호출자가 넣은 qualification을 제거하고 replay 결과만 별도 테이블에 저장한다. `get(arrays=True)`는 배열 및 메타데이터의 artifact digest를 재계산한다. `export`는 승인된 역할 및 단위와 모든 선택 기록의 signature를 검사하고, 각 기록을 실제로 읽을 때 승인 조건을 다시 검사한다. 따라서 적법한 저장 경로, 충돌 저항성, 동일한 고정 등록부/변환기, 동시 비인가 파일 변조 부재 및 검토된 변환 의미라는 전제에서 **승인된 command_supervision 데이터의 관측/명령 값은 고정 원본에서 재현된다.**

주의: 이 명제의 결론은 모든 추가 메타데이터의 진실, 센서 교정, 명령의 인과 타이밍, 행동 성공 또는 미래 정책의 안전성을 포함하지 않는다. C01과 C02는 그 경계를 실제로 드러낸다. v0.3 및 native에는 이 replay 증거가 없어 같은 정리를 적용할 수 없다.

검증: 실제 pinned NAD 기록에서 14개 논리 조건을 독립적으로 변경하는 유한 모형을 구성했다. 2^14 = **16,384개 조합에서 1개(모든 조건 충족)만 승인**, 나머지 16,383개는 검사 전용으로 판정됐다. 이는 `effective`의 실제 호출로 확인한 것이지 전 소프트웨어에 대한 SMT 증명은 아니다. 추가로 원본 변조 11종 회귀 시험과 원본 CSV 독립 검산을 실행했다.

### T2: 마스크·값 및 행 선택 보존

채널의 원소별 값 (v_{ij}), 유효 bit (M_{ij})에 대해 `validate`는 `isfinite(v)=M` 및 `not isinf(v)`를 요구한다. 실수 float 영역에서 따라서 (M=0)이면 NaN뿐, (M=1)이면 유한값뿐이다. reserved/unavailable은 모든 (M=0).

경험용 Arrow 내보내기는 (M=0)에 null을 대응시키므로 누락을 관측된 0으로 변환하지 않는다. 명령 지도학습은 선택한 feature/target의 모든 축이 유효한 행만 선택:

```text
eligible_row(r) = AND(feature.valid[r,:]) AND AND(target.valid[r,:])
N_export + N_excluded = SUM(N_source)
```

이는 각 행에 Boolean이 하나이고 같은 선택 마스크로 모든 컬럼을 인덱싱하므로 성립한다. 수치값/행 dtype이 Arrow 타입으로 정확히 표현 가능하다는 전제가 필요하다(C04/C05). 동일 shape, 배열 키, source row/time ordering은 검사되며 누락된 모든 원인을 실제로 아는 것은 아니다.

### T3: 출처 분할과 기록 단위 독립성

pinned registry에 동일 SHA가 둘 이상 존재하면 registry가 오류를 낸다. 검증된 source identity의 split은 registry 원본 split에서만 결정되므로, 동일 pinned SHA에 상이한 split을 주는 사상은 존재할 수 없다. 집합 관계로 (H(Train)∩H(Test)=∅)이다. `protocol.fold`는 별도 교집합 검사도 수행한다. v0.3 fold는 **같은 recording ID**를 훈련/평가에 동시에 쓰지 않도록 제한한다.

단, source SHA·recording ID의 분리만으로 물체, 공정 batch, 장비 시리얼, 사람, 환경의 독립성이 증명되지 않는다. 또한 데이터와 label의 결합이 정확하다는 전제는 C19에서 반증된다.

### T4: 시각화의 점값·극값·결측 보존

각 chart bucket (B) 및 보이는 축 (j)의 유효 원소 집합을 (V_{Bj})라 하면 `chart`는 argmin 및 argmax의 source index를 선택한다. 따라서 각 비어 있지 않은 (V_{Bj})의 min/max가 선택점 집합 안에 존재한다. bucket 내 결측이 있으면 첫 결측 역시 선택된다. 연속 표시점 (p,q) 사이 break는 `not all(mask[p:q+1,j])`이므로 source index 구간 안에 결측이 하나라도 있으면 직선 연결이 금지된다. 차트 자료 자체는 분석 데이터의 대체물이 아니다.

64개 mask 패턴(6행 × 1축) 전수 검사 및 751행 숨은 결측/극값 회귀 통과. 실제 browser canvas에서의 그리기/UX는 별도 E2E 계약이다.

### T5: 정확한 SE(3) 및 wrench 변환

정확한 실수 연산에서 (T=(R,p), R^TR=I, det(R)=1)이면 (T^{-1}=(R^T,-R^Tp)). 대입하면 (T^{-1}(Rx+p)=x). wrench의 기준점 이동은 (F'=RF, M'=RM+p×F'). twist를 (ω'=Rω, v'=Rv+p×ω')로 두면 스칼라 삼중곱 반대칭 때문에 (F'·v'+M'·ω'=F·v+M·ω). native peak subset의 max는 원본 finite 집합의 max 이하이다.

이 증명은 실제 float64의 무제한 정확성을 보장하지 않는다. C13/C14는 수치 전제를 위반한 허용 입력, C15는 불확실도 전파가 빠진 경우다. 물리 판정 시 단순 행렬 통과보다 허용 오차와 증거가 중요하다.

### T6: 물리적 실행은 별개의 계약

`capability_report`의 seven-fact Boolean 전수 검사 2^7 = 128개 중 정확히 1개만 READY_FOR_OFFLINE_PHYSICAL_REUSE_TEST, 128개 모두 executable=false. 모든 실제 제품 export도 physical_reuse=BLOCKED. 이 명제는 함수 출력에 대한 것이고 사용자가 임의 장비에서 외부로 실행하는 것을 막는 안전 제어기는 아니다.

## 2. 불변조건 전체 목록 (감사 범위)

| ID | 명시적으로 유지해야 할 계약 | 판정 |
|---|---|---|
| I01 | 원본 파일 바이트와 주장 SHA 일치 | P/B, 해시 전제 |
| I02 | 변환기 버전 및 registry 해시와 evidence 일치 | P/B, 실행 중 고정 전제 |
| I03 | caller qualification으로 승격 금지 | P/B |
| I04 | NAD 채널/shape/dtype/값/mask/time/source row replay 일치 | P/B |
| I05 | NAD label/candidate 및 의미 사전 일치 | P/B |
| I06 | 추가 caller 메타데이터도 검증된 진실과 구분 | C01 |
| I07 | source bytes checked는 검증 수행에서만 발급 | C07, 로컬 API |
| I08 | replay 없는 파생 자료는 supervision 금지 | P/B |
| I09 | metadata-only approval 표시와 실제 artifact availability 구분 | C02 |
| I10 | 모든 등록 가능 time이 Arrow float64로 정확히 표현 | C04 |
| I11 | 모든 등록 가능 source row가 Arrow int64로 표현 | C05 |
| I12 | timestamp strictly increasing after normalization | C08, v0.5 재검사 |
| I13 | source rows 양수/정수/단조 증가 및 원본 인덱스 대응 | P/B for NAD; C10 for unverified candidate lineage |
| I14 | array key/shape/axis width 엄밀 일치 | P/B |
| I15 | mask=False는 NaN/null, mask=True는 유한값 | P/B |
| I16 | reserved/unavailable은 절대 유효 관측값 아님 | P/B |
| I17 | feature/target 역할 및 물리 단위 allowlist | P/B for qualified NAD |
| I18 | 채널 frame/fields 타입 및 의미가 export schema와 호환 | C09 |
| I19 | 물리 측정·파생·추정·명령·annotation 구분 | P/B for replay; U for unsupported mappings |
| I20 | candidate 범위는 정수, executable 엄밀히 false 또는 absent | C06 |
| I21 | candidate source bounds와 실제 sample bounds 일치 | C10 |
| I22 | unknown contact/object/success를 증거 없이 true로 승격 금지 | C10 |
| I23 | 원본 split 보존, 미확인 split unassigned | P/B for replay |
| I24 | 같은 source hash의 train/test 중복 배제 | P/B, registry uniqueness |
| I25 | 같은 recording ID의 독립 fold 보존 | P/B, ID 신뢰 전제 |
| I26 | 장비·사람·작업물·batch 독립성 | U |
| I27 | mixed signature supervision 차단 및 모든 row recheck | P/B, hash collision 전제 |
| I28 | 학습 행 제외 수+출력 수=source 총행 | P/B, 호환 dtype 전제 |
| I29 | 원본 row ID ↔ feature/label 행 결합 | C19 |
| I30 | 동일 자료 동일 identity의 충돌 방지/재등록 | P/B, 동일 canonical 입력 및 명시된 hash 전제 |
| I31 | catalogue 파일은 내보내기로 변경되지 않음 | C03 |
| I32 | DB transaction 실패 후 미등록 물리 파일이 남지 않음 | C18 |
| I33 | crash 후 복구 및 directory fsync 포함 durability | U |
| I34 | export ZIP은 완성 전 공개되지 않고 이전 출력 보존 | P, os.replace 및 파일시스템 전제 |
| I35 | ZIP scalar count 및 null 통계 일치 | B |
| I36 | 차트 bucket 극값과 결측·source lineage 보존 | P/B |
| I37 | 필터/선택/비동기 export preview race에 대한 UI 일관성 | U, browser 미검증 |
| I38 | 고정 시간 prefix가 충분히 촘촘한 실제 관측을 의미 | C12/U, 최대 허용 gap 미정의 |
| I39 | q와 -q의 물리 회전 동치가 feature 동치로 이어짐 | C11 |
| I40 | SE(3) inverse/wrench 수학적 항등식 | P, 정확 SE(3) 전제 |
| I41 | 입력 허용 오차가 회전 roundtrip 정확도를 보장 | C13 |
| I42 | finite input → finite transformed output | C14 |
| I43 | 경로 scope/time/evidence/metric 단위 충족 및 불일치 경로 거부 | P/B, 유한 graph 및 고정 scope |
| I44 | 경로 calibration 오차 전파 및 허용오차 비교 | C15/U, 정밀도 명세 미정의 |
| I45 | downsample된 native peak ≤ source window native peak | P/B, subset/finite 전제 |
| I46 | acquisition hard byte budget에 rejected response도 포함 | C16 |
| I47 | legacy JSON의 중복 키/모순 관측값을 거부 | C17 |
| I48 | HTTP localhost·Host·Origin 경계, 임의 path 제공 금지 | P/B, 로컬 프로세스 신뢰 |
| I49 | 전체 입력 공간의 메모리·시간·동시성 상한, Windows/브라우저 | U |
| I50 | 동일 관찰에서 필요한 물리 상태·기술·실행과 학습 절감량을 식별 | U, T7/T8의 일반 불가능성 및 조건 |

## 3. 19개 반례/가정 검증과 수정 순서

실행형 증거는 `results.json`, 재현기는 `run_invariants.py`. 19개 중 17개는 구체적 데이터/수치/운영 불변조건 반례, C12/C15는 제품이 아직 정의하지 않은 시간 밀도/정밀도 계약의 필요성을 보여주는 2개 반례적 사례다. **정상 원본 replay에 대한 명령 지도학습 승인 우회나 로봇 실행 성공은 발견/주장하지 않는다.**

| ID | 최소 재현 결과 | 수정 우선순위 및 기준 |
|---|---|---|
| C01 | 정상 NAD에 임의 `certified_success=true`를 덧붙여도 verified_replay; truth 자체는 unknown | P1: 고정 source keys만 verified, 나머지 claimed namespace |
| C02 | NPZ 삭제 후 preview eligible 및 stats 1, export는 FileNotFoundError로 차단 | P1: preview를 evidence-only로 명명하거나 실제 artifact 검사 |
| C03 | export 출력 목적지를 store/records/id.npz로 지정하면 파일 교체, 재조회 실패 | **P0:** catalog/원본 입력 경로에 출력 금지, 기존 바이트 불변 시험 |
| C04 | 정수 시각 2^53, 2^53+1 등록 성공; Arrow가 부정확한 float64 변환을 거부 | P1: 등록 시 exact representation/지원 dtype 검사 |
| C05 | uint64 source row 2^63 이상 등록 성공; export OverflowError | P1: signed int64 range 강제 |
| C06 | start_sample=0.5 및 executable=1이 metadata에 남음, manifest BLOCKED | **P0:** 정수/엄격 bool 검사와 candidate schema 적용 |
| C07 | 로컬 register에 source_bytes_checked 문자열 직접 지정하면 승인과 무관하게 checked 통계에 반영 | P1: source byte evidence 발급 경로 분리, 문자열 금지 |
| C08 | [-1e16,0,1] → [0,1e16,1e16] | P1: 변환 직후 strict order/finite 재검사 |
| C09 | frame={"not":"a frame string"} 등록 성공; ArrowTypeError | P1: frame/fields/metadata schema 확인 |
| C10 | 실제 REASSEMBLE 101:11의 원본 SHA 유지, 값 0.08921162784099579→1.0892116278409958, verified_contact 및 [-1,-1] lineage export | **P0:** assertion/checked bytes/verified replay/physical truth 엄밀 분리, 원본 prefix replay adapter 또는 해당 metadata 격리; supervision은 계속 차단 |
| C11 | q/-q에서 feature max absolute difference 0.5413498238117173 | P1: 첫 nonzero component canonical sign 및 연속성 tie rule, 기존 실험 재평가 |
| C12 | 30행·1초 조건 충족하지만 실제 최대 gap 0.9초 | U: 장치별 최대 gap 및 측정 주기 요구 정의 후 확인 |
| C13 | R00=1.000004인 비회전 행렬 허용, roundtrip 오차 8.000015999876098e-6 | P1: rtol=0 명시 및 누적 오차 검사 |
| C14 | 양쪽 x=1e308의 finite 연산이 inf | P1: 결과 finite 보장 또는 오류로 차단 |
| C15 | 두 edge 각각 1m/1rad의 bound에도 OBSERVABLE, 결과에 누적 bound 없음 | U/P1: precision contract, 오차 전파/한계 비교, READY와 구분 |
| C16 | mock 응답에서 cap=4 B, 15 B 읽었으나 received=0 | P1: 요청·실제 수신량을 실패에도 계상, 초과 시 중단 |
| C17 | legacy 중복 held=false/true JSON에서 마지막 true 채택 | P1: 중복 키 거부, ambiguous 입력 처리 |
| C18 | SQLite INSERT 실패 주입 → DB 0건, orphan NPZ 1개 | **P0:** stage/journal/publish/rollback, 재시작 orphan 정리·fault injection |
| C19 | 실제 feature 1,139행을 1행 순환 이동, 원본 ID/label 동일하게 유지 → 정상 평가 처리 | **P0:** feature row마다 ID+source/transform digest binding, 원본 replay, permutation 및 누락 거부 |

C19 실제 결과 (원본과 순환 이동을 동일 최신 evaluator로 별도 실행):

| primary 평가 | A macro balanced accuracy | B macro balanced accuracy | B−A | 상태 |
|---|---:|---:|---:|---|
| 원래 자료 결합 | 0.4993999183 | 0.4677999869 | −0.0315999314 | NOT_SUPPORTED |
| 잘못된 행 결합 | 0.5325062192 | 0.5101326805 | −0.0223735386 | NOT_SUPPORTED |

두 결과 모두 NOT_SUPPORTED다. **실험 판정이 통과했다거나 기존 연구 결론이 뒤집혔다고 주장하지 않는다.** 평가의 참조 무결성이 검사되지 않는다는 증거다.

C10 원본 데이터 파일의 SHA를 별도로 확인하고 Parquet 원본의 index와 scalar를 독립 조회했다. 복사본만 수정하고 실제 데이터나 저장소 기록을 변경하지 않았다. 변경된 결과 역시 일반 경험용 export이며 command_supervision/physical reuse 승인 사례는 아니다.

## 4. T7/T8 — Brown의 핵심 가설에 대한 불가능성 및 충분조건

**T7. 관측 불충분성 정리.** 물리세계 상태 (s), 로그 사상 (O(s)), 필요한 실행 정책 (π(s))를 가정하자. (O(s_1)=O(s_2))이지만 (π(s_1)≠π(s_2))인 상태 쌍이 존재하면 모든 상태에서 올바른 데이터 변환기 (g) (즉 (g(O(s))=π(s)))는 존재하지 않는다. 증명: 같은 입력에 (g)는 동일 출력을 반환해야 하는데 두 정답은 다르므로 모순. 예: 물체가 실제로 고정되었는지 기록되지 않는 경우, 위치/명령 궤적이 같아도 그 다음 이송의 성공 조건은 다를 수 있다. 이는 가상 반례이지 특정 실제 로봇의 성공률 측정이 아니다. 누락된 물리정보를 AI 포맷 변환만으로 복원하는 것이 일반적으로 불가능한 이유다.

**T8. 조합의 조건부 충분성.** 각 기술을 관계 (R_i⊆X×X), 허용 진입 상태 (P_i), 목표 상태 (G_i), 적용 가능한 물리 제약 (K_i)로 표현한다. 모든 (x∈P_i∩K_i)에서 (R_i)의 가능한 결과가 (G_i)에 속하고, (G_i⊆P_{i+1}∩K_{i+1})이며 최초 상태가 (P_1∩K_1)에 속하면 귀납법으로 전 기술의 조합은 마지막 목표 집합에 도달한다. 단, 각 기술이 실제로 종료 및 실현 가능하고 안전 제약을 전체 실행 중 만족한다는 별도 증명이 필요하다. endpoint label만 맞는 것은 충분하지 않다. 예: 두 세계가 관측 x=1을 공유하나 숨은 gripper state h=0/1이 다르고 다음 기술의 실행 조건이 h=0이면 겉보기 연결만으로 조합 성공을 보장할 수 없다.

따라서 Brown의 최소 재사용 단위는 "움직임"만이 아닌 **관측된 상태 변화 + 관측 불충분 목록 + 실행 가능 조건 + 불확실도 + 검증 근거**다. 단순히 더 많은 데이터를 받아도 새로운 정보가 없다면 가설 검증이 되지 않는다.

경제성 역시 별도 gate. 동일 task 성공률(통계적 검정 포함), 장비/환경/안전 조건에서 실제 시연시간 단위로 (D_{reuse}=D_{primitive}+D_{adapt}+D_{verify}+D_{mapping})을 전부 계상해야 한다. 10배 시연 비용 절감은 (D_{reuse}≤0.1D_{baseline})이라는 실험 계약이지 현재 실적이 아니다. 가정은 적응/검증 비용이 절감을 잠식하지 않는다는 것이다.

## 5. 실제 데이터 및 재현

- 전체 Catalog 1,441개 기록 재조회 및 canonical artifact 검증. 278 episode + 1,139 insertion prefix + 24 separate native stream.
- 1,287,695 source rows (동기/비동기 합계이며 independent demonstration count 아님), 14,303,348 유효 scalar, 371,839 masked scalar.
- 128개 NAD verified replay / 1,313개 inspection only. qualified SHA 128개, 원본 split 위반 및 관측된 recording-group split 충돌 0건.
- 16,384 replay gate 조합 / 128 physical capability 조합 / 64 chart mask pattern 조합. 검증 범위 내 이상 승인 0건.
- 기존 정상 회귀 테스트 119/119 통과(스킵 0): v0.1 13, v0.2 20, v0.3 16, v0.4 25, v0.5 45. v0.3 첫 실행은 이전 evaluation.json에 새 retrospective_failure_review 필드가 없어 1개 오류가 발생했으며, 최신 evaluator로 원래 feature/label 결합을 재평가해 생성 결과를 갱신한 뒤 16/16 통과했다. 코드 변경 없이 stale derived artifact를 재생성한 것이다. 원본과 Parquet 기록 별도 확인. Windows 및 browser E2E, 실제 deployment, 새 robot transfer 및 원가 절감 검증하지 않음.

실행 예시 (README에 따른 원본 획득/변환 및 등록 먼저 필요, 실제 원본 파일은 게시하지 않는다):

```sh
python product_v05/audit/run_invariants.py \
  --raw actual_raw --catalog actual_v02 \
  --contact-raw contact_raw --contact-normalized contact_normalized \
  --evaluate-permutation --out product_v05/audit/results.json
```

감사 스크립트는 반례가 **현재 재현됨**을 assert한다. 따라서 이는 수정이 완료되면 실패해야 하는 characterization suite다. 수정 단계에서는 각 반례를 긍정적 보장 테스트로 전환하고 기존 실험 결과는 역사적 증거로 보존해야 한다.

## 6. 다음 구현 계약

1. P0 (C03/C06/C10/C18/C19) gate first. 새로운 기능 및 v0.6 physical transfer 실험 시작 전 5개 재현 모두 거부 또는 안전한 격리로 전환.
2. P1: schema/export representability, time, quaternion, numerical bound, source attribution and preview status. 기존 1,441개 데이터의 유효한 기존 부분이 모두 보존되는지 다시 검증.
3. 제품의 증거 종류를 `claimed / bytes_checked / normalized_replay_verified / physical_validated`로 분리하고 마지막 단계는 실험에서만 발급. 불명확할 경우 degraded mode는 inspection-only.
4. 새로운 대상 로봇에서 검증할 task precondition과 success metric, 원본 split·물리 단위·calibration·시간 동기화·독립 label을 먼저 고정. 실제 학습 효율 및 로봇 간 전이는 그 뒤에 검증.

