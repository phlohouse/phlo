/** A check someone writes themselves: a column, what must be true of it, and a value. */
import * as React from 'react'
import { checkWords } from '@/lib/file-tables'
import { Panel } from '@/components/activity/panel'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Quiet } from './path'
import type { FileColumn, TableCheck } from '@/lib/data/api/file-tables'
import type { Things } from '@/lib/file-tables'

type Rule = TableCheck['rule']

const ruleNames: Record<Rule, string> = {
  required: 'is always filled in',
  unique: 'never appears twice',
  minimum: 'is never below',
  maximum: 'is never above',
  one_of: 'is one of',
}

const rulesFor = (type: FileColumn['type']): Array<Rule> => [
  'required',
  'unique',
  ...(type === 'integer' || type === 'number'
    ? (['minimum', 'maximum'] as const)
    : []),
  ...(type === 'string' ? (['one_of'] as const) : []),
]

function valueFor(rule: Rule, text: string): TableCheck['value'] | undefined {
  if (rule === 'required' || rule === 'unique') return null
  if (rule === 'one_of') {
    const values = [
      ...new Set(
        text
          .split(',')
          .map((item) => item.trim())
          .filter(Boolean),
      ),
    ]
    return values.length ? values : undefined
  }
  const value = Number(text)
  return text.trim() && Number.isFinite(value) ? value : undefined
}

const select =
  'h-9 rounded-lg border border-input bg-card px-2.5 text-[13px] focus-visible:border-primary focus-visible:ring-3 focus-visible:ring-primary-soft focus-visible:outline-none'

export function AddCheck({
  columns,
  words,
  onAdd,
  onCancel,
}: {
  columns: Array<FileColumn>
  words: Things
  onAdd: (check: TableCheck) => void
  onCancel: () => void
}) {
  const [name, setName] = React.useState(columns[0]?.name ?? '')
  const [picked, setRule] = React.useState<Rule>('required')
  const [text, setText] = React.useState('')
  const column = columns.find((item) => item.name === name)
  const rules = rulesFor(column?.type ?? 'string')
  const rule = rules.includes(picked) ? picked : 'required'
  const value = valueFor(rule, text)
  const check = value === undefined ? null : { column: name, rule, value }
  return (
    <Panel>
      <form
        className="flex flex-col gap-3 p-4"
        onSubmit={(event) => {
          event.preventDefault()
          if (check) onAdd(check)
        }}
      >
        <div className="flex flex-wrap items-center gap-2.5">
          <select
            aria-label="Column"
            value={name}
            onChange={(event) => setName(event.target.value)}
            className={select}
          >
            {columns.map((item) => (
              <option key={item.name}>{item.name}</option>
            ))}
          </select>
          <select
            aria-label="What must be true"
            value={rule}
            onChange={(event) => setRule(event.target.value as Rule)}
            className={select}
          >
            {rules.map((item) => (
              <option key={item} value={item}>
                {ruleNames[item]}
              </option>
            ))}
          </select>
          {rule === 'required' || rule === 'unique' ? null : (
            <Input
              aria-label={rule === 'one_of' ? 'The values' : 'The number'}
              value={text}
              inputMode={rule === 'one_of' ? 'text' : 'decimal'}
              placeholder={rule === 'one_of' ? 'GB, US, DE' : '0'}
              onChange={(event) => setText(event.target.value)}
              className="w-[180px]"
            />
          )}
        </div>
        <Quiet>
          {check
            ? `${checkWords(check, words)}.`
            : rule === 'one_of'
              ? 'Write the values with commas between them.'
              : 'Write a number.'}
        </Quiet>
        <div className="flex gap-2">
          <Button type="submit" disabled={!check}>
            Add it
          </Button>
          <Button type="button" variant="outline" onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  )
}
