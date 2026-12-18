# 0단계: 기기 연결과 멤버 응답 확인

목표: 맥 스튜디오에서 `python scripts/check_endpoints.py`를 돌렸을 때 5개 모두 OK.

## 1. Tailscale (4개 기기 전부)
1. 맥 스튜디오, 맥북, 윈도우 데스크탑, 아이폰에 Tailscale 설치 후 같은 계정으로 로그인.
2. 관리 화면에서 MagicDNS를 켜면 `mac-studio`, `desktop-l63eutm` 같은 이름으로 접속 가능.

## 2. 윈도우: Strata를 맥 스튜디오에 열기
Strata 서버는 기본적으로 이 PC에서 오는 접속만 받는다. 설정을 바꾸지 말고 Tailscale로만 내보낸다.
1. PowerShell에서 `strata connect` 실행 → 서버 주소(포트)와 모델 이름 확인.
2. 포트가 8000이라면:
   ```powershell
   tailscale serve --bg --tcp 8000 tcp://127.0.0.1:8000
   ```
   이러면 Tailscale 사설망 안의 기기만 접속할 수 있다.
3. 맥 스튜디오 `.env`의 `STRATA_BASE_URL`과 `litellm/config.yaml`의 qwen 모델 이름을 맞춘다.
4. Qwen은 SSD 오프로딩이라 느리다. 지휘 서버는 qwen을 `private`, `batch` 작업에만 쓴다.

## 3. 맥 스튜디오: Gemma 4
Ollama 기준: `ollama pull <gemma4 태그>` 후 `ollama list`의 이름을 config에 넣는다. 지휘 서버와 같은 기기라 외부에 열 필요 없음.

## 4. 맥 스튜디오: OpenClaw 게이트웨이
OpenClaw 설정에 추가:
```json5
{ gateway: { http: { endpoints: { chatCompletions: { enabled: true } } } } }
```
게이트웨이 토큰은 관리자 권한과 같으니 `.env`에만 두고 공유하지 않는다. 포트는 게이트웨이 포트와 같다.

## 5. 맥 스튜디오: Claude Code, Antigravity CLI
- `claude` 로그인 후 `echo hi | claude -p` 응답 확인.
- Antigravity CLI 설치 후 비대화형 실행 옵션을 `--help`로 확인해 `conductor/adapters.py`의 `ask_gemini` 인자를 맞춘다.

## 6. 점검
```bash
python scripts/check_endpoints.py
```
