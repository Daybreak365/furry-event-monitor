# Furry & Kemoket Event Monitor

매일 **한국 시간 08:10**에 국내 퍼리 행사와 일본 케모켓 공식 공지를 검색합니다. 새 공지가 있으면 디스코드로 행사별 티켓 카드를 보내고, 비교용 행사 정보와 전송 성공 이력을 `state.json`에 따로 기록합니다. 일정은 GitHub Actions의 실행 대기 시간에 따라 조금 늦어질 수 있습니다.

[Vertex AI에서 Gemini 3.5 Flash-Lite](https://docs.cloud.google.com/gemini/platform/models/gemini/3-5-flash-lite)와 [Google 검색](https://docs.cloud.google.com/gemini/platform/models/tools/grounding/grounding-with-google-search)을 사용합니다. 모델은 `gemini-3.5-flash-lite`, 위치는 `global`입니다. GitHub Actions는 매번 Google Cloud에 단기 인증합니다. 서비스 계정 키 파일과 AI Studio API 키는 필요하지 않습니다.

## 행사 정보 수집 테스트

1. [행사 모니터 Actions](https://github.com/Daybreak365/furry-event-monitor/actions/workflows/monitor.yml)에서 **Run workflow**를 엽니다.
2. `main`에서 **행사 정보 수집 테스트**(`collect_only`, 세 번째 항목)만 체크하고 실행합니다.
3. 새 실행을 열고 **Summary**에서 국내 행사와 케모켓의 수집 건수, 행사명, 일시·장소, 예매 일정, 입장료, 출처와 검색어를 확인합니다. 실행 로그에서는 `Collect current events without sending`을 펼치세요.

기존 공지를 포함해 진행 중이거나 예정된 행사를 검색합니다. 예매 공지가 없어도 개최가 확인되면 수집 대상입니다. `state.json`을 읽거나 쓰지 않으며 디스코드에는 전송하지 않습니다. 수집 결과와 검색어는 공개 저장소의 실행 요약에 표시됩니다. 검색 결과에 누락이나 오류가 있을 수 있으므로 링크로 확인하세요. 검색에 실패한 경우와 정상 검색 후 0건인 경우를 구분해 표시합니다.

실제 수집한 카드는 **`send_preview`**로 확인하세요. 굿즈, 부스 배치도, 참가·기타 안내, 행사 기본 정보 중 자료가 있는 유형을 한 장씩 최대 4장까지 디스코드에 보냅니다. [테스트] 표시를 붙이고 디스코드 응답에서 메시지 ID와 첨부 파일을 확인합니다. 전송 이력을 읽거나 바꾸지 않아 다음 정식 알림에서 같은 공지가 다시 나올 수 있습니다.

**`merch_demo`**를 함께 선택하면 이번 회차 굿즈가 없을 때만 지난 케모켓 공식 앤솔러지 표지로 예시를 보냅니다. 카드에 과거 자료라고 명시합니다. 정식 실행에는 포함하지 않습니다.

## 국내 신규 행사 찾기

- 대한민국 전역의 퍼리 컨벤션, 퍼슈트 축제, 퍼리 온리전을 한글·영문으로 검색합니다. 전국 검색에 더해 영남, 호남·제주, 충청, 수도권·강원 순으로 한 권역씩 돌아가며 집중 검색을 요청합니다. 해외 행사는 기존 2027년 1월 신춘 케모켓만 유지합니다.
- 참가자와 부스 작가의 공개 글도 발견 단서로 사용합니다. 국내 신규 행사는 개최일, 행사 분류와 주최 측·행사장·판매처 출처가 검색 근거와 맞으면 예매 전에도 첫 발견 알림을 보냅니다. 검색 결과가 잘못되거나 누락될 수 있습니다.
- 날짜가 없거나 출처를 확인하기 어려운 단체와 행사는 Actions 요약의 후보 목록에 남깁니다. 정식 실행에서는 이름과 재검색 종료일만 `domestic_watch`에 보관합니다. 후보는 60일, 확인된 행사는 종료일까지 다시 찾아봅니다. 최대 60개를 보관하고 한 번에 15개씩 순환합니다. 수집 테스트는 저장된 목록을 읽거나 쓰지 않습니다.

## XFlux 추가 수집 (선택)

[GitHub 저장소 시크릿](https://github.com/Daybreak365/furry-event-monitor/settings/secrets/actions/new)에 `XFLUX_API_KEY`를 추가합니다. 키는 X 전용 작업에서만 읽습니다. 카드 등록, X 계정 쿠키와 유료 웹훅은 필요 없습니다. [무료 계정 한도](https://www.xfluxapi.com/docs/limits)에 맞춰 시간대마다 아래 목록을 조회합니다.

| 한국 시간 | 공식 계정 타임라인 | 공개 글 키워드 검색 | 행사 분석과 디스코드 |
| --- | --- | --- | --- |
| 02:10 | 5곳 | 신춘 케모켓 | 없음 |
| 08:10 | 5곳 | 국내 지정 행사 | 기존 일일 수집 및 새 공지 전송 |
| 14:10 | 5곳 | 국내 신규 행사 | 없음 |
| 20:10 | 5곳 | 국내 지정 행사 | 없음 |

- 하울수프, 퍼리조아, 퍼:레이드, FURST CLASS, 케모켓을 각각 최대 10건씩 조회하고, 키워드는 한 번에 최대 20건 검색합니다. 분당 3회 제한에 맞춰 3건 뒤 61초 쉽니다. 예약분은 31일에 744회, 키워드 검색 결과 최대 2,480건입니다. 검색 오류 500·502·504는 61초 뒤 단일 검색어로 최대 10건을 한 번만 재시도합니다. 한도 소진 시에는 재시도하지 않습니다. 수동 실행과 재시도 사용량은 별도입니다.
- 예약 수집은 공개 게시물 ID와 조회 시각만 Actions 캐시에 넣습니다. 최근 36시간 이내 시간대별 최신 목록을 합치며 오전 분석에는 출처별 최근 ID 최대 20개(국내 지정 행사 키워드는 두 차례 합계 40개)를 사용합니다. 미러의 원문 URL·게시자와 기존 공식 계정 목록을 대조합니다. 최근 참가자 글은 계정 멘션과 링크를 제외한 짧은 발췌만 검색 단서로 사용합니다. 단서만으로 판매 일정이나 개최를 확정하지 않습니다.
- 수동 실행에서 **`test_x`만 체크**하면 하울수프 타임라인과 국내 키워드 검색을 한 번씩 조회하고 원문 및 공식 계정 확인 건수를 표시합니다. `main`의 `xflux.py` 변경 시에도 이 연결 테스트를 실행합니다. 키, 원문 및 API 응답은 출력하지 않습니다. 테스트에서는 Vertex AI·디스코드를 호출하지 않으며 이력과 예약 캐시를 변경하지 않습니다.
- 수집 테스트·수동 일반 실행은 5개 계정과 국내 키워드를 한 번 조회합니다. XFlux 오류나 키 미등록 시 기존 공식 페이지와 Google 검색을 계속 사용합니다. 검색 한도, 미러 장애, 캐시 만료나 글이 몰리는 시간대에는 누락이 생길 수 있습니다.

## X 게시물과 예매 정보

- [FxTwitter의 공개 게시물 조회 기능](https://docs.fxembed.com/api/twitter/operations/2statusid/)으로 검색 결과와 지정된 공식 페이지 등에서 확인한 X 게시물 주소의 작성자·번호·첨부 사진을 확인합니다. X 로그인 정보와 유료 X API 키는 필요 없습니다. FxTwitter는 게시물 확인용이며 키워드 검색은 XFlux가 맡습니다. 검색에 잡히지 않은 글이나 미러 장애로 읽지 못한 글은 놓칠 수 있습니다.
- 하울수프 27은 [주최 측의 티켓 공지](https://x.com/HowlSoup/status/2125152441775612381) 사진에서 사람이 확인한 기본 입장료·시간·판매 일정을 `kr_source.py`에 반영했습니다. 이 회차의 배송·입장 특전·특별 굿즈 공지 주소도 초기 자료로 넣었습니다. 다른 회차에는 이 자료를 적용하지 않습니다.
- 예매일이 빠져 있고 행사와 맞는 주최 측 X 판매 공지에 이미지가 있으면 Vertex AI에 판독을 요청합니다. 일반 참가자가 게시한 정보는 확정 일정으로 바로 보내지 않습니다.

## 공지 카드와 사진

- A안 티켓 디자인으로 국내 행사는 하늘색, 케모켓은 주황색으로 구분합니다. 일반 티켓에는 개최일과 입장료를 표시하고 다른 카드에는 공지 제목과 해당 공지에 필요한 정보를 표시합니다.
- 주최 측 공식 굿즈와 판매가, 부스 배치도와 서클 목록, 입장·퍼슈트 안내, 모집·자원봉사, 프로그램, 변경·취소, 교통·안전 등 기타 공식 공지를 검색합니다. 개인 부스 홍보, 다른 회차의 자료와 상시 FAQ는 제외합니다.
- 모바일에서 가로로 긴 카드가 잘리지 않도록 첫 메시지에는 공지 본문과 링크, 카드 한 장만 보냅니다. 공식 포스터·배치도·굿즈 사진이 있으면 바로 다음 메시지에 원본만 모아 보냅니다(최대 3장, 합계 7.5 MB). 원본 메시지의 푸시·데스크톱 알림은 끕니다.
- 굿즈 사진이 있으면 Vertex AI로 상품 위치를 찾고 원본에서 최대 3개를 잘라 카드 안에 상품명과 함께 표시합니다. 분리하기 어려운 경우 목록과 확인 가능한 원본을 보냅니다. 긴 목록은 원문 링크에서 확인하세요.
- 지정된 사이트와 공식 계정의 공개 게시물에서 이미지를 확인합니다. 검색에 잡히지 않는 게시물은 놓칠 수 있고, 로그인이나 동적 로딩이 필요한 X 게시물, 지원하지 않는 출처, 크기 제한 등으로 이미지를 확인하지 못하면 원문 링크만 카드와 함께 보냅니다.

## 수집 및 알림 기준

- 하울수프, 퍼리조아, 퍼:레이드, FURST CLASS, 기타 국내 행사, 2027년 1월 신춘 케모켓을 개별 검색합니다. 한 번의 실행에서 테스트와 일반 알림 모두 같은 수집 절차를 사용합니다.
- 미리 지정한 주최 측·행사장 페이지를 직접 읽습니다. 퍼리조아, 하울수프 27, 신춘 케모켓의 공식 페이지에 일정이 명시되어 있으면 검색에서 빠져도 목록에 포함합니다. 직접 조회 실패 시 검색으로 보완하며 사이트 개편에 따라 추출 코드나 주소를 갱신해야 할 수 있습니다.
- 유효한 개최일과 출처가 있어야 목록에 포함합니다. 한국 시간 기준 종료일이 지난 행사는 코드에서 제외합니다. 여러 날 열리는 행사는 마지막 날까지 유지합니다. 날짜나 출처가 누락된 응답은 오류로 표시하고 다른 행사 처리는 계속합니다.
- 기존 지정 행사는 일반 개최 정보만 있으면 첫 관측에서 비교 기준으로 저장합니다. 예매일, 직접 예매 링크, 공식 공지는 처음 발견했을 때도 알립니다. 이후 회차별 `snapshots`로 일시·장소, 예매일·시각, 가격과 예매 링크 등을 비교합니다.
- 개별 공지는 행사 회차, 공지 종류와 원문 주소를 바탕으로 `notice_ids`에 기록합니다. 같은 날 같은 종류의 글도 고유 주소가 다르면 각각 알립니다. 한 게시글 안에서만 이뤄진 수정은 감지하지 못할 수 있습니다.
- 디스코드에서 카드 전송이 확인된 건만 기록하고 실패한 카드는 다음 수집 때 다시 시도합니다. 원본 메시지만 실패하면 로그에 남기고, 이미 도착한 카드는 다시 보내지 않습니다. `history`와 `sent_hashes`에는 최근 전송한 50건을 남깁니다.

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

`check-events` → `Verify Vertex AI search without sending`에서 여섯 검색 대상에 모두 **Google 검색 확인**이 나오면 연결된 것입니다. 이후에는 예약 실행을 기다리거나, 모든 옵션을 해제하고 수동 실행할 수 있습니다. 처음 실행하면 기존 공지 중 전송 이력에 없는 내용이 게시될 수 있습니다.

| 실행 모드 | 실제 Vertex AI 사용 | 디스코드 전송 | 상태 파일 변경 |
| --- | --- | --- | --- |
| `collect_only`만 선택 | 예, 기존 공지 포함 | 없음 | 없음 |
| `send_preview`만 선택 | 예 | 실제 행사 테스트 최대 4장 | 없음 |
| `send_preview`와 `merch_demo` 선택 | 예 | 과거 굿즈 예시 대체 가능, 최대 4장 | 없음 |
| `dry_run`만 선택 | 예 | 없음 | 없음 |
| `test_card`만 선택 | 없음 | 샘플 2장 | 없음 |
| `test_x`만 선택 | 없음 | 없음 | 없음 |
| 모두 해제 또는 매일 08:10 자동 실행 | 예 | 새 공지별 1장 | 비교 기준 및 발송 성공 이력 |

## 요금과 권한

- 모델과 검색 사용량은 [Google Cloud 요금](https://cloud.google.com/model-garden/pricing)이 적용됩니다. 일반 실행과 `collect_only`, `dry_run`, `send_preview`는 각각 기본 6회 모델을 호출합니다. 각 호출의 검색어 개수는 달라질 수 있습니다. 국내 탐색에서 전국 단위 검색어가 확인되지 않으면 단체명이나 특정 지역을 주지 않고 전국 검색을 1회 추가합니다. 누락된 예매 시작일을 확인하기 위한 X 이미지 판독은 실행당 최대 1회 추가됩니다. 전송할 실제 굿즈 공지에 원본 사진이 있는 경우 그 공지당 이미지 분석 1회가 추가됩니다. [개발자 크레딧](https://me.developers.google.com/benefits)이 연결된 결제 계정을 확인하세요. 다른 서비스가 사용한 금액도 고려해야 합니다. 남은 크레딧을 초과하거나 적용 대상에서 제외된 사용료는 별도로 청구될 수 있습니다.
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
