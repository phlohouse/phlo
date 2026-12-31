/** Every harvest: thousands of rows to search, sort and open, and a form to add one. */
import * as React from 'react'
import { PlusIcon } from 'lucide-react'
import { useSearchParams } from 'react-router'
import {
  Button,
  CheckLine,
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  Field,
  FieldDescription,
  FieldError,
  FieldLabel,
  Input,
  PageBody,
  PageHeader,
  RowButton,
  Said,
  SearchInput,
  Select,
  Textarea,
  VirtualTable,
} from '@phlohouse/ui'
import { addHarvest, plants, useHarvests, useSettings, weight } from './data'
import type { Column } from '@phlohouse/ui'
import type { Harvest } from './data'

const every = [
  { value: 'all', label: 'Every plant' },
  ...plants.map(({ plant }) => ({ value: plant, label: plant })),
]
const orders = [
  { value: 'newest', label: 'Newest first' },
  { value: 'heaviest', label: 'Heaviest first' },
]

export function Harvests() {
  const all = useHarvests()
  const { units } = useSettings()
  const [params, setParams] = useSearchParams()
  const [open, setOpen] = React.useState<number>()
  const [said, setSaid] = React.useState('')
  const plant = params.get('plant') ?? 'all'
  const order = params.get('order') ?? 'newest'
  const words = (params.get('q') ?? '').toLowerCase()
  const set = (name: string, value: string, usual: string) =>
    setParams(
      (now) => {
        if (value === usual) now.delete(name)
        else now.set(name, value)
        return now
      },
      { replace: true },
    )
  const rows = React.useMemo(() => {
    const found = all.filter(
      (one) =>
        (plant === 'all' || one.plant === plant) &&
        `${one.plant} ${one.bed} ${one.who} ${one.note}`
          .toLowerCase()
          .includes(words),
    )
    return order === 'heaviest'
      ? found.toSorted((a, b) => b.kilos - a.kilos)
      : found
  }, [all, plant, order, words])
  const columns: Array<Column<Harvest>> = [
    {
      key: 'day',
      head: 'Day',
      width: '120px',
      heads: true,
      cell: ({ id, day }) => (
        <RowButton
          aria-expanded={open === id}
          onClick={() => setOpen(open === id ? undefined : id)}
        >
          {day}
        </RowButton>
      ),
    },
    { key: 'plant', head: 'Plant', cell: (one) => one.plant },
    { key: 'bed', head: 'Bed', cell: (one) => one.bed },
    { key: 'who', head: 'Who', cell: (one) => one.who },
    {
      key: 'weight',
      head: 'Weight',
      kind: 'number',
      width: '100px',
      cell: ({ kilos }) => weight(kilos, units),
    },
  ]
  return (
    <>
      <PageHeader
        title="Every harvest"
        meta={`${rows.length.toLocaleString('en-GB')} of ${all.length.toLocaleString('en-GB')}`}
        actions={<AddHarvest onAdded={setSaid} />}
      />
      <PageBody>
        <div className="flex flex-wrap gap-2">
          <SearchInput
            aria-label="Find a harvest"
            placeholder="Plant, bed, person or note"
            className="max-w-xs"
            defaultValue={words}
            onChange={(event) => set('q', event.target.value, '')}
          />
          <Select
            aria-label="Plant"
            options={every}
            value={plant}
            onValueChange={(value) => set('plant', value, 'all')}
            className="w-40"
          />
          <Select
            aria-label="Order"
            options={orders}
            value={order}
            onValueChange={(value) => set('order', value, 'newest')}
            className="w-40"
          />
        </div>
        <Said tone="ok">{said}</Said>
        <VirtualTable
          // Other rows start at the top again.
          key={params.toString()}
          label="Every harvest"
          columns={columns}
          rows={rows}
          fills
          options={{
            count: rows.length,
            getItemKey: (index) => rows[index].id,
            estimateSize: () => 25,
            overscan: 20,
          }}
          detail={(one) =>
            one.id === open ? one.note || 'Nothing was noted.' : null
          }
          empty="No harvest fits that."
        />
      </PageBody>
    </>
  )
}

const today = () => new Date().toISOString().slice(0, 10)

function AddHarvest({ onAdded }: { onAdded: (said: string) => void }) {
  const [open, setOpen] = React.useState(false)
  const [errors, setErrors] = React.useState<{ kilos?: string; day?: string }>(
    {},
  )
  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const text = (name: string) => String(form.get(name) ?? '').trim()
    const kilos = Number(text('kilos'))
    const wrong = {
      ...(!(kilos > 0) && { kilos: 'Say how much it weighed, such as 1.5.' }),
      ...((!text('day') || text('day') > today()) && {
        day: 'Pick today or a day before it.',
      }),
    }
    setErrors(wrong)
    if (Object.keys(wrong).length) return
    addHarvest({
      day: text('day'),
      plant: text('plant'),
      kilos,
      who: form.has('mine') ? 'Sam Field' : 'Someone else',
      note: text('note'),
    })
    onAdded(`Added ${kilos} kg of ${text('plant').toLowerCase()}.`)
    setOpen(false)
  }
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        setErrors({})
      }}
    >
      <DialogTrigger render={<Button />}>
        <PlusIcon /> Add a harvest
      </DialogTrigger>
      <DialogContent render={<form noValidate onSubmit={submit} />}>
        <DialogHeader>
          <DialogTitle>Add a harvest</DialogTitle>
          <DialogDescription>It goes to the top of the list.</DialogDescription>
        </DialogHeader>
        <DialogBody>
          <Field>
            <FieldLabel>Plant</FieldLabel>
            <Select
              name="plant"
              options={every.slice(1)}
              defaultValue="Tomatoes"
            />
          </Field>
          <Field invalid={Boolean(errors.kilos)}>
            <FieldLabel>Weight</FieldLabel>
            <Input name="kilos" inputMode="decimal" />
            <FieldDescription>In kilos.</FieldDescription>
            <FieldError>{errors.kilos}</FieldError>
          </Field>
          <Field invalid={Boolean(errors.day)}>
            <FieldLabel>Day</FieldLabel>
            <Input name="day" type="date" defaultValue={today()} />
            <FieldError>{errors.day}</FieldError>
          </Field>
          <Field>
            <FieldLabel optional>Note</FieldLabel>
            <Textarea name="note" rows={3} />
          </Field>
          <CheckLine name="mine" defaultChecked>
            I picked it myself
          </CheckLine>
        </DialogBody>
        <DialogFooter>
          <DialogClose render={<Button variant="outline" />}>
            Cancel
          </DialogClose>
          <Button type="submit">Add it</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
