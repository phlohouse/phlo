/** A workbook as it is in its folder, which a server function cannot hand over. */
import { createFileRoute } from '@tanstack/react-router'
import { passToApi, query } from '@/lib/data/api/client'

export const Route = createFileRoute('/io/workbooks/$name/$file')({
  server: {
    handlers: {
      GET: ({ request, params }) =>
        passToApi(
          request,
          `api/v1/workbooks/${encodeURIComponent(params.name)}/files/${encodeURIComponent(params.file)}/content?${query(
            { env: new URL(request.url).searchParams.get('env') ?? '' },
          )}`,
          {},
        ),
    },
  },
})
