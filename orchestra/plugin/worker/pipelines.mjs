// Each step: which member runs it, what it does, and which earlier steps it reads.
export const MEMBERS = ['qwen', 'gemma', 'claude', 'gemini', 'openclaw']

export const LOCAL_ONLY = new Set(['qwen', 'gemma'])

// Task type → which member does it. Qwen is the coding slot; until it is enabled, codingFallback stands in.
export const ROUTES = {
  simple: 'gemma',
  research: 'gemini',
  writing: 'gemini',
  coding: 'qwen'
}

export const PIPELINES = {
  conductor: {
    label: '기본 (Gemma 접수 → Gemini 해석 → Claude 계획·분배 → 담당 실행 → Claude 취합)',
    steps: [
      { member: 'gemma', role: 'intake', reads: [], fallback: 'openclaw' },
      { member: 'gemini', role: 'interpret', reads: [0] },
      { member: 'claude', role: 'plan', reads: [1], file: 'plan.json' }
    ],
    dispatch: { planStep: 2, final: { member: 'claude', role: 'integrate' } }
  },
  trio: {
    label: '3단 협업 (Gemma 수집 → Gemini 제작 → Claude 검토)',
    steps: [
      { member: 'gemma', role: 'collect', reads: [], fallback: 'openclaw' },
      { member: 'gemini', role: 'make', reads: [0] },
      { member: 'claude', role: 'review', reads: [0, 1] }
    ]
  },
  batch: {
    label: '야간 배치 (Qwen 수집 → Gemini 제작 → Claude 검토)',
    steps: [
      { member: 'qwen', role: 'collect', reads: [], fallback: 'openclaw' },
      { member: 'gemini', role: 'make', reads: [0] },
      { member: 'claude', role: 'review', reads: [0, 1] }
    ]
  },
  private: {
    label: '개인정보 (로컬만: Qwen 처리 → Gemma 정리, Qwen이 꺼져 있으면 Gemma가 대신)',
    steps: [
      { member: 'qwen', role: 'process', reads: [], fallback: 'gemma' },
      { member: 'gemma', role: 'tidy', reads: [0] }
    ]
  },
  local: {
    label: '로컬 + 보수 (Gemma 처리 → OpenClaw가 틀린 부분만 고침)',
    steps: [
      { member: 'gemma', role: 'process', reads: [] },
      { member: 'openclaw', role: 'fix', reads: [0] }
    ]
  },
  cross: {
    label: '교차 검증 (Gemini·Gemma 동시 → Claude 비교)',
    steps: [
      { member: 'gemini', role: 'answer', reads: [], parallel: 'a' },
      { member: 'gemma', role: 'answer', reads: [], parallel: 'a' },
      { member: 'claude', role: 'compare', reads: [0, 1] }
    ]
  }
}

const ROLE_TEXT = {
  intake: '접수 담당이다. 사용자의 채팅을 읽고 무엇을 원하는지, 조건, 기한, 빠진 정보를 있는 그대로 짧게 정리해라. 해석이나 계획은 하지 마라.',
  interpret: '해석 담당이다. 접수 내용을 바탕으로 한국어 뉘앙스와 숨은 의도를 분석하고, 다른 AI가 그대로 실행할 수 있는 명확한 작업 프롬프트로 바꿔라. 목표, 산출물, 조건, 성공 기준을 적어라.',
  plan: `계획·분배 담당이다. 작업 프롬프트를 읽고 실행 계획을 세워 작은 작업으로 나눠라. 각 작업의 type은 하나만 고른다: simple(요약·분류·짧은 답 등 간단한 일), research(웹 검색·자료 조사), writing(블로그·긴 글 작성), coding(코드 작성·수정). 결과는 아래 JSON 형식 그대로 저장하고 다른 말은 쓰지 마라.
{"goal":"한 줄 목표","tasks":[{"id":"t1","type":"simple","title":"짧은 제목","instruction":"담당 AI가 그대로 따를 구체적 지시","dependsOn":[]}]}
작업은 2~6개, dependsOn에는 먼저 끝나야 하는 작업 id를 넣어라. simple은 짧은 입력만 다루는 일에만 쓴다(Gemma는 한 번에 짧은 글만 읽는다). 앞 작업의 긴 결과를 다듬거나 고치는 일은 writing으로 해라. research는 핵심 출처 3~5개로 좁혀 지시해라.`,
  task: '실행 담당이다. 아래 지시만 수행해라. 웹 검색이 필요하면 핵심 출처 3~5개만 보고 10분 안에 끝내라.',
  integrate: '취합 담당이다. 계획과 각 작업 결과를 읽고, 사용자에게 줄 최종 결과를 한국어로 정리해라. 빠지거나 틀린 부분은 직접 고치고, 무엇을 누가 했는지 맨 끝에 한 줄로 적어라.',
  collect: '자료 수집 담당이다. 이 작업에 필요한 자료, 사실, 참고할 파일을 모아 정리해라. 결론이나 완성본은 만들지 마라.',
  make: '제작 담당이다. 앞 단계 자료를 바탕으로 결과물을 만들어라.',
  review: '최종 검토 담당이다. 초안의 사실 오류, 빠진 점, 품질 문제를 고쳐 최종본을 만들어라.',
  process: '로컬 처리 담당이다. 외부 서비스로 내용을 보내지 말고 작업을 처리해라.',
  tidy: '정리 담당이다. 앞 단계 결과를 읽기 쉽게 정리해라. 외부로 보내지 마라.',
  fix: '보수 담당이다. 앞 단계 결과에서 틀리거나 빠진 부분만 짧게 고쳐라. 전체를 다시 쓰지 말고, 원문은 그대로 두고 고친 곳만 바꾼 최종본을 저장해라. 웹 검색이나 긴 설명은 하지 마라.',
  answer: '독립 답변자다. 다른 AI의 답을 보지 말고 스스로 답해라.',
  compare: '비교 담당이다. 여러 AI의 답을 읽고 공통점, 차이, 가장 믿을 만한 답을 정리해라.'
}

