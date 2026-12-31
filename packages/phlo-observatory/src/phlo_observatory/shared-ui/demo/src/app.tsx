/** A small app that is made of the package alone: a menu, a list with details, a form and charts. */
import * as React from 'react'
import {
  BlocksIcon,
  ChartColumnIcon,
  PlusIcon,
  SettingsIcon,
  SproutIcon,
} from 'lucide-react'
import {
  AppFrame,
  Badge,
  Block,
  Button,
  CheckLine,
  ColumnBars,
  DataTable,
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  EmptyState,
  FactStrip,
  Fold,
  Input,
  Labelled,
  ListStrip,
  Marks,
  MobileAreaPages,
  MobileTabBar,
  Notice,
  PageBody,
  PageHeader,
  Panel,
  PickHeader,
  PickLine,
  PickLines,
  ProgressBar,
  Said,
  SearchInput,
  Segmented,
  Select,
  Sidebar,
  SidebarPerson,
  SidebarSection,
  Split,
  StateMark,
  Switch,
  ThemeMenuButton,
  ThemeSwitch,
  currentPage,
  sidebarLineClass,
  usePicked,
} from '@phlohouse/ui'
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
} from '@phlohouse/ui/chart'
import { Bar, BarChart, CartesianGrid, XAxis } from 'recharts'
import type { Column, Mark, MarkTone, MenuArea } from '@phlohouse/ui'

const menu: Array<MenuArea> = [
  {
    id: 'garden',
    label: 'Garden',
    Icon: SproutIcon,
    pages: [
      { label: 'Beds', to: '#/' },
      { label: 'Harvest', to: '#/harvest' },
    ],
  },
  {
    id: 'parts',
    label: 'Parts',
    Icon: BlocksIcon,
    pages: [{ label: 'Parts', to: '#/parts' }],
  },
  {
    id: 'settings',
    label: 'Settings',
    Icon: SettingsIcon,
    pages: [{ label: 'Settings', to: '#/settings' }],
  },
]

const noHash = () => '#/'
const readHash = () => window.location.hash || '#/'
function onHash(changed: () => void) {
  window.addEventListener('hashchange', changed)
  return () => window.removeEventListener('hashchange', changed)
}

const pages: Record<string, () => React.ReactNode> = {
  '#/': Beds,
  '#/harvest': Harvest,
  '#/parts': Parts,
  '#/settings': Settings,
}

export function App() {
  const address = React.useSyncExternalStore(onHash, readHash, noHash)
  const current = currentPage(menu, address)
  const Page = pages[address] ?? Beds
  const badges = {
    garden: [
      { count: 1, tone: 'bad' as const, says: '1 bed is dry', page: '#/' },
    ],
  }
  return (
    <AppFrame
      sidebar={
        <Sidebar
          menu={menu}
          current={current}
          badges={badges}
          top={<Brand />}
          bottom={
            <>
              <SidebarPerson name="Sam Field" detail="Gardener" />
              <ThemeSwitch />
            </>
          }
        >
          <SidebarSection title="Where you left off">
            <a href="#/harvest" className={sidebarLineClass}>
              <ChartColumnIcon className="size-3.5" />
              Harvest by month
            </a>
          </SidebarSection>
        </Sidebar>
      }
      top={
        <>
          <header className="flex h-14 shrink-0 items-center border-b border-line bg-card px-4 lg:hidden">
            <Brand />
            <ThemeMenuButton className="ml-auto" />
          </header>
          <MobileAreaPages menu={menu} current={current} />
        </>
      }
      bottom={<MobileTabBar menu={menu} current={current} badges={badges} />}
    >
      <Page />
    </AppFrame>
  )
}

const Brand = () => (
  <span className="flex items-center gap-2.5 px-2 py-1 text-[15px] font-semibold">
    <SproutIcon className="size-5 text-ok" />
    Allotment
  </span>
)

type Plant = { plant: string; rows: number; sown: string }
type Bed = {
  id: string
  name: string
  tone: MarkTone
  says: string
  watered: string
  marks: Array<Mark>
  plants: Array<Plant>
}

const days = (pattern: string): Array<Mark> =>
  [...pattern].map((day) =>
    day === 'x'
      ? { tone: 'bad', says: 'Dry' }
      : day === 'w'
        ? { tone: 'warn', says: 'Watered late' }
        : { tone: 'ok', says: 'Watered' },
  )

const beds: Array<Bed> = [
  {
    id: 'south',
    name: 'South bed',
    tone: 'bad',
    says: 'Dry for two days. The tomatoes come first.',
    watered: '2 days',
    marks: days('ooooowooxx'),
    plants: [
      { plant: 'Tomatoes', rows: 4, sown: '12 Mar' },
      { plant: 'Basil', rows: 1, sown: '2 Apr' },
    ],
  },
  {
    id: 'north',
    name: 'North bed',
    tone: 'ok',
    says: 'Watered this morning.',
    watered: '3 h',
    marks: days('oooooooooo'),
    plants: [
      { plant: 'Kale', rows: 6, sown: '20 Feb' },
      { plant: 'Leeks', rows: 3, sown: '1 Mar' },
      { plant: 'Chard', rows: 2, sown: '9 Mar' },
    ],
  },
  {
    id: 'glasshouse',
    name: 'Glasshouse',
    tone: 'warn',
    says: 'Warm: 31 °C at noon.',
    watered: '9 h',
    marks: days('owoowooooo'),
    plants: [{ plant: 'Cucumbers', rows: 2, sown: '28 Mar' }],
  },
]

