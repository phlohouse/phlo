/** What the packages that bring pages say for the browser smoke, in their observatory_ui/smoke.mjs. */
import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'

const packages = resolve(import.meta.dirname, '../../../..')
const files = readdirSync(packages)
  .map((name) => join(packages, name, 'observatory_ui/smoke.mjs'))
  .filter((file) => existsSync(file))

/** One for each package: its extension, its answers, its built pages and its tour. */
export const packagePages = await Promise.all(
  files.map(async (file) => ({
    ...(await import(file)),
    folder: dirname(file),
  })),
)

/** What the API says once these packages are installed, or null for another address. */
export function packageAnswer(url, env, installed) {
  const there = installed ? packagePages : []
  if (url.pathname === '/api/v1/extensions')
    return { scope: 'project', items: there.map(({ extension }) => extension) }
  for (const { extension, assets, folder, answer } of there) {
    const base = `${extension.assets_base_path}/`
    if (url.pathname.startsWith(base))
      return readFileSync(
        join(folder, assets, url.pathname.slice(base.length)),
        'utf8',
      )
    const found = answer(url, env)
    if (found) return found
  }
  return null
}
