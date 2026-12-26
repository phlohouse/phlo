/** Any address that no page has, so that it is answered with the menu around it. */
import { createFileRoute, notFound } from '@tanstack/react-router'

export const Route = createFileRoute('/_app/$')({
  loader: () => {
    throw notFound()
  },
  head: () => ({ meta: [{ title: 'No page here · phlo' }] }),
})