const columns: Array<Column<Plant>> = [
  { key: 'plant', head: 'Plant', cell: ({ plant }) => plant, heads: true },
  { key: 'rows', head: 'Rows', cell: ({ rows }) => rows, kind: 'number' },
  { key: 'sown', head: 'Sown', cell: ({ sown }) => sown },
]

function Beds() {
  const [search, setSearch] = React.useState('')
  const [chosen, setChosen] = React.useState<string>()
  const found = beds.filter(({ name }) =>
    name.toLowerCase().includes(search.toLowerCase()),
  )
  const {
    row: bed,
    previous,
    next,
  } = usePicked(found, ({ id }) => id, chosen, setChosen)
  return (
    <>
      <PageHeader title="Beds" meta="1 of 3 needs water" actions={<AddBed />} />
      <Split
        name="beds"
        picked={chosen !== undefined}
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
                  onPick={() => setChosen(one.id)}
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
                onBack={() => setChosen(undefined)}
                actions={<Button>Water it</Button>}
              >
                {bed.says}
              </PickHeader>
              <FactStrip
                items={[
                  ['Last watered', `${bed.watered} ago`],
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
              <EmptyState title="No bed is called that" />
            </PageBody>
          )
        }
      />
    </>
  )
}

function AddBed() {
  return (
    <Dialog>
      <DialogTrigger render={<Button />}>
        <PlusIcon /> Add a bed
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add a bed</DialogTitle>
          <DialogDescription>You can plant in it right away.</DialogDescription>
        </DialogHeader>
        <DialogBody>
          <Labelled label="Name">
            <Input placeholder="West bed" />
          </Labelled>
        </DialogBody>
        <DialogFooter>
          <DialogClose render={<Button variant="outline" />}>
            Cancel
          </DialogClose>
          <DialogClose render={<Button />}>Add it</DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

const harvest = [
  { month: 'May', kilos: 4 },
  { month: 'Jun', kilos: 11 },
  { month: 'Jul', kilos: 23 },
  { month: 'Aug', kilos: 31 },
  { month: 'Sep', kilos: 18 },
]

function Harvest() {
  return (
    <>
      <PageHeader title="Harvest" crumbs={[{ label: 'Beds', to: '#/' }]} />
      <PageBody>
        <Panel className="p-4">
          <ChartContainer
            label="Kilos harvested by month"
            config={{ kilos: { label: 'Kilos', color: 'var(--primary)' } }}
            className="h-64 w-full"
          >
            <BarChart data={harvest}>
              <CartesianGrid vertical={false} />
              <XAxis dataKey="month" tickLine={false} axisLine={false} />
              <ChartTooltip content={<ChartTooltipContent />} />
              <Bar dataKey="kilos" fill="var(--color-kilos)" radius={3} />
            </BarChart>
          </ChartContainer>
        </Panel>
        <Panel className="p-4">
          <ColumnBars
            label="Kilos by month, without a chart library"
            bars={harvest.map(({ month, kilos }) => ({
              value: kilos,
              says: `${month}: ${kilos} kg`,
            }))}
            className="h-24"
          />
        </Panel>
      </PageBody>
    </>
  )
}

const looks = [
  'default',
  'outline',
  'secondary',
  'ghost',
  'destructive',
] as const
const tones = ['neutral', 'info', 'ok', 'warn', 'bad', 'outline'] as const

function Parts() {
  return (
    <>
      <PageHeader title="Parts" />
      <PageBody>
        <div className="flex flex-wrap gap-2">
          {looks.map((look) => (
            <Button key={look} variant={look}>
              {look}
            </Button>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          {tones.map((tone) => (
            <Badge key={tone} variant={tone}>
              {tone}
            </Badge>
          ))}
        </div>
        <Notice tone="info">The greenhouse opens at eight.</Notice>
        <Notice tone="warn">Frost is coming tonight.</Notice>
        <Notice tone="bad">The pump does not answer.</Notice>
        <Said tone="ok">Saved.</Said>
        <ProgressBar label="Compost" share={0.64} bad={0.05} />
        <Fold title="More about compost">
          <p className="m-0 text-[13px]">It is ready when it smells of soil.</p>
        </Fold>
      </PageBody>
    </>
  )
}

const units = [
  { value: 'metric', label: 'Metric' },
  { value: 'imperial', label: 'Imperial' },
] as const
const places = [
  { value: 'home', label: 'At home' },
  { value: 'plot', label: 'On the plot' },
]

function Settings() {
  const [unit, setUnit] = React.useState<'metric' | 'imperial'>('metric')
  return (
    <>
      <PageHeader title="Settings" />
      <PageBody>
        <div className="flex max-w-md flex-col gap-4">
          <Labelled label="Name">
            <Input defaultValue="Allotment" />
          </Labelled>
          <Labelled label="Where the tools are">
            <Select options={places} defaultValue="home" />
          </Labelled>
          <Segmented
            aria-label="Units"
            value={unit}
            onValueChange={setUnit}
            options={units}
          />
          <CheckLine defaultChecked>Remind me to water</CheckLine>
          <span className="flex items-center gap-2 text-[13px]">
            <Switch aria-label="Tell me about frost" defaultChecked /> Tell me
            about frost
          </span>
        </div>
      </PageBody>
    </>
  )
}
