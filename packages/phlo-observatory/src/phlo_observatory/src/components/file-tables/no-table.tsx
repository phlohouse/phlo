/** Said when an address names a table that was not made from files, or is gone. */
import { Link } from '@tanstack/react-router'
import { Missing } from '@/components/phlo/states'

export const NoFileTable = () => (
  <Missing
    title="There is no table made from files with this name"
    action={<Link to="/assets">See all tables</Link>}
  >
    It was removed, or it has another name.
  </Missing>
)