export function outputPath(runId, index, step) {
  return `.orchestra/${runId}/${step.file ?? `${index}-${step.member}-${step.role}.md`}`
}

export function stepPrompt({ runId, task, steps, index, root }) {
  const step = steps[index]
  // Absolute when known: agents like OpenClaw run in their own folder, not the workspace.
  const at = (i) => (root ? `${root}/` : '') + outputPath(runId, i, steps[i])
  const inputs = step.reads.map((i) => `- ${at(i)}`).join('\n')
  return [
    `[오케스트라 ${runId} · ${index + 1}/${steps.length} · ${step.role}]`,
    ROLE_TEXT[step.role],
    step.instruction ? `\n지시: ${step.instruction}` : '',
    '',
    `작업: ${task}`,
    inputs ? `\n먼저 아래 파일을 읽어라:\n${inputs}` : '',
    '',
    `결과 전체를 \`${at(index)}\` 파일에 ${step.file?.endsWith('.json') ? 'JSON으로' : '마크다운으로'} 저장하고, 저장했으면 그 단계는 끝이다. 다른 파일은 고치지 마라.`
  ].join('\n')
}

// Turn Claude's plan into steps: each task goes to the member its type routes to, then one integrate step.
export function planSteps(plan, staticSteps, dispatch, routeFor) {
  const tasks = Array.isArray(plan?.tasks) ? plan.tasks.slice(0, 8) : []
  if (!tasks.length) throw new Error('plan.json has no tasks')
  const base = staticSteps.length
  const indexOf = new Map(tasks.map((t, i) => [String(t.id), base + i]))
  const taskSteps = tasks.map((t) => {
    const deps0 = Array.isArray(t.dependsOn) ? t.dependsOn : []
    // Gemma's 8k context can't take earlier long outputs, so a simple task that reads others goes to writing.
    const type = String(t.type) === 'simple' && deps0.length ? 'writing' : String(t.type)
    const { member, fallback } = routeFor(type)
    const deps = deps0.map((d) => indexOf.get(String(d))).filter((i) => i !== undefined)
    return {
      member,
      fallback,
      role: 'task',
      taskId: String(t.id),
      file: `tasks/${String(t.id).replace(/[^\w-]/g, '')}.md`,
      title: String(t.title ?? t.id),
      type,
      instruction: String(t.instruction ?? ''),
      reads: deps,
      after: deps
    }
  })
  const final = {
    ...dispatch.final,
    reads: [dispatch.planStep, ...taskSteps.map((_, i) => base + i)],
    after: taskSteps.map((_, i) => base + i)
  }
  return [...taskSteps, final]
}

// Order steps whose `after` lists are done into waves that can run together.
export function dependencyWaves(steps, startIndex) {
  const done = new Set([...Array(startIndex).keys()])
  const left = steps.map((_, i) => i).filter((i) => i >= startIndex)
  const out = []
  while (left.length) {
    const ready = left.filter((i) => (steps[i].after ?? []).every((d) => done.has(d)))
    if (!ready.length) throw new Error('plan has a dependency cycle')
    out.push(ready)
    for (const i of ready) {
      done.add(i)
      left.splice(left.indexOf(i), 1)
    }
  }
  return out
}

// OpenClaw runs on a free GPT quota: it only patches or stands in for the local models.
export const FALLBACK_NOTE = '앞서 로컬 모델이 이 단계를 끝내지 못해 대신 맡았다. 꼭 필요한 만큼만 짧게 해라.'

// Group consecutive steps sharing a `parallel` key so they launch together.
export function waves(steps) {
  const out = []
  steps.forEach((step, i) => {
    const last = out.at(-1)
    if (step.parallel && last && steps[last[0]].parallel === step.parallel) last.push(i)
    else out.push([i])
  })
  return out
}
