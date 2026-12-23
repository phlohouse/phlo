/** Gives a component that reads on demand its own cache, empty when it is taken away. */
import * as React from 'react'
import { QueryClient } from '@tanstack/react-query'

export function useOwnQueryClient() {
  return React.useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: false } } }),
  )[0]
}
