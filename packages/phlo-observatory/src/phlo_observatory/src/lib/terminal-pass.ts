/**
 * Passes a terminal's words between the browser and the API, as they come.
 *
 * Server functions answer once, and a terminal keeps talking, so it has addresses of its own.
 */
import { passToApi } from '@/lib/data/api/client'

/** Only a page of Observatory can send this: a browser asks before another website may. */
export const PASS_HEADER = 'x-phlo-terminal'
const kept = [
  'content-type',
  'phlo-terminal-start',
  'phlo-terminal-now',
  'phlo-terminal-said',
  'x-accel-buffering',
]

export async function passToTerminals(
  request: Request,
  path: string,
): Promise<Response> {
  if (!request.headers.get(PASS_HEADER))
    return new Response('Only Observatory asks here.', { status: 403 })
  const answer = await passToApi(
    request,
    `api/v1/host-terminals${path}`,
    // The API opens none for an address that a website could have made up.
    { 'phlo-page-host': request.headers.get('host') ?? '' },
  )
  return new Response(answer.body, {
    status: answer.status,
    headers: kept.flatMap((name): Array<[string, string]> => {
      const value = answer.headers.get(name)
      return value === null ? [] : [[name, value]]
    }),
  })
}
