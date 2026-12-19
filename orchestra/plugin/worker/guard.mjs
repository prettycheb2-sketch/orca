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
  'Library/Application Support/AddressBook'
]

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

// Apps an agent must never drive to send messages.
const MESSAGING_APPS = [
  'com.apple.MobileSMS',
  'com.apple.mail',
  'com.apple.FaceTime',
  'ru.keepcoder.Telegram',
  'org.telegram.desktop',
  'com.kakao.KakaoTalkMac',
  'com.tinyspeck.slackmacgap',
  'com.hnc.Discord',
  'net.whatsapp.WhatsApp'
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
    allowFiles: lines(settings.allowedSecretFiles, []).map((f) => (f.startsWith('/') ? f : join(HOME, f)))
  }
}

const sbString = (s) => `"${s.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`
const reEscape = (s) => s.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')

export function sandboxProfile(cfg) {
  const names = cfg.names.map(reEscape).join('|')
  return [
    '(version 1)',
    '(allow default)',
    ...cfg.dirs.map((d) => `(deny file-read* file-write* (subpath ${sbString(d)}))`),
    names ? `(deny file-read* file-write* (regex #"(${names.replace(/"/g, '\\"')})"))` : '',
    ...MESSAGING_APPS.map((id) => `(deny appleevent-send (appleevent-destination ${sbString(id)}))`),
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
  for (const d of [...cfg.dirs, join(HOME, 'Library/Keychains')]) {
    if (text.includes(d) || text.includes(d.replace(HOME, '~'))) return `보호 폴더라 접근할 수 없어요: ${d.replace(HOME, '~')}`
  }
  if (!allowed) {
    for (const n of cfg.names) {
      if (nameRe(n).test(text)) return `개인정보·비밀번호로 보이는 파일이라 접근할 수 없어요 (${n})`
    }
  }
  if (/^(Bash|bash|shell|exec)/.test(tool) && SEND_COMMAND.test(text)) return '메시지·메일 보내기와 비밀번호 조회는 막혀 있어요'
  return null
}
