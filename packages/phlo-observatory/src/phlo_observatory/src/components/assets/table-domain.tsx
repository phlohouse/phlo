/** Which domain a table belongs to, and the way to change that where it shows. */
import * as React from 'react'
import { saveDescriptions } from '@/lib/data/api/assistant'
import { getTables } from '@/lib/data/api/tables'
import { NO_DOMAIN } from '@/lib/domains'
import { tableName } from '@/lib/words'
import { Named } from '@/components/assets/named'
import { SayForm } from '@/components/assets/say-form'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import type { Env } from '@/lib/data/types'

type DomainProps = {
  env: Env
  table: string
  /** Null while phlo can't tell and nobody said it. */
  domain: string | null
  /** Whether a person wrote it, and phlo did not find it. */
  said: boolean
}

export function TableDomain(props: DomainProps) {
  const { table, domain } = props
  return (
    <Named
      what="domain"
      name={tableName(table)}
      value={domain === null ? null : <span>{domain}</span>}
      missing={<span className="text-muted-foreground">None</span>}
      choose="Choose one"
      canChange={useActionPermission('v1_descriptions_save').allowed}
      form={(onClose) => <DomainForm {...props} onClose={onClose} />}
    />
  )
}

/** The domains that have tables, to choose from. Someone can still type while they load. */
function useDomainNames(env: Env) {
  const [names, setNames] = React.useState<Array<string>>([])
  React.useEffect(() => {
    let wanted = true
    getTables({ data: { env, limit: 1 } }).then(
      (page) => {
        if (wanted)
          setNames(
            page.domains
              .map(({ domain }) => domain)
              .filter((name) => name !== NO_DOMAIN),
          )
      },
      () => undefined,
    )
    return () => {
      wanted = false
    }
  }, [env])
  return names
}

function DomainForm({
  env,
  table,
  domain,
  said,
  onClose,
}: DomainProps & { onClose: () => void }) {
  const names = useDomainNames(env)
  const list = React.useId()
  const [name, setName] = React.useState(domain ?? '')
  const wanted = name.trim()
  const save = (to: string) =>
    saveDescriptions({ data: { env, asset_id: table, domain: to } })
  return (
    <SayForm
      title="Which domain is this table in?"
      about={table}
      ready={Boolean(wanted) && wanted !== domain}
      save={() => save(wanted)}
      off={
        said ? { label: 'Let phlo find it', save: () => save('') } : undefined
      }
      onClose={onClose}
    >
      <Field>
        <FieldLabel>Domain</FieldLabel>
        <Input
          list={list}
          maxLength={60}
          value={name}
          placeholder="Such as Sales"
          onChange={(event) => setName(event.target.value)}
        />
        <datalist id={list}>
          {names.map((each) => (
            <option key={each} value={each} />
          ))}
        </datalist>
        <FieldDescription>
          Tables built only from this one go with it, unless they have a domain
          of their own. phlo keeps what you write in the project’s files, in
          descriptions/.
        </FieldDescription>
      </Field>
    </SayForm>
  )
}
