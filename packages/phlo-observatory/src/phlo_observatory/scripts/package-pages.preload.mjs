/** In tests, the pages in packages take Observatory's own parts from its source. */
import { fileURLToPath } from 'node:url'
import { plugin } from 'bun'

const kit = fileURLToPath(
  new URL('../src/lib/extension-kit.ts', import.meta.url),
)

plugin({
  name: 'package-pages',
  setup(build) {
    build.onResolve({ filter: /^@phlo\/observatory$/ }, () => ({ path: kit }))
  },
})
