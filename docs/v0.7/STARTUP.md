# Brown Workbench v0.7 · Windows 시동 체크리스트

검수 대상은 v0.7.0-rc.1의 `Brown-Workbench-v0.7-win-x64.zip`이다. 이 문서는 절차이며 통과 보고서가 아니다. 결과는 [보고서 양식](REPORT_TEMPLATE.md)을 복사해 적는다. [설치와 실행](../../BUILD.md) · [화면 설명](WORKBENCH.md) · [본시험 결과](TRANSFER.md)

## 범위와 판정

- **필수 S01–S09**: 압축 해제, 첫 시동, 데이터 화면, v0.7 결과, 보고서 저장과 다시 열기, v0.6 결과, 새 실험, 재시동. Python이나 Node를 따로 설치하지 않는다. 실제 로봇과 원본 데이터도 필요 없다.
- **선택 X01–X04**: 필수 항목과 따로 판정한다.
- **v0.7 본시험은 다시 실행하지 않는다.** `새 실험`의 기본값이 v0.7 본시험이므로 S08에서 반드시 v0.6 초기로 바꾼 뒤 실행한다.
- 각 항목은 `PASS`, `FAIL`, `BLOCKED`, `NOT_RUN` 중 하나다. 기대와 다르면 `FAIL`, ZIP이 없는 등 시작할 수 없으면 `BLOCKED`, 하지 않았으면 `NOT_RUN`이다. 직접 본 값이 있어야 `PASS`다.
- 종합 판정은 필수 항목만 본다. 하나라도 실패하면 `FAIL`, 실패 없이 막힌 항목이 있으면 `BLOCKED`, 하지 않은 항목이 있으면 `NOT_RUN`, 모두 통과해야 `PASS`다.
- 연구 결과 `NOT_SUPPORTED`와 `INCONCLUSIVE`는 정상 표시다. 시동 실패로 세지 않는다.

## S01 · 파일 확인과 압축 해제

