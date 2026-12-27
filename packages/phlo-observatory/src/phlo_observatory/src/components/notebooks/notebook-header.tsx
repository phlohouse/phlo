/** The top of a notebook: the open ones, its kernel, save, run and share. */
import {
  CalendarClockIcon,
  ChevronDownIcon,
  CopyIcon,
  EyeIcon,
  FilesIcon,
  GitCommitHorizontalIcon,
  LinkIcon,
  PackageIcon,
  PencilIcon,
  PlayIcon,
  PlusIcon,
  SquareIcon,
  Trash2Icon,
} from 'lucide-react'
import { CommandLine } from '@/components/activity/command-line'
import { commandsIn } from '@/lib/commands'
import { KernelMenu } from '@/components/notebooks/kernel-menu'
import { NotebookRolePicker } from '@/components/phlo/role-picker'
import { NotebookTabs } from '@/components/notebooks/notebook-tabs'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/menu'
import { cn } from '@/lib/utils'
import { Notice } from '@/components/ui/notice'
import { Heading } from '@/components/ui/heading'
import type * as React from 'react'
import type { FileAction } from '@/components/notebooks/file-dialogs'
import type { KernelPhase } from '@/components/notebooks/use-kernel'
import type { NotebookAccess } from '@/lib/data/api/notebooks'
import type { NotebookRole } from '@/lib/data/api/role'
import type { RolesOfSomeone } from '@/components/phlo/role-picker'

