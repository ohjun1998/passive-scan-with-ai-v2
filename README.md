# Passive Scan with AI v2

이미 저장한 웹 트래픽과 Passive Scan 결과를 분석하는 로컬 보고서 도구입니다. URL별 응답 상태, 이전 결과와의 차이, 검토 후보를 HTML 대시보드에서 확인할 수 있습니다. 입력 파일을 읽는 동안 대상 사이트에 요청을 보내지 않습니다.

기존 `passive_scan_with_AI` 저장소의 `maim` 브랜치, 커밋 `b6ef8924b3d6092245ca69194ae59097be69a3db`의 보고서 처리 코드를 기반으로 합니다.

## 보고서 열기

Python 3.10 이상에서 실행합니다.

```bash
python -m pip install -r requirements-local.txt
python local_run.py capture.har --open
```

HAR 외에도 기존 Passive Scan HTML·XLSX·ZIP, 압축을 푼 보고서 폴더, `targets.txt`와 `results/`가 있는 작업 폴더를 입력할 수 있습니다. `--output`으로 결과 폴더를 지정할 수 있습니다. 기본값은 홈 디렉터리의 `PassiveScanReports`입니다.

## AI 검토

- **Halogen**이 같은 PC에서 실행 중이면 `python local_run.py capture.har --ai --open`으로 로컬 검토를 추가합니다. 기본 포트는 `8731`이며 `--port`로 바꿀 수 있습니다.
- **Codex CLI**에서 ChatGPT 계정으로 로그인한 뒤 `python candidate_review.py dashboard.html --list`로 후보 묶음을 확인합니다. `python candidate_review.py dashboard.html --group 2`처럼 묶음을 지정하면 검토 결과가 포함된 새 HTML을 만듭니다. 모델에는 규칙 유형과 HTTP 상태 집계만 전달합니다.
- **보고서에 질문**은 로컬 뷰어에서 답변에 필요한 집계를 ChatGPT에 전달합니다. [설치와 사용 방법](docs/report-chat.md)

## 테스트

```bash
python -m pip install -r requirements-report-chat.txt
python -m unittest discover -s tests -v
```
