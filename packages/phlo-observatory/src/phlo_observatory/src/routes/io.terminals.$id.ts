/** What one terminal says, what someone types in it, and closing it. */
import { createFileRoute } from '@tanstack/react-router'
import { passToTerminals } from '@/lib/terminal-pass'

const one = (id: string) => `/${encodeURIComponent(id)}`

export const Route = createFileRoute('/io/terminals/$id')({
  server: {
    handlers: {
      GET: ({ request, params }) => {
        const start = Number(new URL(request.url).searchParams.get('start'))
        const from = Number.isSafeInteger(start) && start > 0 ? start : 0
        return passToTerminals(
          request,
          `${one(params.id)}/output?start=${from}`,
        )
      },
      POST: ({ request, params }) =>
        passToTerminals(request, `${one(params.id)}/input`),
      DELETE: ({ request, params }) => passToTerminals(request, one(params.id)),
    },
  },
})
