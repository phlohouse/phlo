/** Who looks after a table, and the way to name someone where that shows. */
import * as React from 'react'
import { getRouteApi, useRouter } from '@tanstack/react-router'
import { PencilIcon } from 'lucide-react'
import { saveDescriptions } from '@/lib/data/api/assistant'
import { getTables } from '@/lib/data/api/tables'
import { errorWords, tableName, teamName } from '@/lib/words'
import { SavedNote } from '@/components/ask/wording'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import type { SavedWords } from '@/lib/data/api/assistant'
import type { TableAbout } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

type OwnerProps = {
  env: Env
  table: string
  /** As the project has it, or null while nobody is named. */
  owner: string | null
}

/** The same, from what a page knows about the table. */
export const OwnerOf = ({
  env,
  about: { table },
}: {
  env: Env
  about: TableAbout
}) => (
  <TableOwner
    env={env}
    table={table.asset_id}
    owner={table.owned ? table.team : null}
  />
)

export function TableOwner(props: OwnerProps) {
  const { table, owner } = props
  const [open, setOpen] = React.useState(false)
  const canName = useActionPermission('v1_descriptions_save').allowed
  return (
    <span className="inline-flex max-w-full flex-wrap items-center gap-x-2">
      {owner ? (
        <span title={owner}>{teamName(owner)}</span>
      ) : (
        <span className="text-warn-ink">Nobody yet</span>
      )}
      {!canName ? null : owner ? (
        <Button
          size="icon-xs"
          variant="ghost"
          className="-my-1"
          aria-label={`Change the owner of ${tableName(table)}`}
          onClick={() => setOpen(true)}
        >
          <PencilIcon />
        </Button>
      ) : (
        <Button
          variant="link"
          className="text-[length:inherit]"
          onClick={() => setOpen(true)}
        >
          Choose an owner
        </Button>
      )}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-[460px]">
          <OwnerForm {...props} onClose={() => setOpen(false)} />
        </DialogContent>
      </Dialog>
    </span>
  )
}

/** The teams that have tables, to choose from. Someone can still type while they load. */
function useTeams(env: Env) {
  const [teams, setTeams] = React.useState<Array<string>>([])
  React.useEffect(() => {
    let wanted = true
    getTables({ data: { env, limit: 1 } }).then(
      (page) => {
        if (wanted)
          setTeams(
            page.teams.map(({ team }) => team).filter((t) => t !== 'No team'),
          )
      },
      () => undefined,
    )
    return () => {
      wanted = false
    }
  }, [env])
  return teams
}

function OwnerForm({
  env,
  table,
  owner,
  onClose,
}: OwnerProps & { onClose: () => void }) {
  const router = useRouter()
  const { me } = getRouteApi('/_app').useLoaderData()
  const myself = me.email ?? me.subject
  const teams = useTeams(env)
  const list = React.useId()
  const [name, setName] = React.useState(owner ?? '')
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [saved, setSaved] = React.useState<SavedWords | null>(null)
  async function save(wanted: string) {
    setBusy(true)
    setError(null)
    try {
      const found = await saveDescriptions({
        data: { env, asset_id: table, owner: wanted, columns: {} },
      })
      await router.invalidate()
      if (found.state === 'live') onClose()
      else setSaved(found)
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setBusy(false)
    }
  }
  const wanted = name.trim()
  return (
    <form
      className="flex min-h-0 flex-col"
      onSubmit={(event) => {
        event.preventDefault()
        void save(wanted)
      }}
    >
      <DialogHeader>
        <DialogTitle>Who looks after this table?</DialogTitle>
        <DialogDescription className="[overflow-wrap:anywhere]">
          {table}
        </DialogDescription>
      </DialogHeader>
      <DialogBody>
        {saved ? (
          <SavedNote saving={{ saved, error: null }} />
        ) : (
          <>
            <Field>
              <FieldLabel>Owner</FieldLabel>
              <span className="flex gap-2">
                <Input
                  list={list}
                  maxLength={160}
                  value={name}
                  placeholder="A team or a person"
                  className="min-w-0 flex-1"
                  onChange={(event) => setName(event.target.value)}
                />
                {myself && wanted !== myself ? (
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setName(myself)}
                  >
                    Me
                  </Button>
                ) : null}
              </span>
              <datalist id={list}>
                {teams.map((team) => (
                  <option key={team} value={team} />
                ))}
              </datalist>
              <FieldDescription>
                phlo keeps it in the project’s files, in descriptions/.
              </FieldDescription>
            </Field>
            {error ? <Said tone="bad">{error}</Said> : null}
          </>
        )}
      </DialogBody>
      {saved ? null : (
        <DialogFooter>
          {owner ? (
            <Button
              type="button"
              variant="ghost"
              className="mr-auto"
              disabled={busy}
              onClick={() => void save('')}
            >
              Take the owner off
            </Button>
          ) : null}
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            disabled={busy || !wanted || wanted === (owner ?? '')}
          >
            {busy ? 'Saving…' : 'Save'}
          </Button>
        </DialogFooter>
      )}
    </form>
  )
}
