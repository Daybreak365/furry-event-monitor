# Furry & Kemoket Event Monitor

매일 **한국 시간 08:10**에 국내 퍼리 행사와 일본 케모켓 공식 공지를 검색합니다. 새 공지가 있으면 디스코드로 행사별 티켓 카드를 보내고, 비교용 행사 정보와 전송 성공 이력을 `state.json`에 따로 기록합니다. 일정은 GitHub Actions의 실행 대기 시간에 따라 조금 늦어질 수 있습니다.

[Vertex AI에서 Gemini 3.5 Flash-Lite](https://docs.cloud.google.com/gemini/platform/models/gemini/3-5-flash-lite)와 [Google 검색](https://docs.cloud.google.com/gemini/platform/models/tools/grounding/grounding-with-google-search)을 사용합니다. 모델은 `gemini-3.5-flash-lite`, 위치는 `global`입니다. GitHub Actions는 매번 Google Cloud에 단기 인증합니다. 서비스 계정 키 파일과 AI Studio API 키는 필요하지 않습니다.

## 행사 정보 수집 테스트

1. [행사 모니터 Actions](https://github.com/Daybreak365/furry-event-monitor/actions/workflows/monitor.yml)에서 **Run workflow**를 엽니다.
2. `main`에서 **행사 정보 수집 테스트**(`collect_only`, 세 번째 항목)만 체크하고 실행합니다.
3. 새 실행을 열고 **Summary**에서 국내 행사와 케모켓의 수집 건수, 행사명, 일시·장소, 예매 일정, 입장료, 출처와 검색어를 확인합니다. 실행 로그에서는 `Collect current events without sending`을 펼치세요.

기존 공지를 포함해 진행 중이거나 예정된 행사를 검색합니다. 예매 공지가 없어도 개최가 확인되면 수집 대상입니다. `state.json`을 읽거나 쓰지 않으며 디스코드에는 전송하지 않습니다. 수집 결과와 검색어는 공개 저장소의 실행 요약에 표시됩니다. 검색 결과에 누락이나 오류가 있을 수 있으므로 링크로 확인하세요. 검색에 실패한 경우와 정상 검색 후 0건인 경우를 구분해 표시합니다.

실제 수집한 카드도 확인하려면 네 번째 항목 **`send_preview`만** 선택하세요. 하울수프·퍼리조아·신춘 케모켓 중 수집된 행사를 한 장씩 최대 3장까지 기존 디스코드 채널에 보냅니다. 제목에 [테스트]를 붙이며 디스코드 응답에서 메시지 ID와 이미지 첨부를 확인합니다. 이력은 읽거나 바꾸지 않습니다. 다시 실행하면 다시 전송됩니다.

## 수집 및 알림 기준

- 하울수프, 퍼리조아, 퍼:레이드, FURST CLASS, 기타 국내 행사, 2027년 1월 신춘 케모켓을 개별 검색합니다. 한 번의 실행에서 테스트와 일반 알림 모두 같은 수집 절차를 사용합니다.
- 미리 지정한 주최 측·행사장 페이지를 직접 읽습니다. 퍼리조아, 하울수프 27, 신춘 케모켓의 공식 페이지에 일정이 명시되어 있으면 검색에서 빠져도 목록에 포함합니다. 직접 조회 실패 시 검색으로 보완하며 사이트 개편에 따라 추출 코드나 주소를 갱신해야 할 수 있습니다.
- 유효한 개최일과 출처가 있어야 목록에 포함합니다. 한국 시간 기준 종료일이 지난 행사는 코드에서 제외합니다. 여러 날 열리는 행사는 마지막 날까지 유지합니다. 날짜나 출처가 누락된 응답은 오류로 표시하고 다른 행사 처리는 계속합니다.
- 첫 관측에서 일반 개최 정보만 있으면 비교 기준으로 저장합니다. 구체적인 예매일, 직접 예매 링크 또는 게시일이 있는 판매·입장·퍼슈트·일정 변경 공지가 있으면 첫 관측에도 알립니다.
- 이후에는 회차별로 일시·장소, 예매일·시각, 가격, 예매 링크와 공지 종류별 최신 게시일을 비교합니다. 설명 문구만 바뀌거나 값이 일시적으로 사라지면 알리지 않습니다. 같은 날 같은 유형의 공지에서 설명만 달라지면 감지하지 못할 수 있습니다.
- 전송 실패 시 해당 행사의 비교값은 갱신하지 않습니다. 다음 실행에서 다시 확인합니다. `history`와 `sent_hashes`는 최근 전송 이력이며, 변경 판정에는 `snapshots`를 씁니다.

## 처음 한 번만 설정하기

### 1. Google Cloud에서 봇에 권한 주기

[저장소를 Cloud Shell에서 열기](https://shell.cloud.google.com/cloudshell/editor?cloudshell_git_repo=https://github.com/Daybreak365/furry-event-monitor.git&cloudshell_git_branch=main&cloudshell_open_in_editor=setup-vertex.sh)

해당 프로젝트의 API, IAM 역할과 정책, Workload Identity Pool을 관리할 수 있는 Google 계정으로 로그인하세요. [설정 스크립트](setup-vertex.sh)를 확인한 후 저장소 폴더의 터미널에서 아래 명령을 실행하세요. `PROJECT_ID`는 [프로젝트 목록](https://console.cloud.google.com/cloud-resource-manager)에서 월 크레딧이 적용된 결제 계정에 연결된 프로젝트의 **문자열 ID**로 바꿉니다.

```bash
bash setup-vertex.sh PROJECT_ID
```

Google Cloud 권한 요청이 나오면 계정과 대상 프로젝트를 확인하세요. 스크립트는 결제 연결을 확인하고 관련 API를 활성화합니다. 기존 결제 수단이나 선불 잔액은 변경하지 않습니다. 마지막에 `{"project_id":"…","provider":"…"}` 한 줄이 나오면 중괄호까지 복사하세요. 이 값은 프로젝트와 인증 공급자의 식별 정보입니다.

### 2. GitHub에 설정 한 줄 저장하기

[새 저장소 시크릿 추가](https://github.com/Daybreak365/furry-event-monitor/settings/secrets/actions/new)에서 다음 값을 입력하고 **Add secret**을 누릅니다. 이미 같은 이름이 있으면 [기존 시크릿](https://github.com/Daybreak365/furry-event-monitor/settings/secrets/actions)을 수정하세요.

| Name | Secret |
| --- | --- |
| `VERTEX_CONFIG` | 위에서 복사한 JSON 한 줄 전체 |
| `DISCORD_WEBHOOK_URL` | 기존 값을 유지합니다. 처음 설치하는 경우에만 웹훅 URL을 저장하세요. |

이 워크플로에서는 이전 `GEMINI_API_KEY`를 읽지 않습니다. 다른 곳에서 사용하는 키를 삭제할 필요가 없습니다.

### 3. 전송 없이 실제 검색 확인하기

[Actions에서 행사 모니터 열기](https://github.com/Daybreak365/furry-event-monitor/actions/workflows/monitor.yml) → **Run workflow** → **main**에서 두 번째 옵션인 `dry_run`만 선택하세요. 새 권한 적용에 약 5분이 걸릴 수 있습니다.

`check-events` → `Verify Vertex AI search without sending`에서 여섯 검색 대상에 모두 **Google 검색 확인**이 나오면 연결된 것입니다. 이후에는 예약 실행을 기다리거나, 네 옵션을 모두 해제하고 수동 실행할 수 있습니다. 처음 실행하면 기존 공지 중 전송 이력에 없는 내용이 게시될 수 있습니다.

| 실행 모드 | 실제 Vertex AI 사용 | 디스코드 전송 | 상태 파일 변경 |
| --- | --- | --- | --- |
| `collect_only`만 선택 | 예, 기존 공지 포함 | 없음 | 없음 |
| `send_preview`만 선택 | 예 | 실제 행사 테스트 최대 3장 | 없음 |
| `dry_run`만 선택 | 예 | 없음 | 없음 |
| `test_card`만 선택 | 없음 | 샘플 2장 | 없음 |
| 모두 해제 또는 매일 자동 실행 | 예 | 새 공지별 1장 | 비교 기준 및 발송 성공 이력 |

## 요금과 권한

- 모델과 검색 사용량은 [Google Cloud 요금](https://cloud.google.com/model-garden/pricing)이 적용됩니다. 일반 실행과 `collect_only`, `dry_run`, `send_preview`는 각각 기본 6회 모델을 호출합니다. 각 호출의 검색어 개수는 달라질 수 있습니다. [개발자 크레딧](https://me.developers.google.com/benefits)이 연결된 결제 계정을 확인하세요. 다른 서비스가 사용한 금액도 고려해야 합니다. 남은 크레딧을 초과하거나 적용 대상에서 제외된 사용료는 별도로 청구될 수 있습니다.
- [예산 알림](https://console.cloud.google.com/billing/budgets)은 지출을 자동으로 중단하지 않습니다. 실행을 중단하려면 Actions에서 이 워크플로의 **Disable workflow**를 선택하세요.
- [Workload Identity Federation](https://github.com/google-github-actions/auth#preferred-direct-workload-identity-federation)으로 이 저장소의 소유자 ID, 저장소 ID, `main` 브랜치, `.github/workflows/monitor.yml`, 예약·수동 실행을 확인합니다. 전용 역할 `furryEventPredict`에 모델 호출과 서비스 사용 권한(`aiplatform.endpoints.predict`, `serviceusage.services.use`)만 부여합니다. 다른 저장소에서 사용하려면 설정 스크립트와 워크플로의 신뢰 조건을 먼저 검토하세요.

## 오류 확인

- 인증 실패 시 `VERTEX_CONFIG` 값이 한 줄 전체인지, 등록 위치가 **Repository secrets**인지, 실행 브랜치가 `main`인지 확인하세요.
- 403이면 설정한 프로젝트에서 Vertex AI API와 결제 계정이 활성화됐는지, 위 역할이 연결됐는지 확인하세요. 404이면 모델과 위치를, 429이면 호출 한도와 용량을 확인하세요.
- 검색 근거가 없거나 응답이 비어 있거나 카드 전송이 실패하면 실행도 실패합니다. 한쪽 조회가 실패해도 다른 쪽에서 성공한 전송 이력은 커밋합니다. 상태 커밋이 실패하면 재실행 전 디스코드와 `state.json`을 대조하세요.

## 로컬 확인

Python 3.12에서 아래 테스트는 외부 API와 웹훅을 모의 처리합니다. 카드 이미지 확인에는 한글 폰트가 필요합니다. Ubuntu에서는 `fonts-noto-cjk`를 설치하세요.

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python monitor.py --save-sample samples
```

실제 검색 테스트는 `gcloud auth application-default login`으로 로그인한 다음 `GOOGLE_CLOUD_PROJECT` 환경 변수를 지정하고 `python monitor.py --collect-only`(행사 현황) 또는 `python monitor.py --dry-run`(새 공지)으로 실행합니다. 카드 테마는 `CARD_THEME` 환경 변수로 `dark` 또는 `light`를 선택할 수 있습니다.
