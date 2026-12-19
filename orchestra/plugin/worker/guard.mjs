// Keeps every agent Orca launches away from passwords, messaging and personal documents.
// All agents: macOS sandbox-exec profile on launch. Claude Code: tool calls are also checked.
import { mkdirSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

const HOME = homedir()

// Keychains are left out of the sandbox on purpose: Claude Code, agy and OpenCode keep their own
// sign-ins there. macOS still asks before another app reads a keychain item.
export const DEFAULT_PROTECTED_DIRS = [
  'Library/Messages',
  'Library/Mail',
  'Library/Application Support/1Password',
  'Library/Group Containers/2BUA8C4S2C.com.1password',
  'Library/Cookies',
  '.ssh',
  '.gnupg',
  '.password-store',
  '.aws',
  'Library/Application Support/AddressBook',
  'Pictures',
  'Documents',
  'Desktop',
  'Downloads',
  'Library/Mobile Documents',
  'Library/Safari',
  'Library/Application Support/Google/Chrome',
  'Library/Application Support/Vivaldi',
  'Library/Application Support/discord',
  'Library/Containers/com.kakao.KakaoTalkMac',
  'Library/Group Containers/6N38VWS5BX.ru.keepcoder.Telegram'
]

// Readable, but agents may not change them: the guard itself, shell start-up, login items, AI settings.
export const DEFAULT_WRITE_PROTECTED = [
  '.orchestra-guard',
  '.zshrc',
  '.zprofile',
  '.zshenv',
  '.bash_profile',
  '.bashrc',
  '.profile',
  'Library/LaunchAgents',
  '.claude/settings.json',
  '.config/opencode/opencode.json',
  '.openclaw/openclaw.json',
  'orca/orchestra/plugin'
]

// Apps agents may still script (calendar and reminders tools). Every other AppleEvent is refused.
const APPLEEVENT_ALLOW = ['com.apple.iCal', 'com.apple.reminders']

// File or folder names that mark passwords or personal documents.
export const DEFAULT_PROTECTED_NAMES = [
  '가족관계',
  '주민등록',
  '등본',
  '초본',
  '여권',
  '신분증',
  '통장',
  '비밀번호',
  '패스워드',
  'password',
  'passwd',
  'Login Data',
  'Cookies.binarycookies',
  'id_rsa',
  'id_ed25519',
  '.env'
]

const SEND_COMMAND = /\b(osascript|shortcuts\s+run)\b[\s\S]*\b(Messages|Mail|send|KakaoTalk|Telegram)\b|\bimessage\b|\bsendmail\b|\bmail\s+-s\b|\bmsmtp\b|\bsecurity\s+(find|dump|export)-/i

const lines = (v, fallback) => {
  const list = String(v ?? '').split('\n').map((s) => s.trim()).filter(Boolean)
  return list.length ? list : fallback
}

export function guardConfig(settings) {
  return {
    on: settings.guardEnabled !== false,
    dirs: lines(settings.protectedDirs, DEFAULT_PROTECTED_DIRS).map((d) => (d.startsWith('/') ? d : join(HOME, d))),
    names: lines(settings.protectedNames, DEFAULT_PROTECTED_NAMES),
    allowFiles: lines(settings.allowedSecretFiles, []).map((f) => (f.startsWith('/') ? f : join(HOME, f))),
    writeProtected: DEFAULT_WRITE_PROTECTED.map((d) => join(HOME, d))
  }
}

const sbString = (s) => `"${s.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`
const reEscape = (s) => s.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')

// Korean file names can reach the disk decomposed (NFD), so match both forms.
const bothForms = (n) => [...new Set([n.normalize('NFC'), n.normalize('NFD')])]

export function sandboxProfile(cfg) {
  const names = cfg.names.flatMap(bothForms).map(reEscape).join('|')
  return [
    '(version 1)',
    '(allow default)',
    ...cfg.dirs.map((d) => `(deny file-read* file-write* (subpath ${sbString(d)}))`),
    names ? `(deny file-read* file-write* (regex #"(${names.replace(/"/g, '\\"')})"))` : '',
    ...cfg.writeProtected.map((d) => `(deny file-write* (subpath ${sbString(d)}))`),
    // No side doors out of the sandbox: opening apps or loading login jobs.
    '(deny lsopen)',
    '(deny process-exec (literal "/bin/launchctl"))',
    '(deny appleevent-send)',
    ...APPLEEVENT_ALLOW.map((id) => `(allow appleevent-send (appleevent-destination ${sbString(id)}))`),
    // Files a tool of yours must read (e.g. a bot's own .env) stay readable; nothing else in the lists is.
    ...cfg.allowFiles.map((f) => `(allow file-read* (literal ${sbString(f)}))`)
  ]
    .filter(Boolean)
    .join('\n')
}

export function writeProfile(cfg) {
  const dir = join(HOME, '.orchestra-guard')
  mkdirSync(dir, { recursive: true })
  const file = join(dir, 'agent.sb')
  writeFileSync(file, sandboxProfile(cfg) + '\n')
  return file
}

const shQuote = (s) => `'${s.replace(/'/g, `'\\''`)}'`

export function wrapCommand(command, profileFile) {
  if (command.startsWith('sandbox-exec ')) return command
  return `sandbox-exec -f ${shQuote(profileFile)} /bin/zsh -c ${shQuote(command)}`
}

const pathFields = (input) => {
  if (typeof input === 'string') return [input]
  const o = input && typeof input === 'object' ? input : {}
  return ['file_path', 'path', 'notebook_path', 'command', 'pattern', 'url']
    .map((k) => o[k])
    .filter((v) => typeof v === 'string')
}

const nameRe = (n) =>
  n.startsWith('.') ? new RegExp(`(^|[/\\s'"=])${reEscape(n)}($|[\\s'"./])`, 'i') : new RegExp(reEscape(n), 'i')

// Claude Code reports tool input; refuse calls that touch protected places or send messages.
export function checkToolCall(cfg, tool, input) {
  const fields = pathFields(input)
  const text = fields.join('\n')
  if (!text) return null
  const allowed = cfg.allowFiles.some((f) => text.includes(f) || text.includes(f.replace(HOME, '~')))
  if (/^(Write|Edit|MultiEdit|NotebookEdit)$/.test(tool)) {
    for (const d of cfg.writeProtected) if (text.includes(d)) return `이 파일은 AI가 고칠 수 없어요: ${d.replace(HOME, '~')}`
  }
  for (const d of [...cfg.dirs, join(HOME, 'Library/Keychains')]) {
    if (text.includes(d) || text.includes(d.replace(HOME, '~'))) return `보호 폴더라 접근할 수 없어요: ${d.replace(HOME, '~')}`
  }
  if (!allowed) {
    for (const n of cfg.names.flatMap(bothForms)) {
      if (nameRe(n).test(text)) return `개인정보·비밀번호로 보이는 파일이라 접근할 수 없어요 (${n})`
    }
  }
  if (/^(Bash|bash|shell|exec)/.test(tool) && SEND_COMMAND.test(text)) return '메시지·메일 보내기와 비밀번호 조회는 막혀 있어요'
  return null
}
