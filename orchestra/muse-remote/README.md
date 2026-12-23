# Muse 리모컨

PC의 Strata(Muse)를 폰, 맥, PC 브라우저에서 켜고 끄고 조절하는 작은 웹앱이에요. Python 표준 라이브러리만 써요.

- 켜기/끄기, 모델, 기억 길이, 그래픽 메모리 한도(`GLIMMER_VRAM_GIB`), 전력 한도, 안 쓸 때 메모리 비우기
- 창의성과 생각 길이는 `config.json`의 `sampling_supported`가 `true`일 때만 보여요. 생각 길이는 Strata의 `run-defaults.json`, 창의성은 `launch_dir`의 실행 설정에 저장돼요.

## 설치 (윈도우 PC)

1. 이 폴더를 `%LOCALAPPDATA%\MuseRemote`에 복사하고 `config.example.json`을 `config.json`으로 복사해 채워요.
   - `strata`: 실행 파일의 전체 경로
   - `models[].args`: `strata launch`에 넘길 모델 인자. `--family glimmer`를 빼면 이름이 같은 다른 큰 모델을 내려받을 수 있어요.
   - `models[].preset`: 기본 프리셋이 아닌 모델이 쓸 이름
   - `allowed_logins`: 접속을 허용할 Tailscale 계정
   - `preset`: 접속 키가 걸린 프리셋. 키 없이 열리면 앱이 바로 꺼요.
2. `pythonw muse_remote.py`를 로그인할 때 실행되게 등록해요.
3. `tailscale serve --bg --http=8090 http://127.0.0.1:8090`으로 내 기기에만 열어요. funnel은 쓰지 않아요.
4. 전력 한도는 `install\setup-gpu-limit.ps1`을 관리자 권한으로 한 번 실행해야 쓸 수 있어요. `-Remove`로 되돌려요.

다른 프로그램이 모델 id를 고정해서 쓰면 `run-defaults.json`의 `aliases`에 그 id를 넣어 두세요. 모델을 바꿔도 같은 id로 답해요.

## 보안

서버는 127.0.0.1에만 열려요. 다른 기기는 `tailscale serve`가 붙여 주는 계정 정보로 확인하고, 다른 계정과 다른 사이트에서 온 요청은 거절해요.
`config.json`과 `data/`는 git에 올리지 않아요.

테스트: `python3 test_muse_remote.py` (리눅스나 맥, 가짜 Strata 사용)
