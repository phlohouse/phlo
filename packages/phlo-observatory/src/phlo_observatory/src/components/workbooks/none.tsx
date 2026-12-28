/** Says that a layout is not there. */
import { Link } from '@tanstack/react-router'
import { Missing } from '@/components/phlo/states'

export const NoWorkbooks = () => (
  <Missing
    title="There are no workbooks with that layout"
    action={
      <Link
        to="/sources"
        search={(before) => ({ env: before.env, tab: 'workbooks' as const })}
      >
        See the other layouts
      </Link>
    }
  >
    It was taken back, or it has another name now.
  </Missing>
)
