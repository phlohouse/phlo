/** The way to give a job a name that people know, and to say what it does. */
import * as React from 'react'
import { PencilIcon } from 'lucide-react'
import { saveJobWords } from '@/lib/data/api/pipelines'
import { SayDialog, SayForm } from '@/components/assets/say-form'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input, Textarea } from '@/components/ui/input'
import { readJobNamesAgain } from './job-name'
import type { getPipelineJob } from '@/lib/data/api/pipelines'
import type { Env } from '@/lib/data/types'

type Job = Awaited<ReturnType<typeof getPipelineJob>>['job']

export function JobWords({ env, job }: { env: Env; job: Job }) {
  const [open, setOpen] = React.useState(false)
  if (!useActionPermission('v1_job_describe').allowed) return null
  return (
    <>
      <Button
        size="icon-xs"
        variant="ghost"
        className="-my-1 align-middle"
        aria-label={`Change the name or description of ${job.name}`}
        onClick={() => setOpen(true)}
      >
        <PencilIcon />
      </Button>
      <SayDialog open={open} onClose={() => setOpen(false)}>
        <WordsForm env={env} job={job} onClose={() => setOpen(false)} />
      </SayDialog>
    </>
  )
}

function WordsForm({
  env,
  job,
  onClose,
}: {
  env: Env
  job: Job
  onClose: () => void
}) {
  // What phlo says by itself is not theirs to change, so it only shows them what it is now.
  const now = {
    name: job.named ? job.name : '',
    description: job.described ? (job.description ?? '') : '',
  }
  const [name, setName] = React.useState(now.name)
  const [description, setDescription] = React.useState(now.description)
  const said = { name: name.trim(), description: description.trim() }
  const save = async (words: Partial<typeof said>) => {
    const saved = await saveJobWords({
      data: { env, job_id: job.id, ...words },
    })
    if (saved.state === 'live') void readJobNamesAgain()
    return saved
  }
  return (
    <SayForm
      title="What is this job?"
      about={job.id}
      ready={said.name !== now.name || said.description !== now.description}
      save={() =>
        save({
          ...(said.name !== now.name && { name: said.name }),
          ...(said.description !== now.description && {
            description: said.description,
          }),
        })
      }
      off={
        job.named || job.described
          ? {
              label: 'Use phlo’s own words',
              save: () =>
                save({
                  ...(job.named && { name: '' }),
                  ...(job.described && { description: '' }),
                }),
            }
          : undefined
      }
      onClose={onClose}
    >
      <Field>
        <FieldLabel>Name</FieldLabel>
        <Input
          maxLength={120}
          value={name}
          placeholder={job.named ? 'Nightly shop load' : job.name}
          onChange={(event) => setName(event.target.value)}
        />
      </Field>
      <Field>
        <FieldLabel>What it does</FieldLabel>
        <Textarea
          rows={3}
          maxLength={2000}
          value={description}
          placeholder={
            (job.described ? null : job.description) ??
            'What it is for, and who needs it'
          }
          onChange={(event) =>
            setDescription(event.target.value.replace(/\s*\n\s*/g, ' '))
          }
        />
        <FieldDescription>
          Everyone who can see the job sees this. phlo keeps it in the project’s
          files, in descriptions/jobs/. The job runs as before.
        </FieldDescription>
      </Field>
    </SayForm>
  )
}
