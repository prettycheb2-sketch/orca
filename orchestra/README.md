# Orchestra: 5개 AI 오케스트라 (Orca 포크 커스텀)

원본 Orca 코드는 건드리지 않고, 내 버전의 변경은 모두 이 `orchestra/` 폴더에 둔다. 그래서 원본 Orca가 업데이트되면 `upstream`을 받아 합치기만 하면 된다.

| 멤버 | 위치 | Orca 에이전트 | 연결 |
|---|---|---|---|
| Qwen 4 35B | 윈도우 PC, Strata | `qwen-code` | [agents/qwen-code-strata.env](agents/qwen-code-strata.env) → Strata의 OpenAI 호환 서버 |
| Gemma 4 | 맥 스튜디오 | `opencode` | [agents/opencode-gemma.json](agents/opencode-gemma.json) → LM Studio (포트 1234) |
| Claude | 맥 스튜디오 | `claude` | Claude Code 로그인 |
| Gemini | 맥 스튜디오 | `antigravity` | Antigravity 로그인 |
| OpenClaw (GPT 무료) | 맥 스튜디오 | `openclaw` | OpenClaw CLI |

어느 멤버를 어느 Orca 에이전트로 돌릴지는 Orca 설정 → Plugins → Orchestra에서 바꿀 수 있다.

## 폴더

```
orchestra/
  plugin/   Orca 플러그인: 사이드바 패널에서 작업을 넣으면 파이프라인대로 에이전트를 차례로 띄운다
  agents/   로컬 모델용 에이전트 설정 (Qwen→Strata, Gemma→LM Studio)
  server/   (선택) Orca 밖에서 HTTP로 부르는 지휘 서버: LiteLLM + FastAPI + 작업 큐
```

## 파이프라인

기본 모드의 분배 규칙: `simple` → Gemma, `research`·`writing` → Gemini(Antigravity), `coding` → Qwen 슬롯. Qwen 슬롯은 Orca 설정 → Plugins → Orchestra의 **Qwen coding slot on**을 켜기 전까지 꺼져 있고, 그동안 코딩은 **Coding fallback member**(기본 Claude)가 맡는다.

Gemma는 LM Studio에서 한 번에 한 요청만 받고 컨텍스트가 8192라, 긴 자료 수집은 Gemini나 Claude에 맡기는 편이 낫다. 텔레그램 봇과도 같이 쓰므로 Gemma 단계가 몰리면 기다린다.


`plugin/worker/pipelines.mjs`에서 고치거나 새로 추가한다.

| 모드 | 흐름 |
|---|---|
| conductor (기본) | Gemma 접수 → Gemini 해석·프롬프트화 → Claude 계획·분배(plan.json) → 작업별 담당 실행 → Claude 취합 |
| trio | Gemma 수집 → Gemini 제작 → Claude 검토 (Gemma가 실패하면 OpenClaw가 대신) |
| batch | Qwen 수집(느림, 야간용) → Gemini 제작 → Claude 검토 (Qwen이 실패하면 OpenClaw가 대신) |
| private 🔒 | Qwen 처리 → Gemma 정리 (로컬만, 외부로 안 나감) |
| local | Gemma 처리 → OpenClaw가 틀린 부분만 짧게 고침 |
| cross | Gemini·Gemma 동시 답변 → Claude 비교 |

OpenClaw는 GPT 무료 사용량으로 돌기 때문에 Qwen·Gemma를 보완하고 고치는 역할만 맡는다. 독립 답변이나 긴 작업에는 쓰지 않는다.

단계마다 에이전트는 `.orchestra/<실행ID>/<순번>-<멤버>-<역할>.md`에 결과를 저장하고, 다음 단계는 그 파일을 읽는다. 파일이 생기고 에이전트가 쉬는 상태가 되면 다음 단계로 넘어간다.

## 설치 (맥 스튜디오)

1. 윈도우 PC: Strata 서버를 Tailscale로 맥 스튜디오에 열기 ([server/docs](server/docs/setup-phase0.md) 2번).
2. 맥 스튜디오: Qwen Code, OpenCode, Claude Code, Antigravity, OpenClaw CLI 설치 후 각자 로그인.
3. `agents/qwen-code-strata.env` → `~/.qwen/.env`, `agents/opencode-gemma.json` → `~/.config/opencode/opencode.json` (모델 이름은 실제 값으로).
4. Orca 설정 → Plugins → **Turn on plugins** → **Development folders…** → `orchestra/plugin` 추가 → 검토 후 켜기.
   터미널에서는 `orca plugin dev load orchestra/plugin` (승인 지문이 나오면 `--approve <지문>`로 다시 실행).
5. 작업공간을 하나 열고 오른쪽 사이드바의 **Orchestra** 패널에서 작업 입력 → 모드 선택 → 시작.

## 안전장치 (Guard)

Orca가 띄우는 모든 에이전트(Claude, Antigravity, OpenCode/Gemma, OpenClaw, Qwen Code)를 맥의 `sandbox-exec`로 감싸서 실행한다. 프로필은 `~/.orchestra-guard/agent.sb`에 자동으로 만들어진다.

- **막는 것**: 메시지·메일·키체인·비밀번호 관리자·SSH 키 폴더, 이름에 가족관계·주민등록·등본·여권·통장·비밀번호·password·`.env`가 들어간 파일, 메시지·메일·카카오톡·텔레그램 앱으로 보내는 AppleEvent.
- **Claude Code는 한 번 더**: 도구 호출마다 위 경로와 메시지 보내기·비밀번호 조회 명령을 검사해 거부한다.
- **문서·데스크탑·다운로드·iCloud Drive·사진 폴더 전체**도 기본으로 막는다. 학술 파일은 `~/orchestra-workspace/자료`로 옮겨서 쓴다.
- **허용하는 것**: 작업공간의 `자료`·`결과`, 봇 코드 등 업무 파일은 자동으로 고칠 수 있다. 도구가 꼭 읽어야 하는 비밀 파일은 설정의 *Secret files your tools may read*에 적는다(기본은 비어 있음. 모든 에이전트가 읽을 수 있으니 날씨·장소 키처럼 위험이 낮은 키 파일만, 봇 토큰은 절대 넣지 않는다).
- 목록은 Orca 설정 → Plugins → Orchestra에서 바꾼다.

## 브라우저 (ego)

맥 스튜디오에 [ego(lite)](https://lite.ego.app/)를 설치하고 ego-browser 스킬을 Claude Code·Antigravity 스킬 폴더에 넣으면, 파이프라인 안의 에이전트가 각자 격리된 Space에서 로그인된 브라우저를 쓴다. 결제·삭제·외부 발송은 에이전트가 사람에게 묻도록 둔다.

## 아이폰

Orca 모바일 앱을 맥 스튜디오의 Orca와 페어링하면, 에이전트가 사람 확인을 기다릴 때 알림이 오고 답할 수 있다.

## 원본 Orca 업데이트 받기

```bash
git remote add upstream https://github.com/stablyai/orca.git   # 한 번만
git fetch upstream main && git merge upstream/main
```
