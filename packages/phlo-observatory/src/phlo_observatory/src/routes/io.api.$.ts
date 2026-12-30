/** Files that the page of a package shows or offers, which a server function cannot hand over. */
import { createFileRoute } from '@tanstack/react-router'
import { passToApi } from '@/lib/data/api/client'
import { pathOfPackages } from '@/lib/data/api/extensions'

export const Route = createFileRoute('/io/api/$')({
  server: {
    handlers: {
      GET: async ({ request }) => {
        const { pathname, search } = new URL(request.url)
        const path = await pathOfPackages(
          pathname.replace(/^\/io\/api\//, '/api/v1/') + search,
        )
        return path === null
          ? new Response('No installed package asks for this.', { status: 404 })
          : passToApi(request, `api/v1/${path}`, {})
      },
    },
  },
})
