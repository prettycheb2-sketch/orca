"""각 AI를 같은 모양(ask(prompt) -> str)으로 부르는 어댑터."""
import asyncio
import os

import httpx

LITELLM = os.getenv("LITELLM_BASE_URL", "http://localhost:4000/v1")
LITELLM_KEY = os.getenv("LITELLM_MASTER_KEY", "")


async def ask_litellm(model: str, prompt: str, system: str | None = None, timeout: float = 600) -> str:
    """qwen / gemma / openclaw: LiteLLM 게이트웨이 경유."""
    messages = ([{"role": "system", "content": system}] if system else []) + [
        {"role": "user", "content": prompt}
    ]
    async with httpx.AsyncClient(timeout=timeout) as client:
        r = await client.post(
            f"{LITELLM}/chat/completions",
            headers={"Authorization": f"Bearer {LITELLM_KEY}"},
            json={"model": model, "messages": messages},
        )
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


async def _run_cli(args: list[str], prompt: str, timeout: float) -> str:
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(prompt.encode()), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError(f"{args[0]} timed out after {timeout}s")
    if proc.returncode != 0:
        raise RuntimeError(f"{args[0]} failed: {err.decode(errors='ignore')[:500]}")
    return out.decode()


async def ask_claude(prompt: str, timeout: float = 900) -> str:
    """Claude Code CLI 헤드리스 모드 (구독 사용)."""
    return await _run_cli([os.getenv("CLAUDE_CLI", "claude"), "-p"], prompt, timeout)


async def ask_gemini(prompt: str, timeout: float = 900) -> str:
    """Antigravity CLI (구독 로그인). agy는 stdin을 읽지 않으므로 `-p=<프롬프트>`로 넘긴다."""
    return await _run_cli([os.getenv("ANTIGRAVITY_CLI", "agy"), f"-p={prompt}"], "", timeout)


async def ask(member: str, prompt: str, system: str | None = None) -> str:
    if member in ("qwen", "gemma", "openclaw"):
        return await ask_litellm(member, prompt, system, timeout=1800 if member == "qwen" else 300)
    full = f"{system}\n\n{prompt}" if system else prompt
    if member == "claude":
        return await ask_claude(full)
    if member == "gemini":
        return await ask_gemini(full)
    raise ValueError(f"unknown member: {member}")


MEMBERS = ["qwen", "gemma", "claude", "gemini", "openclaw"]
