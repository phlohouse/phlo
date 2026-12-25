/** A terminal for the smoke test. It repeats what someone types, and `exit` ends it. */
const where = '/api/v1/host-terminals'

/** Answers what is about terminals, and says whether it did. */
export function terminalAnswers() {
  const open = new Map()
  let count = 0

  const say = (one, text) => {
    one.said += text
    for (const listener of one.listeners) listener.write(text)
  }
  const type = (one, id, text) => {
    say(one, text.replaceAll('\r', '\r\n'))
    if (!one.said.includes('exit\r\n')) return
    for (const listener of one.listeners) listener.end()
    open.delete(id)
  }
  const listen = (res, one, start) => {
    const words = one.said.slice(start)
    res.writeHead(200, {
      'content-type': 'application/octet-stream',
      'phlo-terminal-start': String(start),
      'phlo-terminal-now': String(one.said.length),
    })
    res.write(words)
    one.listeners.add(res)
    res.on('close', () => one.listeners.delete(res))
  }

  return (method, url, body, res) => {
    if (!url.pathname.startsWith(where)) return false
    const json = (status, answer) =>
      res.writeHead(status).end(JSON.stringify(answer))
    const [id] = url.pathname.slice(where.length + 1).split('/')
    const one = open.get(id)
    if (!id && method === 'GET')
      json(200, {
        on: true,
        helper_running: true,
        can_start_helper: false,
        signed_in: true,
        not_from_here: 'Other computers can reach observatory.',
        items: [...open].map(([key, { opened_at }]) => ({
          id: key,
          opened_at,
        })),
      })
    else if (!id) {
      const made = {
        id: String((count += 1)).padStart(32, '0'),
        opened_at: new Date().toISOString(),
      }
      open.set(made.id, { ...made, said: 'shop $ ', listeners: new Set() })
      json(201, made)
    } else if (!one) res.writeHead(204).end()
    else if (method === 'GET')
      listen(res, one, Number(url.searchParams.get('start')))
    else {
      const { typed } = body ? JSON.parse(body) : { typed: 'exit\r' }
      res.writeHead(204).end()
      if (typed) type(one, id, typed)
    }
    return true
  }
}
