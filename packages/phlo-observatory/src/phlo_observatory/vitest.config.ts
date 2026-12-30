/** Vitest config: node environment, and the tests of Observatory and of the pages in packages. */
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vitest/config'

const packages = fileURLToPath(new URL('../../..', import.meta.url))

export default defineConfig({
  resolve: {
    tsconfigPaths: true,
    alias: {
      '@phlo/observatory': fileURLToPath(
        new URL('src/lib/extension-kit.ts', import.meta.url),
      ),
    },
    // The pages in packages have no libraries beside them, so they take Observatory's.
    dedupe: [
      'react',
      '@tanstack/react-router',
      '@testing-library/react',
      '@testing-library/user-event',
      'lucide-react',
      'vitest',
      'vitest-axe',
      'zod',
    ],
  },
  server: { fs: { allow: [packages] } },
  test: {
    pool: 'threads',
    execArgv: ['--no-experimental-webstorage'],
    environment: 'node',
    // Each file starts a worker, and a thread starts much faster than a process.
    pool: 'threads',
    include: [
      'src/**/*.{test,spec}.?(c|m)[jt]s?(x)',
      `${packages}/*/observatory_ui/**/*.test.ts?(x)`,
    ],
  },
})
