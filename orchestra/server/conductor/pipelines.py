"""협업 패턴: trio(수집->제작->검토), 라우팅, 교차 검증."""
import asyncio

from . import store
from .adapters import ask

ROUTER_SYSTEM = (
    "너는 요청 분류기다. 아래 요청을 보고 한 단어로만 답해라.\n"
    "quick: 짧은 질문이나 대화, 바로 답할 수 있음\n"
    "private: 개인정보·내부 파일이 들어 있어 로컬에서만 처리해야 함\n"
    "trio: 조사하고 만들고 검토해야 하는 큰 작업\n"
    "browser: 웹사이트를 직접 조작해야 함"
)


async def classify(prompt: str) -> str:
    try:
        label = (await ask("gemma", prompt, ROUTER_SYSTEM)).strip().lower()
    except Exception:
        return "trio"
    for k in ("quick", "private", "trio", "browser"):
        if k in label:
            return k
    return "trio"


async def _step(tid: str, steps: list, member: str, role: str, prompt: str, system: str | None = None) -> str:
    steps.append({"member": member, "role": role, "status": "running"})
    store.update(tid, steps=steps)
    out = await ask(member, prompt, system)
    steps[-1].update(status="done", output=out[:4000])
    store.update(tid, steps=steps)
    return out


async def trio(tid: str, prompt: str, collector: str = "gemma") -> str:
    steps: list = []
    notes = await _step(
        tid, steps, collector, "수집",
        f"다음 작업에 필요한 자료와 핵심 사실을 정리해라. 결론은 내지 마라.\n\n작업: {prompt}",
    )
    draft = await _step(
        tid, steps, "gemini", "제작",
        f"작업: {prompt}\n\n수집된 자료:\n{notes}\n\n위 자료로 결과물을 만들어라.",
    )
    final = await _step(
        tid, steps, "claude", "검토·확정",
        f"작업: {prompt}\n\n초안:\n{draft}\n\n사실 오류와 빠진 점을 고치고 최종본만 내라.",
    )
    return final


async def cross_check(tid: str, prompt: str, members=("gemma", "openclaw", "gemini")) -> str:
    steps = [{"member": m, "role": "답변", "status": "running"} for m in members]
    store.update(tid, steps=steps)
    answers = await asyncio.gather(*(ask(m, prompt) for m in members), return_exceptions=True)
    for s, a in zip(steps, answers):
        s.update(status="error" if isinstance(a, Exception) else "done", output=str(a)[:4000])
    store.update(tid, steps=steps)
    joined = "\n\n".join(f"[{m}]\n{a}" for m, a in zip(members, answers))
    return await _step(tid, steps, "claude", "비교·정리", f"질문: {prompt}\n\n여러 AI의 답:\n{joined}\n\n공통점, 차이, 가장 믿을 만한 답을 정리해라.")


async def run(tid: str, kind: str, prompt: str) -> None:
    store.update(tid, status="running")
    try:
        if kind == "auto":
            kind = await classify(prompt)
            store.update(tid, kind=kind)
        if kind == "quick":
            result = await _step(tid, [], "gemma", "답변", prompt)
        elif kind == "private":
            # 개인정보: 로컬 모델만. 수집은 Qwen(느림), 정리는 Gemma.
            steps: list = []
            notes = await _step(tid, steps, "qwen", "처리", prompt)
            result = await _step(tid, steps, "gemma", "정리", f"다음 내용을 깔끔하게 정리해라:\n{notes}")
        elif kind == "cross":
            result = await cross_check(tid, prompt)
        elif kind == "batch":
            result = await trio(tid, prompt, collector="qwen")
        elif kind == "browser":
            result = "browser 작업은 4단계(ego 연동)에서 연결 예정"
        else:
            result = await trio(tid, prompt)
        store.update(tid, status="done", result=result)
    except Exception as e:  # noqa: BLE001
        store.update(tid, status="error", error=str(e))
