/** The frame of the app and its addresses. */
import * as React from 'react'
import { SproutIcon } from 'lucide-react'
import { Link, Route, Routes, useLocation } from 'react-router'
import {
  AppFrame,
  Missing,
  MobileAreaPages,
  MobileTabBar,
  PageSkeleton,
  Sidebar,
  SidebarPerson,
  SidebarSection,
  StateMark,
  ThemeMenuButton,
  ThemeSwitch,
  currentPage,
  sidebarLineClass,
} from '@phlohouse/ui'
import { Beds } from './beds'
import { Find } from './find'
import { Harvests } from './harvests'
import { menu, renderLink } from './links'
import { beds, useSettings } from './data'
import { Parts } from './parts'
import { SettingsPage } from './settings'

// The chart library is large, so it only loads with the page that needs it.
const Totals = React.lazy(() => import('./totals'))

const badges = {
  beds: [{ count: 1, tone: 'bad' as const, says: '1 bed is dry', page: '/' }],
}

export function App() {
  const { pathname } = useLocation()
  const shared = { menu, current: currentPage(menu, pathname), renderLink }
  return (
    <AppFrame
      sidebar={
        <Sidebar
          {...shared}
          badges={badges}
          top={
            <>
              <Brand />
              <Find />
            </>
          }
          bottom={
            <>
              <SidebarPerson name="Sam Field" detail="Gardener" />
              <ThemeSwitch />
            </>
          }
        >
          <SidebarSection title="Beds">
            {beds.map((bed) => (
              <Link
                key={bed.id}
                to={`/beds/${bed.id}`}
                className={sidebarLineClass}
              >
                <StateMark tone={bed.tone} />
                {bed.name}
              </Link>
            ))}
          </SidebarSection>
        </Sidebar>
      }
      top={
        <>
          <header className="flex h-14 shrink-0 items-center border-b border-line bg-card px-4 lg:hidden">
            <Brand />
            <ThemeMenuButton className="ml-auto" />
          </header>
          <MobileAreaPages {...shared} />
        </>
      }
      bottom={<MobileTabBar {...shared} badges={badges} />}
    >
      <React.Suspense fallback={<PageSkeleton />}>
        <Routes>
          <Route path="/" element={<Beds />} />
          <Route path="/beds/:id" element={<Beds />} />
          <Route path="/harvest" element={<Harvests />} />
          <Route path="/harvest/totals" element={<Totals />} />
          <Route path="/parts" element={<Parts />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Nowhere />} />
        </Routes>
      </React.Suspense>
    </AppFrame>
  )
}

function Brand() {
  const { name } = useSettings()
  return (
    <Link
      to="/"
      className="flex min-w-0 items-center gap-2.5 px-2 py-1 text-[15px] font-semibold text-foreground hover:text-foreground"
    >
      <SproutIcon className="size-5 shrink-0 text-primary" />
      <span className="truncate">{name}</span>
    </Link>
  )
}

const Nowhere = () => (
  <Missing
    title="There is no such page"
    action={<Link to="/">Back to the beds</Link>}
  >
    The address may have changed.
  </Missing>
)
