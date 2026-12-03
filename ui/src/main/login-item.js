// What Windows runs at login, and how that looks in the registry.
//
// Electron's setLoginItemSettings writes   "<path>" <args...>   into the Run key and puts quote
// marks around every argument that contains a space. So we must pass PLAIN values: if we add our
// own quotes, Electron quotes again and the path arrives as  "D:\das\ui"  with literal quote
// marks, which Windows resolves against C:\Windows\System32 ("Unable to find Electron app").
import { isAbsolute, resolve } from 'node:path'

// path: electron.exe. args: the app folder (unless packaged) and --hidden. All absolute, no quotes.
export function loginItemFor({ execPath, appPath, isPackaged }) {
  const args = []
  if (!isPackaged) args.push(resolve(appPath))
  args.push('--hidden')
  return { path: resolve(execPath), args }
}

// Plain values only: no quote marks, and every path absolute (never relative to the working
// directory, which is System32 when Windows starts us at login).
export function checkLoginItem(item) {
  const problems = []
  if (!isAbsolute(item.path)) problems.push(`program path is not absolute: ${item.path}`)
  for (const arg of item.args) {
    if (arg.includes('"')) problems.push(`argument contains a quote mark: ${arg}`)
    if (!arg.startsWith('--') && !isAbsolute(arg)) problems.push(`path argument is not absolute: ${arg}`)
  }
  return problems
}

// The command line Electron writes for an item: program quoted, an argument quoted only if it
// has a space (this mirrors Electron's own rule, so the test can compare exact text).
export function runValueFor(item) {
  const quote = (text) => (/[\s"]/.test(text) ? `"${text}"` : text)
  return [`"${item.path}"`, ...item.args.map(quote)].join(' ')
}
