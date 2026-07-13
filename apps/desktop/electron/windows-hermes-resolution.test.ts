// Regression guards for Windows `hermes` resolution in main.ts.
//
// main.ts has no module.exports, so these follow the repo's source-assertion
// test pattern (see windows-child-process.test.ts). They pin the two Windows
// resolution bugs that caused desktop reinstall loops:
//   1. findOnPath() tried the empty extension FIRST, so an extensionless
//      Git-Bash `hermes` shim shadowed the real hermes.cmd/hermes.exe; the
//      shim then failed the --version probe and the desktop fell through to a
//      spurious bootstrap/repair.
//   2. handOffWindowsBootstrapRecovery() chose --update vs the destructive
//      --repair by checking ONLY venv\Scripts\hermes.exe (the console-script
//      shim, written at the END of venv setup and absent in interrupted
//      states), so it escalated to a full venv recreate even on healthy
//      installs.
//   3. unwrapWindowsVenvHermesCommand() returned the venv python with NO
//      runtime probe (bypassing the caller's --version check too), so a venv
//      broken mid-update (e.g. missing python-dotenv) was re-selected forever:
//      Retry / "Repair install" resolved the same dead interpreter instead of
//      falling through to the bootstrap installer.

import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import vm from 'node:vm'

const __dirname = path.dirname(fileURLToPath(import.meta.url))

function readMain() {
  return fs.readFileSync(path.join(__dirname, 'main.ts'), 'utf8').replace(/\r\n/g, '\n')
}

function mainFunction(name, globals = {}) {
  const source = readMain()
  const start = source.indexOf(`function ${name}(`)
  assert.notEqual(start, -1, `missing ${name} in main.ts`)

  let paramsDepth = 0
  let bodyStart = start
  for (; bodyStart < source.length; bodyStart += 1) {
    if (source[bodyStart] === '(') paramsDepth += 1
    if (source[bodyStart] === ')') paramsDepth -= 1
    if (paramsDepth === 0 && source[bodyStart] === '{') break
  }
  let depth = 0
  let end = bodyStart
  for (; end < source.length; end += 1) {
    if (source[end] === '{') depth += 1
    if (source[end] === '}') depth -= 1
    if (depth === 0) break
  }

  return vm.runInNewContext(`(${source.slice(start, end + 1)})`, globals)
}

test('findOnPath tries PATHEXT extensions before the bare (empty) name on Windows', () => {
  const source = readMain()
  // Fixed order: PATHEXT first, empty string LAST.
  assert.match(
    source,
    /\(process\.env\.PATHEXT \|\| '\.COM;\.EXE;\.BAT;\.CMD'\)\.split\(';'\)\.filter\(Boolean\), ''\]/,
    'extensions array must end with the empty string, not start with it'
  )
  // The buggy empty-first order must not return.
  assert.doesNotMatch(
    source,
    /\['', \.\.\.\(process\.env\.PATHEXT/,
    'empty-extension-first order regressed: an extensionless shim can shadow hermes.cmd/.exe'
  )
})

test('Windows bootstrap recovery chooses --update when any real-install signal is present', () => {
  const source = readMain()
  assert.match(source, /const haveRealInstall =/, 'recovery must compute haveRealInstall')
  assert.match(source, /fileExists\(venvPython\)/, 'recovery must accept the venv interpreter as a real-install signal')
  assert.match(
    source,
    /\.hermes-bootstrap-complete/,
    'recovery must accept the bootstrap-complete marker as a real-install signal'
  )
  assert.match(source, /updaterArgs = haveRealInstall \? \['--update'/, 'updaterArgs must gate on haveRealInstall')
  // The old too-narrow check (only venv\Scripts\hermes.exe) must not return.
  assert.doesNotMatch(
    source,
    /updaterArgs = fileExists\(venvHermes\) \?/,
    'recovery regressed to gating only on the hermes.exe shim, which forces destructive --repair'
  )
})

test('desktop update handoff uses the profile/base home ladder consistently', () => {
  const winPath = path.win32
  const profileHome = 'C:\\Users\\Ada\\AppData\\Local\\hermes\\profiles\\work'
  const baseHome = 'C:\\Users\\Ada\\AppData\\Local\\hermes'
  const candidatesFor = mainFunction('hermesHomeCandidates', { HERMES_HOME: profileHome, path: winPath })
  const candidates = candidatesFor(profileHome)

  assert.deepEqual([...candidates], [profileHome, baseHome])
  assert.deepEqual([...candidatesFor('C:\\Users\\Ada\\.hermes')], ['C:\\Users\\Ada\\.hermes'])

  const checks = []
  const resolveUpdater = mainFunction('resolveUpdaterBinary', {
    HERMES_HOME: profileHome,
    IS_WINDOWS: true,
    fileExists: candidate => candidate === winPath.join(baseHome, 'hermes-setup.exe'),
    path: winPath,
    rememberLog: message => checks.push(message)
  })
  assert.equal(
    resolveUpdater(candidates, { isWindows: true, exists: candidate => candidate === winPath.join(baseHome, 'hermes-setup.exe') }),
    winPath.join(baseHome, 'hermes-setup.exe')
  )
  assert.equal(checks.length, 1, 'base-home fallback should be logged')

  const markerHomes = mainFunction('updateMarkerHomes', { HERMES_HOME: profileHome })
  assert.deepEqual([...markerHomes(baseHome, candidates)], [baseHome, profileHome])

  const handoffContext = mainFunction('updaterHandoffContext', {
    HERMES_HOME: profileHome,
    IS_WINDOWS: true,
    path: winPath,
    process: { env: { PATH: 'inherited', KEEP: 'yes' } },
    updaterHermesHome: updater => winPath.dirname(updater),
    resolveUpdateRootForHermesHome: home => winPath.join(home, 'hermes-agent'),
    pathWithHermesManagedNodeForHome: (home, venvBin) => `managed:${home};${venvBin};inherited`
  })
  const handoff = handoffContext(winPath.join(baseHome, 'hermes-setup.exe'))

  assert.equal(handoff.handoffHome, baseHome)
  assert.equal(handoff.spawnOptions.cwd, baseHome)
  assert.equal(handoff.spawnOptions.env.HERMES_HOME, baseHome)
  assert.equal(handoff.spawnOptions.env.PATH, `managed:${baseHome};${winPath.join(baseHome, 'hermes-agent', 'venv', 'Scripts')};inherited`)
  assert.equal(handoff.spawnOptions.env.KEEP, 'yes')
})

test('unwrapWindowsVenvHermesCommand smoke-tests the venv python before trusting it', () => {
  const source = readMain()
  const fnStart = source.indexOf('function unwrapWindowsVenvHermesCommand(')
  assert.notEqual(fnStart, -1, 'unwrapWindowsVenvHermesCommand must exist in main.ts')
  // Slice out just the function body (up to the next top-level function decl)
  const fnEnd = source.indexOf('\nfunction ', fnStart + 1)
  const body = source.slice(fnStart, fnEnd === -1 ? undefined : fnEnd)
  assert.match(
    body,
    /canImportHermesCli\(python/,
    'unwrap must probe the venv interpreter; returning it unprobed re-selects a broken venv ' +
      'forever (Retry/Repair loop on a mid-update venv missing e.g. python-dotenv)'
  )
  assert.match(
    body,
    /return null\s*\n\s*\}\s*\n\s*return \{/,
    'a failed probe must fall through (return null) so the resolver reaches the bootstrap rung'
  )
})
