/** What phlo-stencil adds to Observatory: the pages below /workbooks, and the Excel tab. */
import { Edit } from './edit'
import { Form } from './form'
import { NoLayout } from './none'
import type { PageProps } from './words'

export { WorkbookLayouts } from './layouts'
export { NewWorkbooks } from './new'

/** One layout at `/workbooks/<name>`, and changing it at `/workbooks/<name>/edit`. */
export function WorkbookPage({ env, path, search }: PageProps) {
  const [, name, part, ...more] = path.split('/')
  if (!name || more.length || (part && part !== 'edit'))
    return <NoLayout env={env} />
  const Page = part ? Edit : Form
  return <Page key={name} env={env} name={name} search={search} />
}
