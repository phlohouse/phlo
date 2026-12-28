/** A report as a PDF, which a server function cannot hand over as it is. */
import { createFileRoute } from '@tanstack/react-router'
import { passToApi, query } from '@/lib/data/api/client'

export const Route = createFileRoute('/io/reports/$name/pdf')({
  server: {
    handlers: {
      GET: ({ request, params }) => {
        const asked = new URL(request.url).searchParams
        return passToApi(
          request,
          `api/v1/reports/${encodeURIComponent(params.name)}/pdf?${query({
            env: asked.get('env') ?? '',
            build: asked.get('build') ?? undefined,
          })}`,
          {},
        )
      },
    },
  },
})
