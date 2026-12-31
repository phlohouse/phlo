/** The header of a page, whose crumbs keep the environment. */
import { Link } from '@tanstack/react-router'
import { PageHeader as Header } from '@/components/ui/page'
import type * as React from 'react'
import type { Crumb } from '@/components/ui/page'

export { Meta, PageBody } from '@/components/ui/page'

type PhloCrumb = Crumb & {
  search?: { kind: 'file' } | { show: 'assistant' } | { tab: string }
}

export function PageHeader(
  props: Omit<React.ComponentProps<typeof Header<PhloCrumb>>, 'renderLink'>,
) {
  return (
    <Header
      {...props}
      renderLink={({ crumb, ...link }) => (
        <Link
          to={crumb.to}
          search={(previous) => ({ env: previous.env, ...crumb.search })}
          {...link}
        />
      )}
    />
  )
}