[v0.7.0-rc.1 사전 배포](https://github.com/lukeyoon071016-wq/Workspace-for-SySj/releases/tag/v0.7.0-rc.1)의 Assets에서 [Brown-Workbench-v0.7-win-x64.zip](https://github.com/lukeyoon071016-wq/Workspace-for-SySj/releases/download/v0.7.0-rc.1/Brown-Workbench-v0.7-win-x64.zip)을 받는다. `Source code` ZIP은 배포본이 아니다.

| 항목 | 기대값 |
|---|---|
| 크기 | 144,896,151 bytes |
| SHA-256 | `4432d103ae6bd496680eddc674dd6edae041fd5152a2d0381d46d0c8d378bd02` |
| `build.json`의 `commit` | `7bd67ddd2566425dc14c17cb882dfd5a6cdf4ca0` |
| `target` / `physical_reuse` | `Windows x64` / `BLOCKED` |

ZIP이 있는 폴더에서 PowerShell을 열고 실행한다. 새 임시 폴더와 검수용 저장소를 만들며 평소 쓰는 `%LOCALAPPDATA%\Brown\Workbench`는 건드리지 않는다.

```powershell
$zip = Get-Item -LiteralPath '.\Brown-Workbench-v0.7-win-x64.zip' -ErrorAction Stop
$sha = (Get-FileHash -LiteralPath $zip.FullName -Algorithm SHA256).Hash
if ($zip.Length -ne 144896151 -or $sha -ne '4432d103ae6bd496680eddc674dd6edae041fd5152a2d0381d46d0c8d378bd02') { throw '배포본이 다릅니다' }
$root = Join-Path $env:TEMP ('Brown07 ' + [guid]::NewGuid().ToString('N').Substring(0,8))
$store = Join-Path $root '확인 저장소'
Expand-Archive -LiteralPath $zip.FullName -DestinationPath $root -ErrorAction Stop
Set-Location -LiteralPath (Join-Path $root $zip.BaseName) -ErrorAction Stop
Get-Item .\Start-Brown.cmd, .\Runtime\python.exe, .\launch.py -ErrorAction Stop
Get-Content .\build.json -Raw
"앱: $PWD"; "저장소: $store"
```

기대: 오류 없이 끝나고 `build.json`이 표와 같다. Windows 버전, CPU, 메모리, 기본 브라우저, 기존 Python 설치 여부와 인터넷 연결 여부를 보고서에 적는다. `Runtime\python.exe`가 없으면 멈춘다.

## S02 · 첫 시동

같은 창에서 실행한다. 가능하면 인터넷을 끊고 한다. 연결한 채로 했다면 오프라인 동작을 확인했다고 쓰지 않는다.

```powershell
.\Start-Brown.cmd --store "$store"
```

기대: 콘솔에 `Brown Workbench v0.7: http://127.0.0.1:<포트>/`가 나오고 기본 브라우저에 `로봇 경험 작업대`가 열린다. 설치나 관리자 권한을 요구하지 않는다. 실행부터 화면이 뜰 때까지 걸린 시간을 적는다. 브라우저가 열리지 않아 주소를 직접 입력했다면 자동 열기 실패로 따로 적는다.

이 창은 그대로 두고 두 번째 PowerShell 창에서 확인한다.

```powershell
$base = (Read-Host '콘솔에 나온 주소').TrimEnd('/')
if ($base -notmatch '^http://127\.0\.0\.1:[0-9]+$') { throw '콘솔 주소를 넣으세요' }
$listener = Get-NetTCPConnection -State Listen -LocalPort ([uri]$base).Port
$listener.LocalAddress
(Get-Process -Id $listener.OwningProcess).Path
(Invoke-RestMethod "$base/api/stats").stats | Select-Object records, source_checked, replay_verified, physical_reuse
Invoke-RestMethod "$base/api/lab/status" | ConvertTo-Json -Compress
```

기대: 주소는 `127.0.0.1` 하나, 프로세스는 압축을 푼 폴더의 `Runtime\python.exe`다. `records=5`, `source_checked=0`, `replay_verified=0`, `physical_reuse=BLOCKED`다. 실험 상태는 `job`이 `null`, `runs`가 `adaptive`, `expanded`, `reference`, `imported`가 빈 목록이다.

## S03–S07 · 화면

F12로 개발자 도구를 열고 새로고침한다. 콘솔의 빨간 오류, 실패한 요청, `127.0.0.1`이 아닌 곳으로 나가는 요청을 적는다. S06에서 일부러 낸 거절은 빼고 모두 0건이어야 한다.

| ID | 할 일 | 기대 |
|---|---|---|
| S03 데이터 | 첫 화면에서 OpenManipulator-X 기록을 연다. 채널을 `reserved_gripper_force`에서 `arm_joint_position`으로 바꾼다. 없는 이름을 검색했다가 지운다. `이 기록 내보내기` → `전체 경험 · 마스크 포함` → `ZIP 다운로드`. | 첫 채널은 90칸이 결손이며 0으로 그리지 않는다. 검색 결과가 0건이면 이전 상세가 사라진다. `관측 → 기록된 명령`은 고를 수 없다. ZIP의 `manifest.json`은 `mode=experience`, `physical_reuse=BLOCKED`다. |
| S04 v0.7 판정 | 위쪽 `전이 실험`을 누른다. | 제목 위에 `V0.7`. 두 가설 모두 `미지지`, `9 / 10 시드`, `확인 실패: 701`, 시험 규모 `10 × 104`. 방법 표는 7행이고 EP는 `0초 이상`이다. 실험 범위의 L3–L5는 `NOT_RUN`, 비용의 인시와 금액은 `측정하지 않음`이다. |
| S05 실패와 추적 | 시드 701에서 [아래 표](#s05-기대값)의 값을 본다. 원천 기록을 바꾸고 구간 단추와 표본 슬라이더를 움직인다. 시드를 702로 바꾼다. | 아래 표와 같다. 702에서는 PH 대비 시간 차이가 `산출 불가 (PH 0초)`다. |
| S06 보고서 | 결과 선택이 `v0.7 본시험 · 결과`일 때 `보고서 ZIP`을 받고 [ZIP 검사](#zip-검사)를 한다. 그 파일을 `보고서 열기`로 연다. 한 번 더 연다. 이어서 [고친 보고서](#고친-보고서)를 연다. | 첫 번째는 `보고서를 열었습니다`, 두 번째는 `이미 저장된 보고서입니다`. 결과 선택에 `가져온 보고서`가 하나만 생기고 판정은 그대로 `미지지`다. 고친 파일은 `보고서를 열지 못했습니다`와 `changed report file: curves.csv`가 나오고 목록에 남지 않는다. |
| S07 v0.6 결과 | `v0.6 확장 · 결과`와 `v0.6 초기 · 결과`를 차례로 고르고 각각 보고서 ZIP을 받아 검사한다. | 제목 위가 `V0.6`으로 바뀐다. 확장은 A–E 5행, 초기는 A·B·E 3행이고 둘 다 E 대 B가 `산출 불가`다. |

### S05 기대값

| 위치 | 시드 701의 값 |
|---|---|
| 시드별 결과 · EP | 신규 시연 0회, 92 / 104, 위반 0건, `시험 미달` |
| 판정 조건 | 목표 성능 `미충족`, A 대비 −9.6%p `미충족`, PH 대비 −6.7%p `미충족` |
| 같은 장면 비교 · 0회 · PH | 둘 다 성공 91, EP만 1, PH만 8, 둘 다 실패 4. EP 실패 12건 모두 `너무 느림` |
| 원천 기록 `701-11-00` | `바꿔서 사용`. `운반 · 변경` 구간의 이유는 `원래 경로가 기둥에 부딪힘`이다. 점선 경로가 기둥을 돌아간다. |
| 원천 기록 `701-11-08` | `일부만 확인 · 학습 제외`. 새 경로를 만들지 않는다. |

### ZIP 검사

두 번째 창에서 앱 폴더로 옮긴 뒤 실험 ZIP마다 실행한다. S03의 데이터 ZIP에는 쓰지 않는다.

```powershell
Set-Location -LiteralPath (Read-Host 'S01에 나온 앱 폴더')
$report = Read-Host '실험 ZIP 전체 경로 (따옴표 없이)'
@'
import hashlib, json, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    names, m = z.namelist(), json.loads(z.read("manifest.json"))
    assert len(set(names)) == len(names) and set(names) == set(m["sha256"]) | {"manifest.json"}
    for name, digest in m["sha256"].items():
        assert hashlib.sha256(z.read(name)).hexdigest() == digest, name
    assert m["scope"] == "SIMULATION_ONLY" and m["physical_reuse"] == "BLOCKED" and m["field_cost_savings"] is None
    s = json.loads(z.read("summary.json"))
    print("run:", m["run"], "| files:", len(names), "| curves:", len(z.read("curves.csv").splitlines()) - 1, "| status:", m["status"])
    for key in ("hypothesis_1", "hypothesis_2"):
        if key in s:
            print(key, s[key]["verdict"])
    print("not run:", [x["level"] for x in m.get("levels", []) if x["status"] == "NOT_RUN"])
'@ | & .\Runtime\python.exe -E -s -B - "$report"
if ($LASTEXITCODE -ne 0) { throw 'ZIP 검사 실패' }
```

| 결과 | 파일 수 | 곡선 행 | status |
|---|---:|---:|---|
| v0.7 본시험 `adaptive` | 18 | 1,120 | `COMPLETED`, 두 가설 `NOT_SUPPORTED`, L3–L5 미실행 |
| v0.6 확장 `expanded` | 6 | 300 | `INCONCLUSIVE` |
| v0.6 초기 `reference` | 5 | 108 | `INCONCLUSIVE` |
| S08의 새 실험 | 12 | 108 | `INCONCLUSIVE` |

### 고친 보고서

같은 창에서 v0.7 보고서의 사본을 만든다. 원본은 바뀌지 않는다.

```powershell
$report = Read-Host 'v0.7 보고서 ZIP 전체 경로 (따옴표 없이)'
@'
import sys, zipfile
source = sys.argv[1]
target = source[:-4] + "-changed.zip"
with zipfile.ZipFile(source) as a, zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as b:
    for name in a.namelist():
        b.writestr(name, a.read(name) + (b" " if name == "curves.csv" else b""))
print("created", target.encode("unicode_escape").decode())
'@ | & .\Runtime\python.exe -E -s -B - "$report"
```

## S08 · 새 실험

1. **`새 실험`을 `v0.6 초기 · A/B/E · 3시드`로 바꾼다.** 그다음 `로컬 실험 실행`을 한 번 누른다. 개발 PC에서는 1분쯤 걸렸다.
2. `실험 진행 중`이 나오고 실행 단추가 잠긴다. 끝나면 `실험 완료`가 나오고 새 실행이 선택된다.
3. 보고서 ZIP을 받아 검사한다. `run`이 새 실행 ID여야 한다. 시드 61–63의 신규 시연은 A 10회, B와 E 0회다.
4. 실패하면 실행 ID, 직전 조작, `<저장소>\experiments\<실행 ID>\console.log`의 끝부분을 적는다. 실패한 실행이 결과 목록에 나오면 안 된다.

v0.7 본시험을 잘못 시작했다면 콘솔에서 Ctrl+C로 끝내고 보고서에 적는다. 끝나지 않은 실행은 결과 목록에 나오지 않아야 한다.

## S09 · 종료와 재시동

첫 창에서 Ctrl+C로 끝낸 뒤 같은 저장소로 다시 시작한다.

```powershell
.\Start-Brown.cmd --store "$store" --no-browser
```

기대: 이전 포트가 닫히고 새 주소가 나온다. 브라우저는 자동으로 열리지 않는다. 데이터는 5건 그대로다. `전이 실험`에 가져온 보고서와 S08의 실행이 남아 있고 둘 다 열린다. 가장 최근 결과가 먼저 나온다. 확인 후 Ctrl+C로 끝낸다.

## 선택 검수

| ID | 할 일 |
|---|---|
| X01 v0.6 저장소 | v0.6을 쓰던 저장소의 **복사본**을 `--store`로 연다. 기록 수와 이전 실험 보고서가 그대로여야 한다. |
| X02 v0.6 확장 실험 | `v0.6 확장 · A–E · 5시드`를 실행한다. 성공 수, 선택 예산, 판정이 기준과 같아야 한다. A의 실패 유형은 CPU에 따라 몇 행 다를 수 있다. |
| X03 화면 크기 | 너비 1440px와 390px에서 두 화면을 본다. 표 안의 좌우 이동은 정상이고 페이지 전체가 옆으로 밀리면 안 된다. |
| X04 소스 회귀 | 별도 환경에서 [검증 명령](../../BUILD.md#검증-및-패키지-재생성)을 실행한다. 배포본 시동을 대신하지 않는다. |

## 보고서 넘기기

1. `main`에서 `reports/brown-v07-YYYYMMDD-HHmm` 브랜치를 만든다.
2. [양식](REPORT_TEMPLATE.md)을 `docs/v0.7/reports/YYYYMMDD-HHmm-win-x64.md`로 복사해 채운다. 양식과 제품 코드는 고치지 않는다.
3. ZIP, DB, 전체 콘솔 로그, 사용자 이름이 든 경로는 커밋하지 않는다. 저장소가 공개되어 있다.
4. 실패하거나 막힌 결과도 그대로 커밋하고 브랜치와 커밋을 알린다.
