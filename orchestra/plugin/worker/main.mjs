import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { checkToolCall, guardConfig, wrapCommand, writeProfile } from './guard.mjs'
import { FALLBACK_NOTE, LOCAL_ONLY, PIPELINES, ROUTES, dependencyWaves, outputPath, planSteps, stepPrompt, waves } from './pipelines.mjs'

const POLL_MS = 4000
const IDLE_GIVE_UP_MS = 120_000
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const newRunId = () => new Date().toISOString().replace(/[-:T]/g, '').slice(2, 12) + Math.random().toString(36).slice(2, 5)

/** @type {import('orca/worker').Activate} */
export default async function activate(orca) {
  const running = new Map()

  // Guard state is cached so hooks can decide without awaiting a host call.
  let guard = guardConfig({})
  let profileFile = null
  let remoteWorkspaces = new Set()
  const refreshGuard = async () => {
    try {
      const { settings } = await orca.host.call('settings.get')
      guard = guardConfig(settings)
      profileFile = process.platform === 'darwin' && guard.on ? writeProfile(guard) : null
      const { workspaces } = await orca.host.call('workspace.list')
      remoteWorkspaces = new Set(workspaces.filter((w) => w.hostId && w.hostId !== 'local').map((w) => w.id))
    } catch (e) {
      orca.log(`guard refresh failed: ${e?.message ?? e}`)
    }
  }
  await refreshGuard()
  setInterval(refreshGuard, 60_000).unref?.()
  orca.settings.onDidChange?.(() => refreshGuard())

  orca.hooks.on('agent.launch.before', (event, next) => {
    if (!guard.on || !profileFile) return next(event)
    if (event.workspaceId && remoteWorkspaces.has(event.workspaceId)) return next(event)
    return next({ ...event, command: wrapCommand(event.command, profileFile) })
  })

  orca.hooks.on('agent.tool.before', (event) => {
    if (!guard.on) return
    const reason = checkToolCall(guard, event.tool, event.input)
    if (reason) return { deny: reason }
  })

  const agentFor = async (member) => String((await orca.settings.get(`${member}Agent`)) ?? member)

  const saveRun = async (run) => {
    const runs = (await orca.storage.get('runs')) ?? []
    const next = [run, ...runs.filter((r) => r.id !== run.id)].slice(0, 30)
    await orca.storage.set('runs', next)
    orca.panels.post('orchestra.run', run)
  }

  const workspacePath = async (workspaceId) => {
    const { workspaces } = await orca.host.call('workspace.list')
    const ws = workspaces.find((w) => w.id === workspaceId)
    // Only a local workspace can be checked on disk; remote ones fall back to agent status.
    return ws && (ws.hostId === 'local' || ws.hostId === null) ? ws.path : null
  }

  const agentState = async (workspaceId, terminalId) => {
    const { agents } = await orca.host.call('agents.list', { workspaceId })
    return agents.find((a) => a.terminalId === terminalId)?.state ?? null
  }

  async function runStep(run, index, root, steps) {
    try {
      await attemptStep(run, index, root, steps, steps[index].member)
    } catch (e) {
      const fb = steps[index].fallback
      if (!fb || run.cancelled) throw e
      run.steps[index].note = `${steps[index].member} 실패 → ${fb}가 대신함: ${String(e?.message ?? e)}`
      await attemptStep(run, index, root, steps, fb)
    }
  }

  async function attemptStep(run, index, root, steps, member) {
    const step = steps[index]
    const rec = run.steps[index]
    delete rec.preview
    const agent = await agentFor(member)
    const base = stepPrompt({ runId: run.id, task: run.task, steps, index, root })
    const prompt = member === step.member ? base : `${FALLBACK_NOTE}\n\n${base}`
    rec.member = member
    const { terminalId } = await orca.host.call('agent.launch', { workspaceId: run.workspaceId, agent, prompt })
    Object.assign(rec, { status: 'running', agent, terminalId, startedAt: Date.now() })
    await saveRun(run)

    const timeoutMs = Number((await orca.settings.get('stepTimeoutMin')) ?? 60) * 60_000
    const file = root ? join(root, outputPath(run.id, index, step)) : null
    let sawWorking = false
    let idleSince = null
    const canFallBack = member === step.member && Boolean(step.fallback)
    while (Date.now() - rec.startedAt < timeoutMs) {
      if (run.cancelled) throw new Error('cancelled')
      await sleep(POLL_MS)
      const state = await agentState(run.workspaceId, terminalId)
      if (state === 'working') sawWorking = true
      const idle = state === 'done' || state === 'waiting'
      if (file && existsSync(file) && state !== 'working') {
        rec.preview = readFileSync(file, 'utf8').slice(0, 1500)
        break
      }
      if (!file && sawWorking && idle) {
        const { lines } = await orca.host.call('terminal.read', { terminalId, maxLines: 80 })
        rec.preview = lines.join('\n').slice(-1500)
        break
      }
      // Idle without saving (e.g. its model server is off): give up early only when a fallback can take over.
      if (canFallBack && file && (idle || state === null) && !existsSync(file)) {
        idleSince ??= Date.now()
        if (Date.now() - idleSince > IDLE_GIVE_UP_MS) break
      } else idleSince = null
      if (state === 'blocked') {
        rec.status = 'needs-you'
        await saveRun(run)
      }
    }
    // Close the finished agent's terminal so runs don't pile up tabs.
    orca.host.call('terminal.close', { terminalId }).catch(() => {})
    if (!rec.preview) throw new Error(`${step.member} timed out or wrote no ${outputPath(run.id, index, step)}`)
    Object.assign(rec, { status: 'done', endedAt: Date.now() })
    await saveRun(run)
  }

  const routeFor = (settings) => (type) => {
    const member = ROUTES[type] ?? ROUTES.simple
    if (member !== 'qwen') return { member, fallback: member === 'gemma' ? 'openclaw' : undefined }
    const fallback = String(settings.codingFallback ?? 'claude')
    return settings.qwenEnabled ? { member: 'qwen', fallback } : { member: fallback }
  }

  async function execute(run) {
    const pipeline = PIPELINES[run.mode]
    const steps = [...pipeline.steps]
    const root = await workspacePath(run.workspaceId)
    try {
      for (const wave of waves(steps)) {
        await Promise.all(wave.map((i) => runStep(run, i, root, steps)))
      }
      if (pipeline.dispatch) {
        if (!root) throw new Error('계획 분배는 이 맥의 작업공간에서만 돼요')
        const plan = JSON.parse(readFileSync(join(root, outputPath(run.id, pipeline.dispatch.planStep, steps[pipeline.dispatch.planStep])), 'utf8').replace(/^```(?:json)?\s*|```\s*$/g, ''))
        const { settings } = await orca.host.call('settings.get')
        const extra = planSteps(plan, steps, pipeline.dispatch, routeFor(settings))
        const start = steps.length
        steps.push(...extra)
        run.goal = String(plan.goal ?? '')
        run.steps.push(...extra.map((s) => ({ member: s.member, role: s.role === 'task' ? `${s.type}: ${s.title}` : s.role, status: 'queued' })))
        await saveRun(run)
        for (const wave of dependencyWaves(steps, start)) {
          await Promise.all(wave.map((i) => runStep(run, i, root, steps)))
        }
      }
      run.status = 'done'
      run.result = outputPath(run.id, steps.length - 1, steps.at(-1))
      await orca.host.call('notifications.show', { title: '오케스트라 완료', body: run.task.slice(0, 80) })
    } catch (e) {
      run.status = run.cancelled ? 'cancelled' : 'error'
      run.error = String(e?.message ?? e)
      const cur = run.steps.find((s) => s.status === 'running' || s.status === 'needs-you')
      if (cur) cur.status = run.status
    } finally {
      running.delete(run.id)
      await saveRun(run)
    }
  }

  orca.panels.handle('orchestra.pipelines', async () =>
    Object.entries(PIPELINES).map(([id, p]) => ({
      id,
      label: p.label,
      localOnly: p.steps.every((s) => LOCAL_ONLY.has(s.member))
    }))
  )

  orca.panels.handle('orchestra.runs', async () => (await orca.storage.get('runs')) ?? [])

  orca.panels.handle('orchestra.start', async ({ task, mode }) => {
    if (!PIPELINES[mode]) throw Object.assign(new Error(`unknown mode ${mode}`), { code: 'invalid_params' })
    if (!String(task ?? '').trim()) throw Object.assign(new Error('empty task'), { code: 'invalid_params' })
    const ctx = await orca.host.call('workspace.readContext')
    if (!ctx?.workspaceId) throw Object.assign(new Error('작업공간을 먼저 열어 주세요'), { code: 'conflict' })
    const run = {
      id: newRunId(),
      task: String(task).trim(),
      mode,
      workspaceId: ctx.workspaceId,
      workspaceName: ctx.displayName,
      status: 'running',
      createdAt: Date.now(),
      steps: PIPELINES[mode].steps.map((s) => ({ member: s.member, role: s.role, status: 'queued' }))
    }
    running.set(run.id, run)
    await saveRun(run)
    execute(run)
    return { id: run.id }
  })

  orca.panels.handle('orchestra.cancel', async ({ id }) => {
    const run = running.get(id)
    if (run) run.cancelled = true
    return { ok: Boolean(run) }
  })
}
