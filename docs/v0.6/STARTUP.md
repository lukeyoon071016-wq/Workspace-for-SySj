# Brown Workbench v0.6 · Windows 배포본 첫 시동 체크리스트

검수 대상은 v0.6.0-rc.2의 `Brown-Workbench-v0.6-win-x64.zip`이다. rc.1과 파일 이름이 같으므로 크기와 해시로 구별한다. 이 문서는 시험 절차이며 통과 보고서가 아니다. [보고서 양식](REPORT_TEMPLATE.md)을 복사해 결과를 기록한다. [빌드 안내](../../BUILD.md) · [시동 코드](../../launch.py) · [실험 판정 기준](../../transfer_v06/DESIGN.md)

## 범위와 판정

- 필수 S01–S08: 압축 해제 → 첫 시동 → 예시 데이터 → 내보내기 → 두 기준 결과 → 새 `legacy` 실험 → 종료 및 재시동. 기본 검수에 별도 Python·Node 설치, 실제 로봇, 실제 원본 데이터는 필요 없다.
- 확장 X01–X04: 새 `expanded` 실험, 실자료 검증, 화면 크기, 소스 회귀. 필수 시동과 별도로 판정한다.
- 각 항목은 `PASS`, `FAIL`, `BLOCKED`, `NOT_RUN` 중 하나다. 기대값과 다른 동작은 `FAIL`, ZIP 부재 등 전제 미충족은 `BLOCKED`, 미실시는 `NOT_RUN`이다. 실제 관측과 근거가 있어야 `PASS`다.
- 종합 시동 판정은 필수 항목만 본다. 하나라도 실패하면 `FAIL`, 실패는 없지만 막힌 항목이 있으면 `BLOCKED`, 남은 미실시가 있으면 `NOT_RUN`, 모두 통과한 경우에만 `PASS`다. 연구 결과 `INCONCLUSIVE`는 정상적으로 끝난 실험에서도 나온다.

## S01 · ZIP과 검수 환경 확인