function ShareMenu({
  path,
  access,
  hasSchedule,
  packageCount,
  onDialog,
  onFile,
}: {
  path: string
  access: NotebookAccess
  hasSchedule: boolean
  packageCount: number
  onDialog: (dialog: 'packages' | 'schedule' | 'git') => void
  onFile: (action: FileAction | { kind: 'link'; path: string }) => void
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        className={cn(buttonVariants({ variant: 'outline' }))}
      >
        Share <ChevronDownIcon className="text-faint" />
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-60">
        <DropdownMenuItem onClick={() => onFile({ kind: 'link', path })}>
          <LinkIcon /> Copy link
        </DropdownMenuItem>
        <DropdownMenuItem
          disabled={!access.publish}
          onClick={() => onDialog('git')}
        >
          <GitCommitHorizontalIcon /> Commit to git…
        </DropdownMenuItem>
        <DropdownMenuItem
          disabled={!access.schedule}
          onClick={() => onDialog('schedule')}
        >
          <CalendarClockIcon /> {hasSchedule ? 'Edit schedule…' : 'Schedule…'}
        </DropdownMenuItem>
        <DropdownMenuItem onClick={() => onDialog('packages')}>
          <PackageIcon /> Packages…
          {packageCount ? (
            <span className="ml-auto text-xs text-muted-foreground">
              {packageCount}
            </span>
          ) : null}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuLabel>File</DropdownMenuLabel>
        <DropdownMenuItem
          disabled={!access.edit}
          onClick={() => onFile({ kind: 'rename', path })}
        >
          <PencilIcon /> Rename or move…
        </DropdownMenuItem>
        <DropdownMenuItem
          disabled={!access.edit}
          onClick={() => onFile({ kind: 'duplicate', path })}
        >
          <CopyIcon /> Duplicate…
        </DropdownMenuItem>
        <DropdownMenuItem
          disabled={!access.edit}
          onClick={() => onFile({ kind: 'delete', path })}
        >
          <Trash2Icon /> Delete…
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export function NotebookHeader({
  path,
  known,
  dirty,
  access,
  sidebar,
  phase,
  kernelId,
  env,
  saving,
  canRunAll,
  runBlocked,
  hasSchedule,
  packageCount,
  identity,
  role,
  onRole,
  onNew,
  onKernel,
  onStart,
  onSave,
  onRunAll,
  onDialog,
  onFile,
}: {
  path: string
  /** Every notebook there is. */
  known: ReadonlyArray<string>
  dirty: boolean
  access: NotebookAccess
  /** Files and catalog, shown in a popover below lg */
  sidebar: React.ReactNode
  phase: KernelPhase
  kernelId: string | null
  env: string
  saving: boolean
  canRunAll: boolean
  /** Why this notebook cannot run at all, when that is so */
  runBlocked?: string
  hasSchedule: boolean
  packageCount: number
  identity: RolesOfSomeone
  /** The role that its cells work in now */
  role: NotebookRole
  onRole: (role: string | undefined) => void
  onNew: () => void
  onKernel: (action: 'interrupt' | 'restart' | 'stop') => void
  onStart: () => void
  onSave: () => void
  onRunAll: () => void
  onDialog: (dialog: 'packages' | 'schedule' | 'git') => void
  onFile: (action: FileAction | { kind: 'link'; path: string }) => void
}) {
  return (
    <header className="flex min-h-[42px] shrink-0 flex-wrap items-center gap-x-2.5 gap-y-2 border-b border-line px-3 py-2 @two/page:flex-nowrap @two/page:py-0">
      <Heading level={1} className="mr-2">
        Notebooks
      </Heading>
      <div className="order-last flex w-full min-w-0 items-center gap-1 @two/page:order-none @two/page:w-auto @two/page:flex-1">
        <NotebookTabs env={env} active={path} known={known} />
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="New notebook"
          title="New notebook"
          disabled={!access.edit}
          onClick={onNew}
        >
          <PlusIcon />
        </Button>
      </div>
      <div className="ml-auto flex flex-wrap items-center gap-2 @two/page:shrink-0 @two/page:justify-end">
        <Popover>
          <PopoverTrigger
            className={cn(
              buttonVariants({ variant: 'outline' }),
              '@two/page:hidden',
            )}
          >
            <FilesIcon /> Browse
          </PopoverTrigger>
          <PopoverContent className="max-h-[70dvh] w-[300px] overflow-y-auto p-2.5">
            {sidebar}
          </PopoverContent>
        </Popover>
        {access.edit ? (
          <span className="hidden text-[12.5px] text-muted-foreground @7xl/page:inline">
            {dirty ? 'Not saved yet' : 'Saved'}
          </span>
        ) : (
          <Badge variant="outline" size="sm">
            <EyeIcon className="size-3" /> Read only
          </Badge>
        )}
        <NotebookRolePicker
          identity={identity}
          role={role}
          onPick={onRole}
          className="max-w-[180px] text-[12.5px] text-muted-foreground"
        />
        <KernelMenu
          env={env}
          phase={phase}
          kernelId={kernelId}
          blocked={runBlocked}
          onStart={onStart}
          onRestart={() => onKernel('restart')}
          onInterrupt={() => onKernel('interrupt')}
          onStop={() => onKernel('stop')}
        />
        <ShareMenu
          path={path}
          access={access}
          hasSchedule={hasSchedule}
          packageCount={packageCount}
          onDialog={onDialog}
          onFile={onFile}
        />
        {phase === 'busy' ? (
          <Button variant="outline" onClick={() => onKernel('interrupt')}>
            <SquareIcon className="fill-current" /> Interrupt
          </Button>
        ) : null}
        {access.edit ? (
          <Button
            variant="outline"
            disabled={!dirty || saving}
            onClick={onSave}
          >
            {saving ? 'Saving…' : 'Save'}
          </Button>
        ) : null}
        <Button
          disabled={!canRunAll}
          aria-describedby={runBlocked ? 'notebook-run-blocked' : undefined}
          onClick={onRunAll}
        >
          <PlayIcon className="fill-current" /> Run all
        </Button>
      </div>
    </header>
  )
}

/** What stands in the way of saving or running, in a line below the header. */
/** Why nothing runs here, with the command that changes that as one that can run. */
function Blocked({ why, canEdit }: { why: string; canEdit: boolean }) {
  const command = commandsIn(why).at(0)
  const still = canEdit
    ? 'You can still read and change it.'
    : 'You can still read it.'
  if (!command)
    return (
      <>
        {why} {/still|can read/.test(why) ? null : still}
      </>
    )
  return (
    <>
      {why.replace(/[^.]*$/, '').trim()} {still} Add them with:
      <div className="mt-1.5 max-w-[640px] text-foreground">
        <CommandLine command={command} />
      </div>
    </>
  )
}

export function NotebookNotices({
  saveState,
  saveError,
  runBlocked,
  canEdit,
  message,
  onReload,
}: {
  saveState: 'idle' | 'saving' | 'conflict' | 'error'
  saveError: string | null
  runBlocked?: string
  canEdit: boolean
  message: string | null
  onReload: () => void
}) {
  return (
    <>
      {saveState === 'conflict' ? (
        <Notice strip tone="bad">
          Someone changed this file since you opened it.{' '}
          <Button variant="link" onClick={onReload}>
            Reload it
          </Button>{' '}
          and your changes here are lost.
        </Notice>
      ) : null}
      {saveState === 'error' ? (
        <Notice strip tone="bad">
          Not saved. {saveError}
        </Notice>
      ) : null}
      {runBlocked ? (
        <Notice strip tone="warn" id="notebook-run-blocked">
          <Blocked why={runBlocked} canEdit={canEdit} />
        </Notice>
      ) : (
        <Notice strip tone="quiet">
          {message}
        </Notice>
      )}
    </>
  )
}
