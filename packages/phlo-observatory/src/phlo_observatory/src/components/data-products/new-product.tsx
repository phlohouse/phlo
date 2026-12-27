/** Says which tables belong together. It is looked over once before it is saved. */
import * as React from 'react'
import {
  createDataProduct,
  productInputSchema,
  updateDataProduct,
} from '@/lib/data/api/data-products'
import { Input, Textarea } from '@/components/ui/input'
import { ActionButton } from '@/components/phlo/action-button'
import { Facts } from '@/components/ui/facts'
import { Block } from '@/components/ui/split'
import { Said } from '@/components/ui/notice'
import { CheckLine } from '@/components/ui/checkbox'
import { Labelled } from '@/components/ui/field'
import type { DataProduct } from '@/lib/data/api/data-products'
import type { ListedTable } from '@/lib/data/api/tables'

/** What to do about a field, by its name in the form. */
const advice: Record<string, string> = {
  name: 'Give it a name, of at most 160 letters.',
  product_id:
    'Use small letters, numbers, - and _, and begin with a letter: daily-sales.',
  owner: 'Say who looks after it.',
  classifications: 'Say what kind of data it is, such as Internal.',
  purpose: 'Say what it is for.',
  member_dataset_ids: 'Choose at least one table, and at most 50.',
}

export function NewProduct({
  env,
  tables,
  onCreated,
  onCancel,
  product,
}: {
  env: string
  tables: Array<ListedTable>
  onCreated: (product: DataProduct) => void
  onCancel: () => void
  product?: DataProduct
}) {
  const [review, setReview] = React.useState<ReturnType<
    typeof productInputSchema.parse
  > | null>(null)
  const [reviewing, setReviewing] = React.useState(false)
  const [error, setError] = React.useState('')
  const [wrong, setWrong] = React.useState<ReadonlySet<string>>(new Set())
  const problem = (field: string) =>
    wrong.has(field) ? <Said tone="bad">{advice[field]}</Said> : null
  const [busy, setBusy] = React.useState(false)
  const values = review ??
    product ?? {
      name: '',
      product_id: '',
      owner: '',
      classifications: [],
      purpose: '',
      member_dataset_ids: [] as Array<string>,
    }
  const relations = [
    ...new Set([
      ...(product?.member_dataset_ids ?? []),
      ...tables
        .map((table) => table.relation)
        .filter((relation): relation is string => Boolean(relation)),
    ]),
  ]
  async function save() {
    if (!review) return
    setBusy(true)
    setError('')
    try {
      onCreated(
        await (product
          ? updateDataProduct({
              data: { ...review, expected_version: product.version },
            })
          : createDataProduct({ data: review })),
      )
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : 'It could not be saved. Refresh the page and try again.',
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <Block
      title={
        reviewing
          ? 'Check it before you save it'
          : product
            ? `Change ${product.name}`
            : 'New data product'
      }
    >
      <Said className="mb-2.5">
        A data product says which tables belong together, who looks after them
        and what they are for. It gives nobody access to them.
      </Said>
      {reviewing && review ? (
        <div className="space-y-3 text-[13px]">
          <Facts
            items={[
              ['Name', review.name],
              ['What it is for', review.purpose],
              ['Owner', review.owner],
              ['Data class', review.classifications.join(', ')],
              [
                'Tables',
                <ul key="tables" className="m-0 list-none p-0">
                  {review.member_dataset_ids.map((id) => (
                    <li key={id} className="font-mono text-[12.5px]">
                      {id}
                    </li>
                  ))}
                </ul>,
              ],
            ]}
          />
          <div className="flex gap-2">
            <ActionButton
              variant="outline"
              disabled={busy}
              onClick={() => setReviewing(false)}
            >
              Go back
            </ActionButton>
            <ActionButton
              operation={
                product ? 'v1_data_product_update' : 'v1_data_product_create'
              }
              disabled={busy}
              onClick={() => void save()}
            >
              {busy ? 'Saving…' : 'Save'}
            </ActionButton>
          </div>
        </div>
      ) : (
        <form
          className="grid gap-3 @min-[40rem]/page:grid-cols-2"
          onSubmit={(event) => {
            event.preventDefault()
            const form = new FormData(event.currentTarget)
            const parsed = productInputSchema.safeParse({
              env,
              product_id: product?.product_id ?? form.get('product_id'),
              name: form.get('name'),
              purpose: form.get('purpose'),
              owner: form.get('owner'),
              classifications: String(form.get('classifications'))
                .split(',')
                .map((item) => item.trim())
                .filter(Boolean),
              member_dataset_ids: form.getAll('member'),
            })
            setError('')
            setWrong(
              new Set(
                parsed.success
                  ? []
                  : parsed.error.issues.map(({ path }) => String(path[0])),
              ),
            )
            if (parsed.success) {
              setReview(parsed.data)
              setReviewing(true)
            }
          }}
          noValidate
        >
          {[
            {
              name: 'name',
              label: 'Name',
              placeholder: 'Daily sales',
              value: values.name,
            },
            {
              name: 'product_id',
              label: 'Short name for addresses',
              placeholder: 'daily-sales',
              value: values.product_id,
            },
            {
              name: 'owner',
              label: 'Owner',
              placeholder: 'Sales team',
              value: values.owner,
            },
            {
              name: 'classifications',
              label: 'Data class',
              placeholder: 'Internal',
              value: values.classifications.join(', '),
            },
          ].map((field) => (
            <Labelled key={field.name} label={field.label}>
              <Input
                name={field.name}
                placeholder={field.placeholder}
                defaultValue={field.value}
                disabled={Boolean(product) && field.name === 'product_id'}
                required
                aria-invalid={wrong.has(field.name) || undefined}
              />
              {problem(field.name)}
            </Labelled>
          ))}
          <Labelled
            label="What it is for"
            className="@min-[40rem]/page:col-span-2"
          >
            <Textarea
              name="purpose"
              defaultValue={values.purpose}
              required
              className="min-h-20"
            />
            {problem('purpose')}
          </Labelled>
          <fieldset className="m-0 flex flex-col gap-1 border-0 p-0 @min-[40rem]/page:col-span-2">
            <legend className="pb-1 text-[13px]">Its tables</legend>
            {relations.length ? (
              relations.map((relation) => (
                <CheckLine
                  key={relation}
                  name="member"
                  value={relation}
                  defaultChecked={values.member_dataset_ids.includes(relation)}
                >
                  {relation}
                </CheckLine>
              ))
            ) : (
              <p className="text-[13px] text-muted-foreground">
                There are no tables here yet.
              </p>
            )}
            {problem('member_dataset_ids')}
          </fieldset>
          <div className="flex gap-2 @min-[40rem]/page:col-span-2">
            <ActionButton type="submit" disabled={!relations.length}>
              Continue
            </ActionButton>
            <ActionButton variant="outline" type="button" onClick={onCancel}>
              Cancel
            </ActionButton>
          </div>
        </form>
      )}
      {error ? (
        <Said tone="bad" className="mt-3">
          {error}
        </Said>
      ) : null}
    </Block>
  )
}
