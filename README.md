# Furry & Kemoket Event Monitor (Ticket Stub Edition)

국내 퍼리 행사 및 일본 케모켓(けもケット) 공식 공지를 매일 자동으로 확인하여, **새로운 공지나 변경 사항이 있을 때만** 행사별 개별 **티켓 스텁형 카드 이미지**로 디스코드 웹훅에 전송하는 GitHub Actions 자동화 프로젝트입니다.

## 주요 기능
- 매일 아침 08:10 KST 자동 실행 (`cron: "10 23 * * *"`)
- Gemini API + Google Search 그라운딩으로 최신 공식 공지 확인
- `state.json` 해시/이력 대조로 중복 알림 완벽 차단 (새 공지 없을 시 무음)
- 서로 다른 행사는 반드시 개별 메시지로 분리 전송
- 2x 슈퍼샘플링 Pillow 티켓 스텁 카드(D-Day 배지, 티켓 오픈 일시, 가격, 절취선) 생성
- `workflow_dispatch`의 `test_card` 옵션으로 API 소모 없이 카드 디자인 즉시 테스트 가능

## GitHub Secrets 설정
저장소 `Settings > Secrets and variables > Actions`에 아래 2개를 등록하세요.
- `GEMINI_API_KEY`: Google AI Studio API 키
- `DISCORD_WEBHOOK_URL`: 디스코드 채널 웹훅 URL

## 옵션 변경 (`.github/workflows/monitor.yml`)
- 카드 테마: `CARD_THEME: "dark"` 또는 `"light"`
- 모델 변경: `GEMINI_MODEL: "gemini-2.5-flash"`
- 실행 주기: `cron` 값을 변경 (예: 아침·저녁 2회 `"10 23,11 * * *"`)
