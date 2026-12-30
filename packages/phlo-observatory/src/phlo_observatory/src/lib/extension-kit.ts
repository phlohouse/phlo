/**
 * What a page that another package brings can use, as `@phlo/observatory`.
 *
 * Such a page is built apart from Observatory, and gets these parts while it runs. So it looks
 * the same as every other page, and works on the same router. Taking something out of here
 * breaks the pages of installed packages: raise `observatory_min` in theirs then.
 */
export { PageTitle } from '@/components/activity/panel'
export { InOrder, Quiet } from '@/components/file-tables/path'
export { PickFile, fileProblem } from '@/components/file-tables/pick-file'
export { useActionPermission } from '@/components/phlo/action-availability'
export { ActionButton } from '@/components/phlo/action-button'
export { PageBody, PageHeader } from '@/components/phlo/page'
export {
  EmptyState,
  Missing,
  PageSkeleton,
  PanelUnavailable,
} from '@/components/phlo/states'
export { Mono } from '@/components/phlo/status'
export { Button, buttonVariants } from '@/components/ui/button'
export {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
export { FactStrip, Facts } from '@/components/ui/facts'
export { Label } from '@/components/ui/field'
export { Input, Textarea } from '@/components/ui/input'
export { StateMark } from '@/components/ui/marks'
export {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  Tooltip,
} from '@/components/ui/menu'
export { Notice, Said } from '@/components/ui/notice'
export { Ready } from '@/components/ui/ready'
export { SidePanel } from '@/components/ui/side'
export {
  Block,
  BlockPair,
  Line,
  Lines,
  ListPad,
  ListStrip,
  Pane,
  PickHeader,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
export { DataTable, RowButton, rowLinkClass } from '@/components/ui/table'
export { Segmented } from '@/components/ui/toggle-group'
export { leadsTo } from '@/lib/added-pages'
export { query } from '@/lib/data/api/client'
export { getTableAbout } from '@/lib/data/api/tables'
export { suggestedName } from '@/lib/file-tables'
export { apiFile, askApi, base64, given } from '@/lib/package-api'
export { usePane, usePanes } from '@/lib/panes/context'
export { useTheme } from '@/lib/theme'
export { ago, dayAndClock, moment, useTimeZone } from '@/lib/time'
export { readAgain, useRead } from '@/lib/use-read'
export { useRefresh } from '@/lib/use-refresh'
export { cn } from '@/lib/utils'
export { counted, errorWords, listed, number } from '@/lib/words'
export type { FileKind } from '@/components/file-tables/pick-file'
export type { MarkTone } from '@/components/ui/marks'
export type { Column } from '@/components/ui/table'
export type { TableAbout } from '@/lib/data/api/tables'
export type { Answer } from '@/lib/package-api'