[v0.6.0-rc.2 사전 배포](https://github.com/lukeyoon071016-wq/Workspace-for-SySj/releases/tag/v0.6.0-rc.2)의 Assets에서 [Brown-Workbench-v0.6-win-x64.zip](https://github.com/lukeyoon071016-wq/Workspace-for-SySj/releases/download/v0.6.0-rc.2/Brown-Workbench-v0.6-win-x64.zip)을 받는다. 필수 항목은 Windows x64에서만 검수할 수 있다.

GitHub의 소스 ZIP과 Python을 동봉한 배포 ZIP은 다르다. 원본 배포본이 없으면 S01을 `BLOCKED`로 표시한다. 다른 빌드는 별도 검수 건으로 기록한다.

| 원본 배포본 식별 항목 | 대조값 |
|---|---|
| 파일 크기 | 142,780,581 bytes |
| SHA-256 | `e31fb1f49d8d0e07e70dfd4f99e93493e4072a8155f75bfbd2130dfc459cf989` |
| `build.json`의 `commit` | `3dd67ec8e1f6a5e6195fddc4985f60cbddf6dafa` |
| `target` / `physical_reuse` | `Windows x64` / `BLOCKED` |

rc.2는 모의실험의 탁자를 평면에서 상자로 바꾸고 기준 결과를 새로 만든 배포본이다. 동봉 Python과 라이브러리는 rc.1과 같다. [rc.1 검수 결과](https://github.com/lukeyoon071016-wq/Workspace-for-SySj/blob/reports/brown-v06-20270101-1911/docs/v0.6/reports/20270101-1911-win-x64.md)를 rc.2의 통과 근거로 쓰지 않는다.

Windows x64에서 ZIP이 있는 폴더를 PowerShell로 열고 아래 명령을 실행한다. 새 임시 폴더를 쓰고 기존 `%LOCALAPPDATA%\Brown\Workbench`를 검수에 사용하지 않는다. 원본 해시가 다르면 실행을 멈추고 공급된 빌드를 먼저 확인한다.

```powershell
$zip = Get-Item -LiteralPath '.\Brown-Workbench-v0.6-win-x64.zip' -ErrorAction Stop
$sha = (Get-FileHash -LiteralPath $zip.FullName -Algorithm SHA256).Hash
$zip.Length
$sha
if ($zip.Length -ne 142780581 -or $sha -ne 'e31fb1f49d8d0e07e70dfd4f99e93493e4072a8155f75bfbd2130dfc459cf989') {
    throw 'Original package mismatch'
}
$root = Join-Path $env:TEMP ('Brown06-' + [guid]::NewGuid().ToString('N').Substring(0,8))
$store = Join-Path $root '확인 저장소'
Expand-Archive -LiteralPath $zip.FullName -DestinationPath $root -ErrorAction Stop
$app = Join-Path $root $zip.BaseName
Set-Location -LiteralPath $app -ErrorAction Stop
$app
$store
Get-Item .\Start-Brown.cmd, .\Runtime\python.exe, .\launch.py, .\product_v05\demo\previews.json -ErrorAction Stop
Get-Content .\build.json -Raw
```

확인할 것: 전체 압축 해제가 오류 없이 끝난다. 위 파일과 빌드 정보가 맞는다. OS 빌드·브라우저 버전·기존 Python 설치 여부·네트워크 상태를 남긴다. 경로에 공백과 한글이 있는지 확인한다. `Runtime\python.exe`가 없으면 중단한다. [실행 스크립트](../../Start-Brown.cmd)가 소스 설치 경로로 넘어가면 휴대용 실행을 검증할 수 없다.

## S02 · 첫 시동

가능하면 처음부터 외부망이 없는 Windows 환경에서 검사한다. 네트워크가 연결된 상태로만 확인했다면 오프라인 동작을 검증했다고 쓰지 않는다.

```powershell
.\Start-Brown.cmd --store "$store"
```

- 콘솔에 `Brown Workbench v0.6: http://127.0.0.1:<포트>/`, `Data:`의 시험용 저장소, `Ctrl+C to stop.`이 나온다. 포트 번호는 고정하지 않는다. 실행부터 첫 화면의 기록 수가 표시될 때까지 걸린 시간을 잰다.
- 시스템 Python, `pip install`, 별도 서버나 관리자 권한을 요구하지 않는다. 서버 프로세스의 실행 경로는 압축 해제한 폴더의 `Runtime\python.exe`다. 시작 시 예외·DLL 오류·즉시 종료가 없어야 한다.
- 기본 브라우저가 자동으로 열리고 `로봇 경험 작업대`가 표시된다. 열리지 않으면 콘솔 주소를 직접 열어 서버 응답 여부를 따로 기록한다. 수동 접속 성공으로 자동 실행 실패를 덮지 않는다.

첫 콘솔은 그대로 두고 두 번째 PowerShell 창에서 실제 출력된 주소로 확인한다. 재시동 때는 주소를 다시 받는다.

```powershell
$base = (Read-Host '콘솔 URL').TrimEnd('/')
if ($base -notmatch '^http://127\.0\.0\.1:[0-9]+$') { throw 'Use the local console URL' }
$port = ([uri]$base).Port
$listeners = Get-NetTCPConnection -State Listen -LocalPort $port
$listeners | Select-Object LocalAddress, LocalPort, OwningProcess
Get-Process -Id $listeners.OwningProcess | Select-Object Id, Path
(Invoke-RestMethod "$base/api/stats").stats
Invoke-RestMethod "$base/api/lab/status"
```

Brown 서버는 `127.0.0.1`에만 바인딩되어야 한다. 새 저장소에서 `records=5`, `source_checked=0`, `replay_verified=0`, `physical_reuse=BLOCKED`를 확인한다. 실험 상태는 `job=null`, `runs`에는 `expanded`, `reference`만 있다. 예시 5건을 실자료 1,441건과 혼동하지 않는다.

## S03–S06 · 브라우저와 기준 결과

개발자 도구의 Console과 Network를 열고 새로고침한다. Brown 페이지의 자바스크립트 오류, 실패한 요청과 외부 전송 여부를 기록한다.

| ID | 조작 | 기대값 |
|---|---|---|
| S03 | 데이터 탐색에서 OpenManipulator-X를 고르고 유일한 기록을 연다. `reserved_gripper_force`에서 `arm_joint_position`으로 전환한다. 없는 이름을 검색한 뒤 지운다. | 첫 채널은 90개 셀이 마스킹되고 미관측을 0으로 그리지 않는다. 두 번째 채널은 관절 시계열이다. 검색 결과 0건에서 이전 상세가 사라지고 검색을 풀면 돌아온다. |
| S04 | 같은 예시에서 `이 기록 내보내기` → `전체 경험 · 마스크 포함` → `ZIP 다운로드`. | `관측 → 기록된 명령`은 비활성이다. ZIP의 `manifest.json`은 `mode=experience`, `masked_scalar_cells>0`, `physical_reuse=BLOCKED`다. `data.parquet`, `records.jsonl`, `observability.json`이 있다. |
| S05 | `전이 실험` → `확장 기준 결과`. 시드 601과 602, `601-source-00`과 `601-target-00`을 전환하고 표본 슬라이더를 움직인다. | A–E 다섯 행. E의 신규 시연은 601과 602 모두 0회다. 원천 mm·ms와 대상 cm·s가 각각 공통 m·s로 변환된다. 운반 구간과 적용 근거가 바뀐다. E 대 B는 `산출 불가`다. |
| S06 | 확장 결과에서 `보고서 ZIP`을 내려받고 `초기 기준 결과`로 바꿔 한 번 더 받는다. 두 파일을 구별해 저장한다. | 초기 결과는 A/B/E 세 행이다. 각 ZIP의 `manifest.json`과 내용물이 아래 표와 맞는다. 두 기준 결과를 열어도 새 실험이 시작되지 않는다. |

| 확인 대상 | 초기 기준 `reference` | 확장 기준 `expanded` |
|---|---|---|
| 시드 / 비교군 | 61–63 / A·B·E | 601–605 / A·B·C·D·E |
| `curves.csv` 데이터 행, 헤더 제외 | 108 | 300 |
| `examples.jsonl` 대표 시연 | 2 | 2 |
| 선택 예산의 신규 시연 횟수 | A 10, B·E 0 | A 10, B·C·D·E 0 |
| 연구 판정 / E 대 B | `INCONCLUSIVE` / `ZERO_BASELINE_TIME` | `INCONCLUSIVE` / `ZERO_BASELINE_TIME` |

확장 기준의 선택 예산에서 시험 위반은 0건이다. 전 예산의 검증 낙하 1건과 시험 낙하 7건은 별도이며 모두 A에서 나왔다. 시험 판정 15,000건은 고유 장면 500개를 여러 방법과 예산에서 비교한 값이다. [저장된 결과](../../transfer_v06/RESULTS.md)는 예상값으로만 쓰고 실제 관측 열에 복사하지 않는다.

## S07 · 동봉 런타임으로 새 실험

1. `결과 선택` 대신 `새 실험`에서 `초기 · A/B/E · 3시드`를 고르고 `로컬 실험 실행`을 한 번 누른다. 서버 창을 유지한다.
2. `실험 진행 중`과 실행 버튼 비활성, 새 실행 ID와 `legacy` 프로필을 확인한다. 완료 후 해당 ID가 결과 목록에 나타나고 선택된다. 기준 결과가 계속 보인 경우에는 새 실행을 확인한 것으로 세지 않는다.
3. `<시험 저장소>\experiments\<실행 ID>\`의 `console.log`, `complete.json`, `output\summary.json`, `output\runtime.json`, `output\selection.json`을 확인한다. `complete.json`의 `state`는 `complete`다. `legacy`는 `summary.json`에 `profile`이 없을 수 있다.
4. 새 결과에서 ZIP을 받는다. `manifest.run`이 새 ID와 같고 `demonstrations.jsonl` 96행, `curves.csv` 108행, 시험 로그 1,296행이어야 한다. 기준 결과의 대표 시연 2행과 구분한다. 실행 시간과 시드별 예산·판정·위반 차이를 기록한다.
5. 중단·실패 시 실행 ID, 오류 유형, 실패 직전 조작, `console.log` 끝부분과 완료 표식 유무를 기록한다. 실패한 실험을 완료 목록에 노출하면 안 된다. 재시도는 별도 ID로 남긴다.

### 실험 ZIP 대조

S06 두 파일과 S07 새 파일을 각각 검사한다. 두 번째 PowerShell 창을 압축 해제한 앱 폴더로 옮긴 뒤 아래 블록을 파일마다 실행한다. 입력할 때 경로 양옆에 따옴표를 넣지 않는다. 외부 라이브러리를 설치할 필요가 없다. 이 검사는 S04의 데이터 ZIP에는 적용하지 않는다.

```powershell
$report = Read-Host '실험 ZIP 전체 경로'
Get-FileHash -Algorithm SHA256 -LiteralPath $report
@'
import csv, hashlib, io, json, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    m = json.loads(z.read("manifest.json"))
    assert len(set(z.namelist())) == len(z.namelist())
    assert set(z.namelist()) == set(m["sha256"]) | {"manifest.json"}
    for name, digest in m["sha256"].items():
        assert hashlib.sha256(z.read(name)).hexdigest() == digest, name
    s = json.loads(z.read("summary.json"))
    assert s["scope"] == m["scope"] == "SIMULATION_ONLY"
    assert s["physical_reuse"] == m["physical_reuse"] == "BLOCKED"
    assert s["status"] == m["status"] and m["field_cost_savings"] is None
    rows = list(csv.DictReader(io.StringIO(z.read("curves.csv").decode("utf-8"))))
    print("run/status/curves:", m["run"], s["status"], len(rows))
    for name in ("examples.jsonl", "demonstrations.jsonl", "test_trials.jsonl"):
        if name in z.namelist():
            print(name, len(z.read(name).splitlines()))
    for r in s["results"]:
        print(r["seed"], {k: v["budget"] for k, v in r["arms"].items()}, r["savings_vs"]["B"])
'@ | & .\Runtime\python.exe -E -s -B - "$report"
if ($LASTEXITCODE -ne 0) { throw 'Report check failed' }
```

보고서 내부 해시는 파일 간 일관성을 검사한다. 실행 ID·시드·건수·판정은 출력과 화면, 위 표를 따로 비교한다.

## S08 · 종료와 재시동

실험 완료 후 첫 콘솔에서 Ctrl+C로 종료한다. 기존 포트에 Brown이 더는 수신하지 않고 해당 서버 프로세스가 끝났는지 확인한다. 같은 PowerShell 창에서 아래처럼 **기존 시험 저장소**를 다시 지정한다.

```powershell
.\Start-Brown.cmd --store "$store" --no-browser
```

이번에는 자동으로 브라우저가 뜨지 않아야 한다. 새 콘솔 주소로 접속한다. 예시가 5건 그대로이며 중복되지 않고 S07 실행 ID와 보고서가 유지되는지 확인한다. 재시동 직후 `job=null`이어도 완료된 ID는 `runs`에 있어야 한다. 다시 Ctrl+C로 종료한다.

## 선택 검증

| ID | 조건과 확인 방법 |
|---|---|
| X01 | `확장 · A–E · 5시드`를 새로 실행한다. S07처럼 새 ID, 시연 160행, 곡선 300행, 시험 로그 15,000행, 전체와 선택 예산의 낙하·충돌을 구분한다. 성공 수·선택 예산·판정은 기준과 같아야 한다. A의 실패 유형(`failures`, `violations`)은 CPU에 따라 몇 행 다를 수 있으며, 다르면 시드·방법·예산을 기록한다. |
| X02 | 기존 원본과 검증된 카탈로그의 별도 복사본이 있을 때만 수행한다. [실자료 UI 시험](../../product_v05/test_ui.py)의 1,441건, 원본 미검증 CSV의 지도학습 차단, 승인된 `omx_pick_place_300_train_003`의 학습용 751행을 대조한다. 예시 저장소와 섞지 않는다. |
| X03 | Chrome에서 너비 1440px·390px로 데이터 탐색과 전이 실험을 확인한다. 표 내부 스크롤과 페이지 전체가 잘리는 현상을 구분한다. |
| X04 | 소스판이 필요하면 [검증 명령](../../BUILD.md#검증-및-패키지-재생성)과 [전이 실험 브라우저 시험](../../product_v05/lab_browser.py)을 별도 환경에서 수행한다. 이 시험은 자체 임시 서버를 띄우므로 배포 ZIP의 시동을 대신하지 못한다. |

## 보고서 인계

`docs/brown-v0.6-startup` 브랜치의 이 체크리스트가 포함된 커밋에서 보고서용 브랜치를 만든다. [양식](REPORT_TEMPLATE.md)을 `docs/v0.6/reports/YYYYMMDD-HHmm-win-x64.md`로 복사하고 실제 검수 시각을 파일명에 쓴다. 양식 자체나 제품 코드는 수정하지 않는다. 실패·차단도 보고서로 남긴다.

실행 ID, 수치와 정리한 오류 발췌, 증거 파일명·해시를 남긴다. ZIP, 런타임, DB, 원본 데이터, 전체 콘솔 로그, 개인 경로는 커밋하지 않는다. `git diff --cached --check`와 `git diff --cached --stat`으로 보고서 범위만 확인한 뒤 별도 커밋으로 푸시하고 브랜치·커밋·보고서 링크를 전달한다.
