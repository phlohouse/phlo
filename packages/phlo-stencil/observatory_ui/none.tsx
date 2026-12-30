/** Says that a layout is not there, or why it could not be read. */
import { ListPad, Missing, PanelUnavailable } from '@phlo/observatory'
import { Link } from '@tanstack/react-router'
import type { Answer } from '@phlo/observatory'

export const NoLayout = ({
  env,
  answer,
  error,
}: {
  env: string
  answer?: Answer<unknown>
  error?: string | null
}) => {
  const refused = answer?.state === 'refused' ? answer : null
  const why = error ?? (refused?.status === 404 ? null : refused?.message)
  return why ? (
    <ListPad>
      <PanelUnavailable title="Excel workbooks" message={why} />
    </ListPad>
  ) : (
    <Missing
      title="There are no workbooks with that layout"
      action={
        <Link to="/sources" search={{ env, tab: 'workbooks' }}>
          See the other layouts
        </Link>
      }
    >
      It was taken back, or it has another name now.
    </Missing>
  )
}
