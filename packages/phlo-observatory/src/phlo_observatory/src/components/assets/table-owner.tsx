/** Who looks after a table, and the way to name someone where that shows. */
import * as React from 'react'
import { getRouteApi } from '@tanstack/react-router'
import { saveDescriptions } from '@/lib/data/api/assistant'
import { getTables } from '@/lib/data/api/tables'
import { ownerName, tableName } from '@/lib/words'
import { Named } from '@/components/assets/named'
import { SayForm } from '@/components/assets/say-form'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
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
}) => <TableOwner env={env} table={table.asset_id} owner={table.owner} />

export function TableOwner({ env, table, owner }: OwnerProps) {
  return (
    <NamedOwner
      env={env}
      about={table}
      name={tableName(table)}
      title="Who looks after this table?"
      note="phlo keeps it in the project’s files, in descriptions/."
      owner={owner}
      canName={useActionPermission('v1_descriptions_save').allowed}
      save={(said) =>
        saveDescriptions({ data: { env, asset_id: table, owner: said } })
      }
    />
  )
}

type NamedProps = {
  env: Env
  /** What it is about, and its name for people who listen to the page. */
  about: string
  name: string
  title: string
  note?: string
  owner: string | null
  canName: boolean
  /** Keeps a name. An empty one takes the owner off. */
  save: (name: string) => Promise<SavedWords | null>
}

/** Who looks after something, and the way to name someone. */
export function NamedOwner(props: NamedProps) {
  const { name, owner, canName } = props
  return (
    <Named
      what="owner"
      name={name}
      value={owner ? <span title={owner}>{ownerName(owner)}</span> : null}
      missing={<span className="text-warn-ink">Nobody yet</span>}
      choose="Choose an owner"
      canChange={canName}
      form={(onClose) => <OwnerForm {...props} onClose={onClose} />}
    />
  )
}

/** Who looks after tables already, to choose from. Someone can still type while they load. */
function useOwners(env: Env) {
  const [owners, setOwners] = React.useState<Array<string>>([])
  React.useEffect(() => {
    let wanted = true
    getTables({ data: { env, limit: 1000 } }).then(
      (page) => {
        if (wanted)
          setOwners(
            [
              ...new Set(page.items.flatMap((table) => table.owner ?? [])),
            ].sort(),
          )
      },
      () => undefined,
    )
    return () => {
      wanted = false
    }
  }, [env])
  return owners
}

function OwnerForm({
  env,
  about,
  title,
  note,
  owner,
  save,
  onClose,
}: NamedProps & { onClose: () => void }) {
  const { me } = getRouteApi('/_app').useLoaderData()
  const myself = me.email ?? me.subject
  const owners = useOwners(env)
  const list = React.useId()
  const [name, setName] = React.useState(owner ?? '')
  const wanted = name.trim()
  return (
    <SayForm
      title={title}
      about={about}
      ready={Boolean(wanted) && wanted !== owner}
      save={() => save(wanted)}
      off={
        owner
          ? { label: 'Take the owner off', save: () => save('') }
          : undefined
      }
      onClose={onClose}
    >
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
          {owners.map((each) => (
            <option key={each} value={each} />
          ))}
        </datalist>
        {note ? <FieldDescription>{note}</FieldDescription> : null}
      </Field>
    </SayForm>
  )
}
