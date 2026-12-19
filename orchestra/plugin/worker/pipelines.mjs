// Each step: which member runs it, what it does, and which earlier steps it reads.
export const MEMBERS = ['qwen', 'gemma', 'claude', 'gemini', 'openclaw']

export const LOCAL_ONLY = new Set(['qwen', 'gemma'])

export const PIPELINES = {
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
  return `.orchestra/${runId}/${index}-${step.member}-${step.role}.md`
}

export function stepPrompt({ runId, task, steps, index, root }) {
  const step = steps[index]
  // Absolute when known: agents like OpenClaw run in their own folder, not the workspace.
  const at = (i) => (root ? `${root}/` : '') + outputPath(runId, i, steps[i])
  const inputs = step.reads.map((i) => `- ${at(i)}`).join('\n')
  return [
    `[오케스트라 ${runId} · ${index + 1}/${steps.length} · ${step.role}]`,
    ROLE_TEXT[step.role],
    '',
    `작업: ${task}`,
    inputs ? `\n먼저 아래 파일을 읽어라:\n${inputs}` : '',
    '',
    `결과 전체를 \`${at(index)}\` 파일에 마크다운으로 저장하고, 저장했으면 그 단계는 끝이다. 다른 파일은 고치지 마라.`
  ].join('\n')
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
