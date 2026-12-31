// @vitest-environment jsdom
/** A page's crumbs work with the router of any app. */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { PageHeader } from './page'

afterEach(cleanup)

it('gives the router only what a link takes', () => {
  render(
    <PageHeader
      title="May"
      crumbs={[{ label: 'Harvest', to: '/harvest', year: 2026 }]}
      renderLink={({ to, children, ...link }, crumb) => (
        <a href={`${to}?year=${crumb.year}`} {...link}>
          {children}
        </a>
      )}
    />,
  )
  const link = screen.getByRole('link', { name: 'Harvest' })
  expect(link.getAttribute('href')).toBe('/harvest?year=2026')
  expect(link.getAttributeNames().sort()).toEqual(['class', 'href'])
})
