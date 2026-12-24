/** Opens a terminal on the lakehouse's computer. */
import { createFileRoute } from '@tanstack/react-router'
import { passToTerminals } from '@/lib/terminal-pass'

export const Route = createFileRoute('/io/terminals')({
  server: {
    handlers: { POST: ({ request }) => passToTerminals(request, '') },
  },
})
