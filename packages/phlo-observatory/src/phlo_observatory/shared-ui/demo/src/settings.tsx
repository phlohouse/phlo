/** A form that is kept, and says so. */
import * as React from 'react'
import {
  Button,
  CheckLine,
  Input,
  Labelled,
  PageBody,
  PageHeader,
  Said,
  Segmented,
  Select,
  Switch,
} from '@phlohouse/ui'
import { saveSettings, useSettings } from './data'

const units = [
  { value: 'metric', label: 'Kilos' },
  { value: 'imperial', label: 'Pounds' },
] as const
const places = [
  { value: 'home', label: 'At home' },
  { value: 'plot', label: 'On the plot' },
]

export function SettingsPage() {
  const settings = useSettings()
  const [draft, setDraft] = React.useState(settings)
  const [saved, setSaved] = React.useState(false)
  const change = (part: Partial<typeof draft>) => {
    setDraft({ ...draft, ...part })
    setSaved(false)
  }
  return (
    <>
      <PageHeader title="Settings" />
      <PageBody>
        <form
          className="flex max-w-md flex-col gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            saveSettings(draft)
            setSaved(true)
          }}
        >
          <Labelled label="Name">
            <Input
              required
              value={draft.name}
              onChange={(event) => change({ name: event.target.value })}
            />
          </Labelled>
          <Labelled label="Where the tools are">
            <Select
              options={places}
              value={draft.tools}
              onValueChange={(tools) => change({ tools })}
            />
          </Labelled>
          <Segmented
            aria-label="Weights"
            className="self-start"
            value={draft.units}
            onValueChange={(value) => change({ units: value })}
            options={units}
          />
          <CheckLine
            checked={draft.remind}
            onCheckedChange={(remind) => change({ remind })}
          >
            Remind me to water
          </CheckLine>
          <span className="flex items-center gap-2 text-[13px]">
            <Switch
              aria-label="Tell me about frost"
              checked={draft.frost}
              onCheckedChange={(frost) => change({ frost })}
            />
            Tell me about frost
          </span>
          <div className="flex items-center gap-3">
            <Button type="submit">Save</Button>
            <Said tone="ok">{saved ? 'Saved.' : null}</Said>
          </div>
        </form>
      </PageBody>
    </>
  )
}
