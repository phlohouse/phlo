/** Which actions an agent may do at once, has to ask for, or never does. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { HostProgress } from '@/components/host/change-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { SearchInput } from '@/components/ui/input'
import { Notice, Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { ListPad } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import { saveAgentLevels } from '@/lib/data/api/requests'
import { useFollowedJob } from '@/lib/use-followed-job'
import { counted, errorWords } from '@/lib/words'
import type { Column } from '@/components/ui/table'
import type { AgentAction, AgentLevel } from '@/lib/data/api/requests'
import type { Env } from '@/lib/data/types'

const levels: Array<{ value: AgentLevel; label: string }> = [
  { value: 'auto', label: 'Runs at once' },
  { value: 'ask', label: 'A person approves' },
  { value: 'never', label: 'Never' },
]
const without = levels.filter(({ value }) => value !== 'auto')
const labelOf = (level: AgentLevel) =>
  levels.find(({ value }) => value === level)?.label

type Draft = Partial<Record<string, AgentLevel>>
const everywhere = 'Everything'
const changed = 'Changed from the default'

function useSaving(env: Env, onSaved: () => void) {
  const router = useRouter()
  const [id, setId] = React.useState<string | null>(null)
  const [asking, setAsking] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [over, setOver] = React.useState(false)
  const { job, away } = useFollowedJob(env, id, () => {
    setOver(true)
    void router.invalidate()
  })
  React.useEffect(() => {
    if (over && job?.state === 'done') onSaved()
    // Once for each job, whatever else the page draws.
  }, [over, job?.id, job?.state])
  const save = async (draft: Draft) => {
    setAsking(true)
    setError(null)
    setOver(false)
    try {
      const { id: started } = await saveAgentLevels({
        data: { env, levels: draft as Record<string, AgentLevel> },
      })
      setId(started)
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setAsking(false)
    }
  }
  return { save, job, away, error, busy: asking || (id !== null && !over) }
}

export function Permissions({
  env,
  actions,
  admin,
}: {
  env: Env
  actions: Array<AgentAction>
  /** Whether they may change it. */
  admin: boolean
}) {
  const [words, setWords] = React.useState('')
  const [area, setArea] = React.useState(everywhere)
  const [draft, setDraft] = React.useState<Draft>({})
  const saving = useSaving(env, () => setDraft({}))
  const levelOf = ({ name, level }: AgentAction) => draft[name] ?? level
  const wanted = words.trim().toLowerCase()
  const shown = actions.filter(
    (action) =>
      (area === everywhere ||
        (area === changed
          ? levelOf(action) !== 'ask'
          : action.area === area)) &&
      [action.title, action.does, action.name]
        .join(' ')
        .toLowerCase()
        .includes(wanted),
  )
  const areas = [...new Set(actions.map((action) => action.area))].sort()
  const count = Object.keys(draft).length
  const choose = ({ name, level }: AgentAction, next: AgentLevel) => {
    const { [name]: _, ...rest } = draft
    setDraft(next === level ? rest : { ...rest, [name]: next })
  }
  const columns: Array<Column<AgentAction>> = [
    {
      key: 'title',
      head: 'Action',
      heads: true,
      wrap: true,
      cell: (action) => (
        <span className="flex flex-col py-1">
          <span className="flex flex-wrap items-center gap-2 font-medium">
            {action.title}
            {action.ends ? (
              <Badge variant="warn" size="sm">
                Deletes, stops or replaces something
              </Badge>
            ) : null}
          </span>
          <span className="text-[12.5px] text-muted-foreground">
            {action.does.replaceAll('`', '')}
          </span>
        </span>
      ),
    },
    {
      key: 'level',
      head: 'When an agent asks',
      width: '230px',
      phone: 'line',
      cell: (action) =>
        admin ? (
          <Select
            size="sm"
            aria-label={`When an agent asks: ${action.title}`}
            value={levelOf(action)}
            options={action.may_be_auto ? levels : without}
            disabled={saving.busy}
            onValueChange={(next) => choose(action, next)}
          />
        ) : (
          labelOf(action.level)
        ),
    },
  ]
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <ListPad className="flex flex-wrap items-center gap-2 border-b border-line">
        <Select
          aria-label="Which actions"
          className="w-56"
          value={area}
          options={[everywhere, changed, ...areas].map((value) => ({
            value,
            label: value,
          }))}
          onValueChange={setArea}
        />
        <SearchInput
          aria-label="Find an action"
          placeholder="Find an action"
          className="w-64"
          value={words}
          onChange={({ target }) => setWords(target.value)}
        />
        <Said className="basis-full @two/page:basis-auto">
          {admin
            ? 'Passwords, access, files and what someone has to sign always wait for a person.'
            : 'Only an admin can change this.'}
        </Said>
      </ListPad>
      <Outcome {...saving} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <DataTable
          label="What agents may do"
          columns={columns}
          groups={areas
            .map((name) => ({
              key: name,
              title: name,
              rows: shown.filter((action) => action.area === name),
            }))
            .filter(({ rows }) => rows.length)}
          rowKey={({ name }) => name}
          frameless
          stacks
          empty="No action fits."
        />
      </div>
      {count ? (
        <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-line bg-sunken px-3 py-2 text-[13px]">
          <span className="mr-auto font-medium" role="status">
            {counted(count, 'change')} not saved
          </span>
          <Button
            variant="outline"
            disabled={saving.busy}
            onClick={() => setDraft({})}
          >
            Discard
          </Button>
          <Button
            disabled={saving.busy}
            onClick={() => void saving.save(draft)}
          >
            {saving.busy ? 'Saving' : 'Save'}
          </Button>
        </div>
      ) : null}
    </div>
  )
}

function Outcome({
  job,
  away,
  error,
}: Pick<ReturnType<typeof useSaving>, 'job' | 'away' | 'error'>) {
  if (error)
    return (
      <Notice tone="bad" strip>
        {error}
      </Notice>
    )
  return job && (job.state !== 'done' || job.said) ? (
    <ListPad className="flex flex-col gap-2 border-b border-line">
      <HostProgress
        job={job}
        away={away}
        doing="Saving it"
        done="It is saved."
      />
    </ListPad>
  ) : null
}
