# AI Orchestra

맥 스튜디오를 중심으로 5개 AI(Qwen·Gemma·Claude·Gemini·OpenClaw)가 협업하는 개인용 지휘 서버.

| 멤버 | 위치 | 연결 |
|---|---|---|
| qwen | 윈도우 데스크탑, Strata | LiteLLM → Strata OpenAI 호환 서버 (Tailscale 경유) |
| gemma | 맥 스튜디오 | LiteLLM → Ollama |
| openclaw | 맥 스튜디오 | LiteLLM → OpenClaw 게이트웨이 `/v1/chat/completions` |
| claude | 맥 스튜디오 | `claude -p` (Claude Code CLI) |
| gemini | 맥 스튜디오 | Antigravity CLI |

브라우저 작업은 맥 스튜디오의 [ego(lite)](https://lite.ego.app/)로 한다 (4단계).

## 구조

```
conductor/   지휘 서버 (FastAPI)
  adapters.py   멤버별 호출
  pipelines.py  auto 라우팅, trio(수집→제작→검토), 교차 검증, 개인정보 로컬 처리
  store.py      작업 큐·기록 (SQLite)
litellm/     로컬 모델 + OpenClaw를 하나의 API로 묶는 설정
scripts/     연결 점검
docs/        단계별 설치 안내
```

## 빠른 시작 (맥 스튜디오)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # 값 채우기
python scripts/check_endpoints.py
litellm --config litellm/config.yaml --port 4000 &
uvicorn conductor.main:app --host 0.0.0.0 --port 8765
```

작업 넣기:

```bash
curl -X POST http://mac-studio:8765/tasks \
  -H "Authorization: Bearer $CONDUCTOR_TOKEN" -H 'content-type: application/json' \
  -d '{"prompt":"다음 주 일정 정리해줘","kind":"auto"}'
```

`kind`: `auto`(Gemma가 분류) · `quick` · `private`(로컬만) · `trio` · `batch`(Qwen이 수집, 야간용) · `cross` · `browser`

설치 순서는 [docs/setup-phase0.md](docs/setup-phase0.md).
