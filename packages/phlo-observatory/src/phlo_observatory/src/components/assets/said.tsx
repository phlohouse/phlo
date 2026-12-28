/** What a table or a column is, and the way to say it where nobody has. */
import * as React from 'react'
import { saveDescriptions } from '@/lib/data/api/assistant'
import { tableName } from '@/lib/words'
import { SayDialog, SayForm } from '@/components/assets/say-form'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Textarea } from '@/components/ui/input'
import type { Env } from '@/lib/data/types'

type About = { env: Env; table: string; column?: string }

/** The description, or that there is none with the way to write it. */
export function WhatItIs({
  text,
  ...about
}: About & { text: string | null | undefined }) {
  const [open, setOpen] = React.useState(false)
  const canSay = useActionPermission('v1_descriptions_save').allowed
  if (text) return <>{text}</>
  return (
    <>
      Nobody has said what {about.column ? 'it' : 'this'} is yet.{' '}
      {canSay ? (
        <Button
          variant="link"
          className="text-[length:inherit]"
          aria-label={`Say what ${about.column ?? tableName(about.table)} is`}
          onClick={() => setOpen(true)}
        >
          Say what it is
        </Button>
      ) : null}
      <SayDialog open={open} onClose={() => setOpen(false)}>
        <WordsForm {...about} onClose={() => setOpen(false)} />
      </SayDialog>
    </>
  )
}

function WordsForm({
  env,
  table,
  column,
  onClose,
}: About & { onClose: () => void }) {
  const [text, setText] = React.useState('')
  const said = text.trim()
  return (
    <SayForm
      title={column ? 'What is this column?' : 'What is this table?'}
      about={column ? `${column}, in ${table}` : table}
      ready={Boolean(said)}
      save={() =>
        saveDescriptions({
          data: {
            env,
            asset_id: table,
            ...(column
              ? { columns: { [column]: said } }
              : { description: said }),
          },
        })
      }
      onClose={onClose}
    >
      <Field>
        <FieldLabel>Description</FieldLabel>
        <Textarea
          rows={3}
          maxLength={2000}
          value={text}
          placeholder={
            column
              ? 'What it holds, and in which unit'
              : 'What one row is, and what is left out'
          }
          onChange={(event) =>
            setText(event.target.value.replace(/\s*\n\s*/g, ' '))
          }
        />
        <FieldDescription>
          Everyone who can see the {column ? 'column' : 'table'} sees this. phlo
          keeps it in the project’s files.
        </FieldDescription>
      </Field>
    </SayForm>
  )
}
