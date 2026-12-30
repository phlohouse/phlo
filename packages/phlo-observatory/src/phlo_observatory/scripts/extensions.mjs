/**
 * Builds the pages that packages bring to Observatory. With --check it changes nothing, and holds
 * their source to the same rules as Observatory's own.
 *
 * A package keeps its pages in packages/<name>/observatory_ui. What pages.tsx there exports is
 * built into observatory_assets/pages.js in the package's Python code. React, the router and Observatory's own parts stay out of the built file:
 * a page gets those from the Observatory that shows it (src/components/phlo/extension-slots.tsx).
 *
 * Its styles do come with Observatory, since two style sheets would override each other. So the
 * classes that only these pages use are in src/extension-classes.txt, where Tailwind finds them.
 */
import { spawnSync } from 'node:child_process'
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, relative, resolve } from 'node:path'
import { compile } from '@tailwindcss/node'
import { Scanner } from '@tailwindcss/oxide'
import { build } from 'vite'
import './page-libraries.mjs'

const root = resolve(import.meta.dirname, '..')
const packages = resolve(root, '../../..')
const pages = readdirSync(packages)
  .map((name) => ({
    from: `${name}/observatory_ui/pages.tsx`,
    to: `${name}/src/${name.replaceAll('-', '_')}/observatory_assets/pages.js`,
  }))
  .filter(({ from }) => existsSync(join(packages, from)))
const given = [
  'react',
  'react/jsx-runtime',
  '@tanstack/react-router',
  'zod',
  '@phlo/observatory',
]

/** Reads what Observatory gives at the time the page runs. */
const fromObservatory = {
  name: 'from-observatory',
  enforce: 'pre',
  resolveId: (id) => (given.includes(id) ? `\0given:${id}.cjs` : null),
  load: (id) =>
    id.startsWith('\0given:')
      ? `module.exports = globalThis.__phloModules[${JSON.stringify(id.slice(7, -4))}]`
      : null,
}

async function built(from) {
  const outDir = mkdtempSync(join(tmpdir(), 'phlo-page-'))
  try {
    await build({
      root,
      configFile: false,
      logLevel: 'error',
      plugins: [fromObservatory],
      define: { 'process.env.NODE_ENV': '"production"' },
      // Packages other than those of Observatory have no node_modules of their own.
      resolve: { dedupe: ['lucide-react'] },
      oxc: { jsx: { runtime: 'automatic', development: false } },
      build: {
        outDir,
        minify: false,
        target: 'es2022',
        lib: {
          entry: join(packages, from),
          formats: ['es'],
          fileName: () => 'page.js',
        },
      },
    })
    const source = readFileSync(join(outDir, 'page.js'), 'utf8')
    return `/** Built from packages/${from} by \`npm run extensions\`. Change it there. */\n${source}`
  } finally {
    rmSync(outDir, { recursive: true, force: true })
  }
}

const classesFile = 'src/extension-classes.txt'

/** The classes in some folders, and other words that could be one. */
const mentioned = (...sources) => new Scanner({ sources }).scan()

/** The classes that the pages of packages use and Observatory itself does not. */
async function missingClasses() {
  const own = new Set(
    mentioned(
      { base: join(root, 'src'), pattern: '**/*', negated: false },
      { base: root, pattern: classesFile, negated: true },
    ),
  )
  const folders = new Set(pages.map(({ from }) => dirname(from)))
  const theirs = [...folders].flatMap((folder) =>
    mentioned({
      base: join(packages, folder),
      pattern: '**/*',
      negated: false,
    }),
  )
  const styles = join(root, 'src/styles.css')
  const { build: styled } = await compile(readFileSync(styles, 'utf8'), {
    base: dirname(styles),
    onDependency: () => undefined,
  })
  let before = styled([])
  // Anything that adds no style is a word and not a class.
  const classes = [...new Set(theirs)]
    .filter((name) => !own.has(name))
    .sort()
    .filter((name) => {
      const after = styled([name])
      const adds = after !== before
      before = after
      return adds
    })
  return classes
    .map(
      (name) => `${name}
`,
    )
    .join('')
}

/** The checks of Observatory's own source, run over the pages in every package. */
function sourceProblems() {
  const run = (cwd, tool, ...options) =>
    spawnSync(join(root, 'node_modules/.bin/bun'), [tool, ...options], {
      cwd,
      stdio: 'inherit',
    }).status === 0
      ? []
      : [`bun ${tool} found problems in the pages of packages.`]
  const sources = [...new Set(pages.map(({ from }) => dirname(from)))]
  // Bun's linter, like ESLint, passes over files that are not below the folder it runs in.
  const own = (name) => ['--config', join(root, name)]
  return [
    ...run(root, 'check', '--no-script', '-p', 'tsconfig.extensions.json'),
    ...run(
      packages,
      'lint',
      '--no-script',
      ...own('eslint.config.js'),
      '--max-warnings=0',
      ...sources,
    ),
    ...run(
      packages,
      'fmt',
      '--no-script',
      ...own('prettier.config.js'),
      '--check',
      ...sources,
    ),
  ]
}

const check = process.argv.includes('--check')
const problems = check ? sourceProblems() : []
const made = [{ file: join(root, classesFile), source: await missingClasses() }]
for (const { from, to } of pages)
  made.push({ file: join(packages, to), source: await built(from) })
for (const { file, source } of made) {
  if (!check) {
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, source)
  } else if (!existsSync(file) || readFileSync(file, 'utf8') !== source)
    problems.push(
      `${relative(packages, file)} is out of date. Run \`npm run extensions\` and commit what it changes.`,
    )
}
for (const problem of problems) console.error(problem)
process.exitCode = problems.length ? 1 : 0
