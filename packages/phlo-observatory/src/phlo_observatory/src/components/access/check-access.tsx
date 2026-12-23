/** Asks the rules whether you may do one thing. */
import * as React from 'react'
import { Button } from '@/components/ui/button'
import { Labelled } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { checkMyPermission } from '@/lib/data/api/admin'
import { errorWords } from '@/lib/words'

export function CheckAccess() {
  const [said, setSaid] = React.useState<{
    tone: 'ok' | 'warn' | 'bad'
    text: string
  }>()
  const [busy, setBusy] = React.useState(false)
  const check = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (busy) return
    const values = new FormData(event.currentTarget)
    const of = (name: string) => String(values.get(name)).trim()
    setBusy(true)
    setSaid(undefined)
    try {
      const { allowed } = await checkMyPermission({
        data: {
          action: of('action'),
          resourceType: of('type'),
          resourceId: of('id'),
        },
      })
      setSaid(
        allowed
          ? { tone: 'ok', text: 'Yes, a rule allows you this.' }
          : { tone: 'warn', text: 'No, none of the rules allow you this.' },
      )
    } catch (cause) {
      setSaid({ tone: 'bad', text: errorWords(cause) })
    } finally {
      setBusy(false)
    }
  }
  return (
    <form
      className="flex flex-col gap-2"
      onChange={() => setSaid(undefined)}
      onSubmit={(event) => void check(event)}
    >
      <Labelled label="May I do">
        <Input name="action" required placeholder="dataset.query" />
      </Labelled>
      <Labelled label="to a">
        <Input name="type" required placeholder="dataset" />
      </Labelled>
      <Labelled label="called">
        <Input name="id" required placeholder="sales.orders" />
      </Labelled>
      <Button
        type="submit"
        variant="outline"
        disabled={busy}
        className="self-start"
      >
        {busy ? 'Checking' : 'Check'}
      </Button>
      {said ? <Said tone={said.tone}>{said.text}</Said> : null}
    </form>
  )
}
