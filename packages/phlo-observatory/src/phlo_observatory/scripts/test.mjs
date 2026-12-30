/**
 * Runs the tests of Observatory and of the pages in packages with Bun. Options go to Bun, and so do
 * paths of test files: `npm test -- src/lib/use-ask.test.ts`.
 */
import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { pageFolders } from './page-libraries.mjs'

const root = resolve(import.meta.dirname, '..')
const given = process.argv.slice(2)
// What follows an option such as `-t` is its value, and only paths choose what runs.
const chosen = given.some((option) => existsSync(resolve(root, option)))
const all = ['./src', ...pageFolders.map((folder) => relative(root, folder))]
const { status } = spawnSync(
  join(root, 'node_modules/.bin/bun'),
  ['test', '--parallel', ...given, ...(chosen ? [] : all)],
  { cwd: root, stdio: 'inherit' },
)
process.exitCode = status ?? 1
