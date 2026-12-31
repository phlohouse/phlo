/** The beds, with the picked one beside them. The address says which. */
import * as React from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import {
  Block,
  Button,
  DataTable,
  EmptyState,
  FactStrip,
  ListStrip,
  Marks,
  PageBody,
  PageHeader,
  PickHeader,
  PickLine,
  PickLines,
  SearchInput,
  Split,
  StateMark,
  rowLinkClass,
  usePicked,
} from '@phlohouse/ui'
import { beds } from './data'
import type { Column } from '@phlohouse/ui'
import type { Bed } from './data'

const columns: Array<Column<Bed['plants'][number]>> = [
  {
    key: 'plant',
    head: 'Plant',
    heads: true,
    cell: ({ plant }) => (
      <Link to={`/harvest?plant=${plant}`} className={rowLinkClass}>
        {plant}
      </Link>
    ),
  },
  { key: 'rows', head: 'Rows', cell: ({ rows }) => rows, kind: 'number' },
  { key: 'sown', head: 'Sown', cell: ({ sown }) => sown },
]

export function Beds() {
  const { id } = useParams()
  const navigate = useNavigate()
  const [search, setSearch] = React.useState('')
  const [watered, setWatered] = React.useState<ReadonlyArray<string>>([])
  const found = beds
    .filter(({ name }) => name.toLowerCase().includes(search.toLowerCase()))
    .map((bed) =>
      watered.includes(bed.id)
        ? {
            ...bed,
            tone: 'ok' as const,
            says: 'Watered just now.',
            watered: 'now',
          }
        : bed,
    )
  const {
    row: bed,
    previous,
    next,
  } = usePicked(
    found,
    (one) => one.id,
    id,
    (to) => void navigate(`/beds/${to}`),
  )
  return (
    <>
      <PageHeader title="Beds" meta="Ten days of watering" />
      <Split
        name="beds"
        picked={id !== undefined}
        list={
          <>
            <div className="border-b border-line p-2">
              <SearchInput
                aria-label="Find a bed"
                placeholder="Find a bed"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </div>
            <ListStrip title="All beds">{found.length}</ListStrip>
            <PickLines label="Beds">
              {found.map((one) => (
                <PickLine
                  key={one.id}
                  mark={<StateMark tone={one.tone} />}
                  title={one.name}
                  marks={
                    <Marks
                      label={`${one.name}, the last ten days`}
                      marks={one.marks}
                      places={10}
                    />
                  }
                  when={one.watered}
                  picked={one.id === bed?.id}
                  onPick={() => void navigate(`/beds/${one.id}`)}
                >
                  {one.says}
                </PickLine>
              ))}
            </PickLines>
          </>
        }
        detail={
          bed ? (
            <>
              <PickHeader
                mark={<StateMark tone={bed.tone} />}
                title={bed.name}
                previous={previous}
                next={next}
                onBack={() => void navigate('/')}
                actions={
                  <Button
                    disabled={watered.includes(bed.id)}
                    onClick={() => setWatered([...watered, bed.id])}
                  >
                    Water it
                  </Button>
                }
              >
                {bed.says}
              </PickHeader>
              <FactStrip
                items={[
                  ['Last watered', bed.watered],
                  ['Plants', bed.plants.length],
                  ['Soil', 'Loam'],
                ]}
              />
              <Block title="What grows here" flush>
                <DataTable
                  label={`Plants in ${bed.name}`}
                  columns={columns}
                  rows={bed.plants}
                  rowKey={({ plant }) => plant}
                  frameless
                />
              </Block>
            </>
          ) : (
            <PageBody>
              <EmptyState title="There is no such bed" />
            </PageBody>
          )
        }
      />
    </>
  )
}
