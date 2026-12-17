// Remove once eslint-plugin-jsx-a11y supports minimatch 11 (eslint-plugin-import-x
// does since 4.20).
import { readFileSync, writeFileSync } from 'node:fs'

const patches = [
  ...['mayContainChildComponent', 'mayHaveAccessibleLabel'].map((name) => [
    `eslint-plugin-jsx-a11y/lib/util/${name}.js`,
    'var _minimatch = _interopRequireDefault(require("minimatch"));',
    'var _minimatch = { default: require("minimatch").minimatch };',
  ]),
]

for (const [path, before, after] of patches) {
  const file = new URL(`../node_modules/${path}`, import.meta.url)
  const source = readFileSync(file, 'utf8')
  if (source.includes(before)) {
    writeFileSync(file, source.replaceAll(before, after))
  } else if (!source.includes(after)) {
    throw new Error(`Review minimatch compatibility patch for ${path}`)
  }
}
