/** The parts of the package that the other pages don't use, next to each other. */
import {
  Badge,
  Button,
  Fold,
  Notice,
  PageBody,
  PageHeader,
  ProgressBar,
  Said,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  Tooltip,
} from '@phlohouse/ui'

const looks = [
  'default',
  'outline',
  'secondary',
  'ghost',
  'destructive',
] as const
const tones = ['neutral', 'info', 'ok', 'warn', 'bad', 'outline'] as const

export function Parts() {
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
        <Tabs defaultValue="now">
          <TabsList>
            <TabsTrigger value="now">Now</TabsTrigger>
            <TabsTrigger value="later">Later</TabsTrigger>
          </TabsList>
          <TabsContent value="now" className="p-3 text-[13px]">
            Pick the beans.
          </TabsContent>
          <TabsContent value="later" className="p-3 text-[13px]">
            Sow the broad beans.
          </TabsContent>
        </Tabs>
        <Tooltip content="It opens at eight">
          <Button variant="outline" className="self-start">
            Greenhouse
          </Button>
        </Tooltip>
      </PageBody>
    </>
  )
}
