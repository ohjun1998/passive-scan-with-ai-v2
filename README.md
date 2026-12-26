# Passive Scan with AI

## v3.1 보고서 센터

저장된 보고서의 집계와 기간별 추이를 비교하고, 확인된 항목의 담당자와 조치 기한, 완료 근거를 관리합니다. 보안 관리에서 자산 대장과 구성품 명세를 비교하고 월별 현황을 CSV 또는 PDF로 저장할 수 있습니다.

- [독립형 HTML 다운로드](https://github.com/ohjun1998/passive-scan-with-ai-v2/raw/refs/heads/main/report_center/Report_Center_v3.html) · [기능과 사용 방법](report_center/README.md)
- 저장소 루트에서 `python3 report_center`를 실행하면 기존 Halogen 설정으로 로컬 AI 요약을 사용할 수 있습니다.
- 저장한 형식 2의 HTML을 **가져오기**로 연 뒤 **종합 현황 → 조치 연결**을 누르세요. 보고서 없이도 **보안 관리** 메뉴를 바로 열 수 있습니다.
- 기존 보고서 파일과 비공개 보관함은 그대로 유지됩니다. 브라우저를 옮길 때는 **보관함**의 보고서 백업과 **보안 관리 → 백업·복원**의 관리 기록 백업을 함께 가져오세요.

## 기존 v2 보고서와 실행 환경

GitHub Actions에서 URL을 수집하고 HTML 보고서를 만들거나, 이미 저장한 웹 트래픽과 Passive Scan 결과를 로컬에서 분석합니다. URL별 응답 상태, 이전 결과와의 차이, 검토 후보를 HTML 대시보드에서 확인할 수 있습니다.

기존 `passive_scan_with_AI` 저장소의 `maim` 브랜치, 커밋 `b6ef8924b3d6092245ca69194ae59097be69a3db`의 수집·보고서 처리 코드를 기반으로 합니다.

## GitHub Actions에서 full 실행

1. 저장소의 **Settings → Secrets and variables → Actions → New repository secret**에서 아래 설정을 등록합니다.
2. **Actions → Passive Scan with AI v2 → Run workflow**를 엽니다.
3. 브랜치 `main`, `mode`는 `full`을 선택합니다. AI 실행부 연결을 완료했다면 **AI 검토 포함**을 켭니다.
4. **Run workflow**를 누릅니다. 완료한 실행의 **Artifacts → passive-recon-master-report-secured**를 다운로드합니다. 바깥 ZIP을 풀고 내부 ZIP에 `ACTIONS_CRYPTO_PASSWORD`를 입력한 뒤 HTML을 엽니다.

| Secret | 등록할 값 |
| --- | --- |
| `TARGET_DOMAINS` | 허용된 점검 대상 호스트를 한 줄에 하나씩 입력합니다. 예를 들어 `example.com` 또는 `*.example.com` 형식입니다. |
| `ACTIONS_CRYPTO_PASSWORD` | 수집 결과와 최종 ZIP을 보호할 암호입니다. 다운로드한 보고서를 열 때도 사용합니다. |
| `PASSIVE_REPORT_REVIEW_ORIGIN` | AI 검토를 선택할 때 필요한 비공개 실행부의 HTTPS 기본 주소입니다. |
| `PASSIVE_REPORT_REVIEW_TOKEN` | AI 검토 실행부와 공유하는 32자 이상 인증 토큰입니다. |

`full`은 공개 출처의 URL 수집, Katana 크롤링, JavaScript 정적 분석, HTTP 응답 확인, HTML 생성을 수행합니다. 작업은 최대 20개 러너에 분산합니다. HTTP 확인은 작업당 최대 초당 10회이며 Katana는 작업당 최대 초당 50회입니다. 대상별 합산 요청량을 고려해 실행 범위를 정하세요.

**기능별 패킷 분류**, **스크린샷**, **외부 자격증명 검증**은 기본 OFF입니다. **외부 자격증명 검증**을 켜려면 운영자 소유의 테스트 GitHub 토큰을 `QA_VERIFICATION_TOKEN`에도 등록합니다.

AI 검토는 URL 수·응답 상태·중복·누락 집계의 품질을 검토합니다. 실제 ChatGPT 구독 호출에는 로그인된 비공개 실행부가 필요합니다. [AI 실행부 설치와 연결 방법](docs/inline-ai-review.md)

필수 Secrets가 없으면 수집 시작 전에 실패하며 누락된 설정 이름을 표시합니다. AI 검토를 선택한 실행은 보고서의 검토 상태가 `completed`일 때 성공합니다. AI 결과를 받지 못한 경우 확보한 보고서를 아티팩트로 보관하고 실패를 표시합니다.

## 촬영이 끝나기 전에 보고서 열기

`full`에서 스크린샷을 선택하면 HTTP 확인이 끝난 뒤 **URL·HTTP 기본 보고서 발행** 작업이 별도로 시작됩니다. 이 작업의 요약에 있는 다운로드 링크 또는 실행의 **Artifacts → passive-recon-basic-report-secured-실행시도번호**에서 기본 HTML을 받으세요. 내부 ZIP은 최종 보고서와 같은 암호로 엽니다. 기본 HTML에는 발행 시점에 확인된 URL·호스트·HTTP 상태와 수집 출처가 들어 있습니다. 이후 **passive-recon-master-report-secured**에서 촬영 결과를 포함한 최종판을 받을 수 있습니다.

각 촬영 작업은 기존 10분 한도에서 일괄 촬영을 한 번 수행합니다. 진행 중에는 Actions 로그에 분당 한 번 배정 수, 성공·실패 기록, 결과 미확정 수와 마지막 집계 변경 시각이 표시됩니다. 일괄 촬영이 끝나면 작업별로 이미지와 집계를 `screenshot-checkpoint-00`부터 `screenshot-checkpoint-19`까지 암호화해 저장합니다. 최종 보고서는 작업별 최종 산출물을 우선 사용하고, 누락되거나 열리지 않으면 해당 작업의 중간 저장본을 확인합니다. 중간 저장본 업로드 전에 실행이 취소된 작업에는 복구할 자료가 없을 수 있습니다.

최종 집계를 먼저 검토하려면 작업 요약에서 **경량 최종 HTML**을 다운로드하세요. 아티팩트 이름은 `passive-recon-final-html-secured-실행시도번호`이며 원본 이미지와 진단 로그는 전체 보고서 ZIP에 들어 있습니다. 대용량 갤러리는 압축을 풀고 `screenshot_report/index.html`과 `images/` 폴더를 함께 보관하세요.

최종 HTML의 **수집 자료 → 스크린샷**에서 작업별 종료 상태·촬영률과 이전 실행의 집계를 확인할 수 있습니다. 일부 DB를 읽을 수 없더라도 나머지 작업에서 확인된 성공·실패 수를 표시합니다. DB가 있는 작업의 미기록 URL 수와 DB를 읽지 못한 작업의 배정 수를 따로 표시합니다. 시도 여부를 확인할 수 없는 URL은 실패 건수에 포함하지 않습니다. 이전 보고서의 대상 범위나 실행 옵션이 다르거나 구버전에 집계가 없으면 그 사유가 표시됩니다.

최종 HTML 발행 전에 실행이 종료됐더라도 URL과 HTTP 아티팩트가 모두 남아 있으면 **Actions → Recover Saved Basic Report**에서 원본 실행 URL 끝의 숫자 ID를 입력해 복구할 수 있습니다. 원본에 보관된 범위와 기록으로 암호화된 기본 HTML을 만들며, 실행 요약에 다운로드 링크가 표시됩니다. 복구본에는 원본 실행 번호·시각·종료 상태가 표시됩니다.

## 범위와 수집 출처 확인

`*.example.com`은 하위 호스트만 포함합니다. 최상위 `example.com`도 범위에 포함하려면 별도 줄에 명시해야 합니다. 수집 자료와 이전 이력을 보고서로 합칠 때도 같은 기준을 적용합니다.

보고서는 같은 URL이 여러 입력에 나타나면 수집 출처와 연결된 JavaScript 출처를 합칩니다. URL별 HTTP 상태는 기존과 같이 마지막 입력 기록을 사용합니다. 호스트 이름에 `gau`, `katana` 같은 문자열이 들어 있어도 수집 도구를 혼동하지 않습니다.

대시보드의 입력 행·고유 URL·중복 병합 건수는 보고서 워크시트 기준입니다. 수집 도구가 처음 반환한 원본 URL 건수와는 다를 수 있습니다.

`collect` 실행에서 HTTP 확인을 하지 않은 URL은 검사 실패와 구분해 표시합니다. 수집 전용 실행의 미확인 상태로 사이트의 현재 응답이나 장애 여부를 판단하지 마세요.

## URL 목록으로 수집 결과 검토하기

**URL 목록 → 수집 출처 비교**를 펼치면 선택한 파일 유형에서 각 출처가 기록한 URL 수, 그 출처에서만 보인 수, 다른 출처와 겹친 수를 확인할 수 있습니다. 한 URL이 두 출처에 기록되면 두 출처의 집계에 각각 포함됩니다.

목록의 **전체 출처**에서 수집 도구 하나, **출처 2개 이상**, 또는 **출처 미기록**을 선택할 수 있습니다. 검색어와 HTTP 상태를 함께 적용해 목록을 좁히고, 하단에서 페이지 번호를 입력해 원하는 위치로 이동합니다. **호스트·상태 요약 CSV**는 검색·필터를 통과한 모든 페이지의 URL 수를 호스트와 상태별로 집계합니다. CSV에는 URL 경로와 쿼리 값이 포함되지 않습니다.

## 비공개 사이트에서 실행별 HTML 열기

[보고서 보관함](https://passive-scan-report-archive.dhwns5285.chatgpt.site)에 로그인한 뒤 목록에서 실행을 선택하면 저장된 HTML이 브라우저에서 열립니다. 목록에는 보관이 끝난 보고서만 표시됩니다. 보관된 HTML은 Actions 아티팩트와 별도로 유지됩니다. HTML이 참조하는 별도 스크린샷 원본은 기존 전체 ZIP에서 볼 수 있습니다.

저장소의 Actions secret `REPORT_ARCHIVE_TOKEN`에 해당 비공개 사이트의 서비스 접근 토큰을 설정합니다. 주소는 업로더에 고정되어 있으며, 이후 `main`에서 생성되는 최종 HTML을 같은 실행의 번호와 시도로 보관합니다. 보관이 완료되면 작업 요약에 HTML 바로가기 링크가 표시됩니다. 토큰이 없거나 사이트 업로드에 실패해도 기존 Actions 아티팩트는 제공됩니다.

기존 보고서는 **Actions → Refresh Saved Report → Run workflow**에서 원본 실행 ID를 입력해 추가할 수 있습니다. 실행 #4의 원본 ID는 `48817860758`입니다. 갱신본은 원본 보고서 시각을 유지하고 갱신 실행 ID로 구분합니다. 원본 최종 ZIP이 남아 있어야 합니다. 최종 ZIP 없이 종료된 실행은 URL·HTTP 입력이 남아 있으면 **Recover Saved Basic Report**에서 복구해 보관할 수 있습니다. 실행 #3의 원본 ID는 `48797820672`이며, 보관함에 복구한 기본 보고서로 표시됩니다.

## 저장된 실행에 최신 보고서 화면 적용하기

GitHub의 **Actions → Refresh Saved Report**에서 원본 실행 URL 끝의 숫자 ID를 입력합니다. 완료되면 새 실행의 **Artifacts**에서 `passive-recon-refreshed-…`를 다운로드하세요. 바깥 ZIP을 풀고 원래 보고서 암호로 내부 ZIP을 열면 갱신된 HTML이 나옵니다.

원본 촬영 작업의 중간 저장본이 남아 있으면 `verify_checkpoints`를 선택해 원본 HTML의 작업별 집계와 대조할 수 있습니다. 갱신 작업의 요약에 일치·불일치·자료 누락 결과가 표시됩니다.

이 작업은 기존 암호 ZIP에 저장된 관측 기록을 사용합니다. 원본 실행의 최종 아티팩트가 보관 기간 안에 있어야 하고, `ACTIONS_CRYPTO_PASSWORD`가 원본 암호와 같아야 합니다. 별도 파일로 보관된 스크린샷을 함께 보려면 원본의 `screenshot_report` 폴더와 갱신된 HTML을 같은 위치에 두세요.

## 보고서 열기

Python 3.10 이상에서 실행합니다.

```bash
python -m pip install -r requirements-local.txt
python local_run.py capture.har --open
```

HAR 외에도 기존 Passive Scan HTML·XLSX·ZIP, 압축을 푼 보고서 폴더, `targets.txt`와 `results/`가 있는 작업 폴더를 입력할 수 있습니다. `--output`으로 결과 폴더를 지정할 수 있습니다. 기본값은 홈 디렉터리의 `PassiveScanReports`입니다.

## URL 목록의 취약점 점수

XLSX 보고서의 `확정 취약점` 시트에 직접 확인한 항목을 한 줄씩 입력한 뒤 `python local_run.py 보고서.xlsx --open`으로 해당 실행의 HTML을 생성합니다. 이전 XLSX에는 같은 이름의 시트를 추가할 수 있습니다. 첫 행의 열 이름과 순서는 아래와 같습니다.

| URL | 항목 ID | 취약점명 | 판정 | CVSS 버전 | CVSS 점수 | 판정 근거 |
|---|---|---|---|---|---|---|
| URL 목록에 기록된 주소 | 검토 기록 번호 | 확인한 문제의 제목 | 확정 | 3.0, 3.1 또는 4.0 | 0.0~10.0, 소수 첫째 자리까지 | 판단 근거 또는 증빙 문서의 식별자 |

URL 하나에 확정 항목이 여러 개면 각각 다른 항목 ID를 사용합니다. 최고 점수가 목록에 표시되고, 세부 근거는 해당 행에서 열 수 있습니다. 근거가 없거나 동일 URL·항목 ID의 기록이 서로 충돌하면 해당 항목은 점수 산정에서 제외됩니다.

## AI 검토

- **Halogen**이 같은 PC에서 실행 중이면 `python local_run.py capture.har --ai --open`으로 로컬 검토를 추가합니다. 기본 포트는 `8731`이며 `--port`로 바꿀 수 있습니다.
- **Codex CLI**에서 ChatGPT 계정으로 로그인한 뒤 `python candidate_review.py dashboard.html --list`로 후보 묶음을 확인합니다. `python candidate_review.py dashboard.html --group 2`처럼 묶음을 지정하면 검토 결과가 포함된 새 HTML을 만듭니다. 모델에는 규칙 유형과 HTTP 상태 집계만 전달합니다.
- **보고서에 질문**은 로컬 뷰어에서 답변에 필요한 집계를 ChatGPT에 전달합니다. [설치와 사용 방법](docs/report-chat.md)

## 로컬 모델로 보고서에 질문하기 (--local-llm)

로그인이나 외부 전송 없이, 같은 PC에서 실행 중인 OpenAI 호환 모델 서버(기본: Halogen `http://127.0.0.1:8731`)로 보고서에 질문합니다.

```bash
python report_chat.py 보고서.html --local-llm
```

| 단계 | 질문 예 | 모델에 전달되는 것 |
| --- | --- | --- |
| 지표 요약 | "전체 URL 수", "5xx 이전이랑 비교" | 검증된 집계 숫자만 (ChatGPT 경로와 동일) |
| 필터 목록 | "4xx 목록 보여줘", "admin.example.com 신규 URL" | 조건에 맞는 URL 표 조각 (최대 200행) |
| 본문 검색 | "결제 관련 메모가 있는 주소" | 키워드로 검색한 URL·상태 변경·검토 메모 행 (최대 40행) |

목록·본문 검색 질문에서는 보고서의 URL과 메모가 모델로 전달되므로 `--local-llm`을 명시적으로 켠 실행에서만 동작합니다. 서버 주소와 모델은 `LOCAL_LLM_BASE`, `LOCAL_LLM_MODEL` 환경변수로 바꿀 수 있으며, 루프백 주소만 허용합니다. 답변은 길이 상한과 근거 범위를 검증하며, 기록에 없는 내용(취약점 판정·재현 방법 등)은 요구해도 생성하지 않도록 지침을 제한합니다.

## 테스트

`Offline Report CI`는 `main` 업데이트와 Pull Request에서 자동으로 실행되며 수동 실행도 가능합니다. 예제 자료를 이용한 오프라인 회귀 테스트이며 `TARGET_DOMAINS`를 읽거나 정찰 워크플로를 시작하지 않습니다.

```bash
python -m pip install -r requirements-report-chat.txt
python -m unittest discover -s tests -v
```
