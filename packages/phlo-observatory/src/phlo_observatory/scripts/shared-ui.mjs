/**
 * Builds Observatory's shared parts as the npm package `@phlohouse/ui`, into shared-ui/dist.
 *
 * With --check it also installs the package in a copy of the demo, away from Observatory, and
 * builds that: it fails when the package needs something that it does not bring.
 * With --demo <folder> it leaves the built demo there, to look at.
 */
import { spawnSync } from 'node:child_process'
import {
  copyFileSync,
  cpSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, relative, resolve } from 'node:path'
import { build } from 'vite'

const root = resolve(import.meta.dirname, '..')
const source = join(root, 'shared-ui')
const dist = join(source, 'dist')
const json = (file) => JSON.parse(readFileSync(file, 'utf8'))

function run(cwd, command, ...options) {
  // Vite sets NODE_ENV here, and npm would then leave out what the demo is built with.
  const { NODE_ENV: _, ...env } = process.env
  const { status } = spawnSync(command, options, { cwd, env, stdio: 'inherit' })
  if (status !== 0) throw new Error(`${command} ${options.join(' ')} failed`)
}

/** The libraries that the parts and their styles import. They stay out of the built files. */
const libraries = new Set(
  [
    ...readFileSync(join(source, 'styles.css'), 'utf8').matchAll(
      /@import '([^.'][^']*)'/g,
    ),
  ].map(([, name]) => name),
)
const nameOf = (id) =>
  id
    .split('/')
    .slice(0, id.startsWith('@') ? 2 : 1)
    .join('/')
/** Another app has none of these, so a shared part does without them. */
const ofObservatory = /^(@\/lib\/data\/|@tanstack\/react-(router|query|start))/
const external = (id) => {
  if (ofObservatory.test(id))
    throw new Error(`A shared part imports ${id}, which only Observatory has`)
  if (/^(@\/|[./\0])/.test(id)) return false
  libraries.add(nameOf(id))
  return true
}

async function buildPackage() {
  rmSync(dist, { recursive: true, force: true })
  await build({
    root,
    configFile: false,
    logLevel: 'warn',
    resolve: { alias: { '@': join(root, 'src') } },
    build: {
      outDir: dist,
      copyPublicDir: false,
      minify: false,
      target: 'es2022',
      lib: {
        entry: {
          index: join(source, 'index.ts'),
          chart: join(source, 'chart.ts'),
        },
        formats: ['es'],
      },
      rolldownOptions: {
        external,
        output: { chunkFileNames: '[name].js' },
      },
    },
  })

  const types = join(dist, 'types')
  run(root, join(root, 'node_modules/.bin/tsc'), '-p', source)
  for (const name of readdirSync(types, { recursive: true })) {
    external(`@/${relative('src', name)}`)
    if (!name.endsWith('.d.ts')) continue
    const file = join(types, name)
    // `@/` only means something inside Observatory.
    const src = relative(dirname(file), join(types, 'src'))
    writeFileSync(
      file,
      readFileSync(file, 'utf8').replaceAll(
        /(['"])@\//g,
        (_, quote) => `${quote}${src.startsWith('.') ? src : `./${src}`}/`,
      ),
    )
  }

  const manifest = json(join(source, 'package.json'))
  const { dependencies } = json(join(root, 'package.json'))
  const { devDependencies } = json(join(root, 'package.json'))
  manifest.dependencies = Object.fromEntries(
    [...libraries]
      .filter((name) => !(name in manifest.peerDependencies))
      .sort()
      .map((name) => {
        const version = dependencies[name] ?? devDependencies[name]
        if (!version) throw new Error(`Observatory does not install ${name}`)
        return [name, version]
      }),
  )
  writeFileSync(
    join(dist, 'package.json'),
    `${JSON.stringify(manifest, null, 2)}\n`,
  )
  const { version } = manifest
  if (
    !readFileSync(join(source, 'README.md'), 'utf8').includes(
      `/ui-v${version}/phlohouse-ui-${version}.tgz`,
    )
  )
    throw new Error(`The README does not say how to install ${version}`)
  for (const name of ['README.md', 'LICENSE', 'styles.css'])
    copyFileSync(join(source, name), join(dist, name))
  copyFileSync(join(root, 'src/theme.css'), join(dist, 'theme.css'))
  copyFileSync(
    join(root, 'src/components/ui/THIRD_PARTY_NOTICES.md'),
    join(dist, 'THIRD_PARTY_NOTICES.md'),
  )
}

/** Builds the demo as an app of its own, which has only what npm installs for it. */
function tryPackage(keep) {
  const app = mkdtempSync(join(tmpdir(), 'phlohouse-ui-'))
  try {
    cpSync(join(source, 'demo'), app, { recursive: true })
    run(dist, 'npm', 'pack', '--silent', '--pack-destination', app)
    const packed = readdirSync(app).find((name) => name.endsWith('.tgz'))
    run(app, 'npm', 'install', '--no-audit', '--no-fund', `./${packed}`)
    run(app, 'npm', 'run', 'build')
    const built = join(app, 'dist/assets')
    const styles = readdirSync(built).find((name) => name.endsWith('.css'))
    // Only the switch has this class, so Tailwind has read the package.
    if (!readFileSync(join(built, styles), 'utf8').includes('translate-x-4'))
      throw new Error('The styles of the demo lack the classes of the package')
    if (keep) cpSync(join(app, 'dist'), resolve(keep), { recursive: true })
  } finally {
    rmSync(app, { recursive: true, force: true })
  }
}

await buildPackage()
const demo = process.argv.indexOf('--demo')
if (demo > 0) tryPackage(process.argv[demo + 1])
else if (process.argv.includes('--check')) tryPackage()
