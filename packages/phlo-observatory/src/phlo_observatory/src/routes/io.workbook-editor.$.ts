/** The files of the page that marks the values on a workbook, which comes with a package. */
import { createFileRoute } from '@tanstack/react-router'
import { passToApi } from '@/lib/data/api/client'

export const Route = createFileRoute('/io/workbook-editor/$')({
  server: {
    handlers: {
      GET: ({ request, params }) =>
        passToApi(
          request,
          `api/v1/workbook-editor/${(params._splat ?? '')
            .split('/')
            .map(encodeURIComponent)
            .join('/')}`,
          {},
        ),
    },
  },
})
