"""0단계 점검: 맥 스튜디오에서 실행해 각 AI가 응답하는지 확인한다.
python scripts/check_endpoints.py
"""
import asyncio
import os
import shutil
import sys
import time

import httpx
from dotenv import load_dotenv

load_dotenv()

HTTP = {
    "qwen (Strata)": (os.getenv("STRATA_BASE_URL"), os.getenv("STRATA_API_KEY", "x")),
    "gemma (LM Studio)": (os.getenv("GEMMA_BASE_URL"), "lm-studio"),
    "openclaw": (os.getenv("OPENCLAW_BASE_URL"), os.getenv("OPENCLAW_TOKEN", "")),
}
CLI = {"claude": os.getenv("CLAUDE_CLI", "claude"), "gemini (Antigravity)": os.getenv("ANTIGRAVITY_CLI", "agy")}


async def check_http(name, base, key):
    if not base:
        return name, "SKIP", "주소 미설정"
    t = time.time()
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"})
        ids = [m.get("id") for m in r.json().get("data", [])][:5] if r.status_code == 200 else []
        return name, "OK" if r.status_code == 200 else f"HTTP {r.status_code}", f"{time.time()-t:.1f}s models={ids}"
    except Exception as e:  # noqa: BLE001
        return name, "FAIL", str(e)[:120]


async def main():
    results = await asyncio.gather(*(check_http(n, b, k) for n, (b, k) in HTTP.items()))
    for n, path in CLI.items():
        results.append((n, "OK" if shutil.which(path) else "MISSING", path))
    bad = 0
    for n, s, d in results:
        print(f"{s:8} {n:22} {d}")
        bad += s not in ("OK",)
    sys.exit(1 if bad else 0)


asyncio.run(main())
