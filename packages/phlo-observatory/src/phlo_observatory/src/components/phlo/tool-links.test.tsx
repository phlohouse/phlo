// @vitest-environment jsdom
/** Each tool is one click away, and one that is down leads to where it can be started. */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { ToolLinks } from './tool-links'
import type * as React from 'react'
import type { WebPage } from '@/lib/web-pages'

const { openBeside, room } = vi.hoisted(() => ({
  openBeside: vi.fn(),
  room: { hasRoom: true },
}))
vi.mock('@tanstack/react-router', () => ({
  Link: ({
    to,
    search,
    children,
  }: {
    to: string
    search: { pick: string }
    children: React.ReactNode
  }) => <a href={`${to}?pick=${search.pick}`}>{children}</a>,
}))
vi.mock('@/lib/panes/context', () => ({
  usePanes: () => ({ openBeside, ...room }),
}))
beforeEach(() => {
  openBeside.mockClear()
  room.hasRoom = true
})
afterEach(cleanup)

const charts: WebPage = {
  service: 'charts',
  title: 'Charts',
  address: 'http://localhost:10007/',
  shut: null,
  inside: true,
  first: null,
  password: null,
}
const show = (tool: Partial<WebPage> = {}) =>
  render(
    <ToolLinks env="sandbox" tools={[{ ...charts, ...tool }]} className="" />,
  )

it('opens a tool in a new tab, or beside the page', () => {
  show()
  const link = screen.getByRole('link', { name: /Charts/ })
  expect(link.getAttribute('href')).toBe('http://localhost:10007/')
  expect(link.getAttribute('target')).toBe('_blank')
  fireEvent.click(
    screen.getByRole('button', { name: 'Open Charts beside this page' }),
  )
  fireEvent.click(link, { altKey: true })
  expect(openBeside.mock.calls).toEqual([
    ['/open/charts?env=sandbox'],
    ['/open/charts?env=sandbox'],
  ])
})

it('offers no place beside for a tool that refuses it, or without room', () => {
  show({ inside: false })
  expect(screen.queryByRole('button')).toBeNull()
  cleanup()
  room.hasRoom = false
  show()
  expect(screen.queryByRole('button')).toBeNull()
})

it('leads to the service when the tool is stopped', () => {
  show({ shut: 'stopped' })
  const link = screen.getByRole('link', { name: /Someone stopped Charts/ })
  expect(link.getAttribute('href')).toBe('/services?pick=charts')
})
