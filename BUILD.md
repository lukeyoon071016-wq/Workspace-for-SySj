# Brown Workbench v0.7 · Windows x64

## 실행

1. `Brown-Workbench-v0.7-win-x64.zip` 전체를 로컬 폴더에 푼다. 압축 파일 안에서 실행하지 않는다.
2. `Start-Brown.cmd`를 실행한다. 패키지에 포함한 Python 3.12와 라이브러리를 사용한다. 첫 실행에서 비어 있는 저장소에만 열람용 발췌 기록 5개를 넣는다.
3. 브라우저에서 데이터 가져오기, 품질 확인, 구간 탐색과 내보내기를 사용한다. 브라우저가 뜨지 않으면 콘솔의 `http://127.0.0.1:포트/` 주소를 연다.
4. 상단 `전이 실험`을 누르면 v0.7 본시험 결과가 열린다. [화면 설명](docs/v0.7/WORKBENCH.md)을 참조한다. `결과 선택`에서 v0.6 확장이나 초기 결과로 바꿀 수 있다. v0.6 결과에서 시드를 고르면 검증으로 동결한 시연 수와 시험 결과가 표시된다. 시연 선택과 표본 슬라이더로 변환 전후 좌표·접촉·운반 구간을 확인한다.
5. 새 실험은 종류를 고르고 `로컬 실험 실행`을 누른 뒤 완료될 때까지 서버 창을 유지한다. v0.7 본시험 재현은 6코어 PC에서 약 2시간 걸린다. 내려받은 보고서 ZIP은 `보고서 열기`로 다른 컴퓨터에서도 다시 연다. 보고서 ZIP에는 요약, 실행 시간, 곡선과 해시 목록이 들어간다. v0.7 보고서에는 원천 기록 전체와 장면별 원장이 들어간다. v0.6 기본 제공 결과에는 대표 시연 2개, 직접 실행한 결과에는 전체 시연과 장면별 로그가 포함된다.
6. 종료는 콘솔에서 Ctrl+C. 기본 데이터 위치는 `%LOCALAPPDATA%\Brown\Workbench`다. 포트를 고정하거나 별도 저장소를 지정하려면 `Start-Brown.cmd --port 8765 --store D:\BrownData`를 사용한다. 저장소는 한 번에 한 서버에서 사용한다.

기존 저장소 이전은 [안정화 안내](product_v05/STABILITY.md)를 참조한다. 실물 데이터와 모의 시연은 분리한다. `experiments` 아래 완료 표식이 없는 실행은 결과로 노출되지 않는다. 실패한 실행은 같은 디렉터리의 `console.log`에서 확인한다. Windows에서 DLL 오류가 나면 Microsoft Visual C++ 2015–2022 x64 런타임을 확인한다.

다른 PC에서 배포본을 검수할 때는 [v0.7 시동 체크리스트](docs/v0.7/STARTUP.md)를 따른다.

## 소스에서 실행

Windows에서 Python 3.12와 `py` 런처를 설치한 경우 `Start-Brown.cmd`가 프로젝트 전용 `.venv`를 만들고 의존성을 설치한다. 소스판의 설치에는 네트워크가 필요하다. 다른 환경은 아래처럼 실행한다.

```sh
python -m pip install -r product_v05/requirements.txt -r transfer_v06/requirements.txt
python launch.py
```

## 검증 및 패키지 재생성

추가 검증 도구는 Node 22 이상과 Python Playwright다. 실제 Chrome 경로를 지정하면 별도 Chromium 설치가 필요 없다.

```powershell
python -m pip install playwright
python tests/regression.py
python product_v05/lab_browser.py --chromium 'C:\Program Files\Google\Chrome\Application\chrome.exe' --out .brown-ui --live
```

실제 자료 전체 시험은 [환경 변수 목록](product_v05/STABILITY.md)에 더해 `BROWN_EXPANDED_RUN`에 `python -m transfer_v06 run .brown-v06-expanded --profile expanded` 출력 경로를 지정하고 `python tests/regression.py --full`을 실행한다. 실험 조건과 해석은 [결과 보고서](transfer_v06/RESULTS.md)에 있다.

깨끗한 Git 체크아웃, 재배포 가능한 Windows x64 독립형 CPython 3.12와 별도 빈 패키지 디렉터리를 준비한다. 실행 파일과 DLL, `Lib`, `DLLs`, `LICENSE.txt`가 있는 Python 루트를 지정한다.

```powershell
py -3.12 -m pip install --target C:\BrownBuild\packages -r product_v05/requirements.txt -r transfer_v06/requirements.txt
py -3.12 build_windows.py --runtime C:\BrownBuild\python --packages C:\BrownBuild\packages
```

생성기는 Git 추적 파일과 별도 런타임을 담고 `build.json`에 커밋을 기록한다. 이미 있는 ZIP은 덮어쓰지 않는다. 개인 저장소, 원본 데이터, `.git`, GitHub 자동화 설정은 넣지 않는다. 런타임 및 라이브러리의 라이선스는 패키지 내 `Runtime`과 각 배포판의 메타데이터에 포함된다.
