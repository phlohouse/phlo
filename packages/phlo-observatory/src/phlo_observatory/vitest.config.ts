/** Vitest config: node environment, tsconfig path aliases, src test glob. */
import { defineConfig } from 'vitest/config'

export default defineConfig({
  resolve: { tsconfigPaths: true },
  test: {
    pool: 'threads',
    execArgv: ['--no-experimental-webstorage'],
    environment: 'node',
    include: ['src/**/*.{test,spec}.?(c|m)[jt]s?(x)'],
  },
})
