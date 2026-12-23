// Writes the licences of the packages bundled into the built server next to it, because
// the published Python package carries that build without node_modules.
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

const root = join(import.meta.dirname, '..')
const { packages } = JSON.parse(
  readFileSync(join(root, 'package-lock.json'), 'utf8'),
)
const sections = []
for (const [path, entry] of Object.entries(packages)) {
  if (!path || entry.dev || !existsSync(join(root, path))) continue
  const texts = readdirSync(join(root, path))
    .filter((file) => /^(licen[cs]e|notice|copying)/i.test(file))
    .map((file) => readFileSync(join(root, path, file), 'utf8').trim())
  const name = path.slice(path.lastIndexOf('node_modules/') + 13)
  sections.push(
    [
      `${name} ${entry.version} (${entry.license ?? 'see below'})`,
      ...texts,
    ].join('\n\n'),
  )
}
writeFileSync(
  join(root, '.output', 'THIRD_PARTY_LICENSES.txt'),
  `${sections.sort().join(`\n\n${'='.repeat(80)}\n\n`)}\n`,
)
console.log(`Wrote the licences of ${sections.length} packages`)
