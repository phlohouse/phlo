/** Where someone who was invited takes the role that waits for them. */
import * as React from 'react'
import { createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { Button, buttonVariants } from '@/components/ui/button'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Heading } from '@/components/ui/heading'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { rolesInWords } from '@/lib/access'
import { acceptInvitation } from '@/lib/data/api/admin'
import { errorWords } from '@/lib/words'

export const Route = createFileRoute('/join')({
  validateSearch: z.object({
    invitation: z.string().optional().catch(undefined),
  }),
  head: () => ({
    meta: [
      { title: 'Join the lakehouse · phlo' },
      // The address holds the invitation. Nobody else needs to know it.
      { name: 'referrer', content: 'no-referrer' },
    ],
  }),
  component: JoinPage,
})

function JoinPage() {
  const { invitation = '' } = Route.useSearch()
  const [token, setToken] = React.useState(invitation)
  const [roles, setRoles] = React.useState<Array<string>>()
  const [error, setError] = React.useState<string>()
  const [busy, setBusy] = React.useState(false)
  const join = async (event: React.FormEvent) => {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(undefined)
    try {
      const member = await acceptInvitation({ data: { token } })
      setRoles(member.roles)
    } catch (cause) {
      setError(errorWords(cause))
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className="flex min-h-dvh items-center justify-center bg-background p-4">
      <div className="flex w-full max-w-[420px] flex-col gap-4 rounded-xl border border-border-card bg-card p-5 text-[13px]">
        {roles ? (
          <>
            <Heading level={1}>You are in</Heading>
            <p className="m-0">Your role here: {rolesInWords(roles)}.</p>
            {/* A full load, so that nothing remembers who you were before. */}
            <a href="/" className={buttonVariants()}>
              Open the lakehouse
            </a>
          </>
        ) : (
          <form
            className="flex flex-col gap-4"
            onSubmit={(event) => void join(event)}
          >
            <Heading level={1}>Join the lakehouse</Heading>
            <p className="m-0 text-text-2">
              Someone invited you. The invitation works once, for the email
              address it was made for.
            </p>
            {invitation ? null : (
              <Field>
                <FieldLabel>Your invitation</FieldLabel>
                <Input
                  required
                  autoComplete="off"
                  value={token}
                  onChange={(event) => setToken(event.target.value)}
                />
                <FieldDescription>
                  The last part of the link you were sent.
                </FieldDescription>
              </Field>
            )}
            {error ? <Said tone="bad">{error}</Said> : null}
            <Button type="submit" disabled={busy || token.trim().length < 20}>
              {busy ? 'Joining' : 'Join'}
            </Button>
          </form>
        )}
      </div>
    </main>
  )
}
