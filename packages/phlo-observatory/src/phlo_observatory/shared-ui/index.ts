/**
 * What `@phlohouse/ui` gives. Every part of components/ui is here but the charts, which need
 * recharts and are `@phlohouse/ui/chart`.
 */
import { showKeptSizes } from '@/lib/sizes'
import { showKeptTheme } from '@/lib/theme'

export * from '@/components/ui/action-group'
export * from '@/components/ui/app-frame'
export * from '@/components/ui/app-provider'
export * from '@/components/ui/avatar'
export * from '@/components/ui/badge'
export * from '@/components/ui/bars'
export * from '@/components/ui/button'
export * from '@/components/ui/checkbox'
export * from '@/components/ui/command'
export * from '@/components/ui/dialog'
export * from '@/components/ui/facts'
export * from '@/components/ui/field'
export * from '@/components/ui/fold'
export * from '@/components/ui/heading'
export * from '@/components/ui/input'
export * from '@/components/ui/listed'
export * from '@/components/ui/marks'
export * from '@/components/ui/menu'
export * from '@/components/ui/message'
export * from '@/components/ui/mobile-bars'
export * from '@/components/ui/notice'
export * from '@/components/ui/page'
export * from '@/components/ui/panel'
export * from '@/components/ui/ready'
export * from '@/components/ui/resize'
export * from '@/components/ui/select'
export * from '@/components/ui/separator'
export * from '@/components/ui/side'
export * from '@/components/ui/sidebar'
export * from '@/components/ui/split'
export * from '@/components/ui/states'
export * from '@/components/ui/step-list'
export * from '@/components/ui/table'
export * from '@/components/ui/tabs'
export * from '@/components/ui/theme-switch'
export * from '@/components/ui/toggle-group'
export * from '@/components/ui/virtual-table'
export {
  currentPage,
  type MenuArea,
  type MenuBadge,
  type MenuBadges,
  type MenuPage,
  type MenuPlace,
  type RenderLink,
} from '@/lib/navigation'
export { sizesInitScript } from '@/lib/sizes'
export {
  ThemeProvider,
  themeInitScript,
  useTheme,
  type Theme,
  type ThemeChoice,
} from '@/lib/theme'
export { cn } from '@/lib/utils'

/**
 * Shows the theme and the widths that someone chose before. Call it before the first render, so
 * that nothing jumps. A page that a server draws has both init scripts in its head instead.
 */
export function showKept() {
  showKeptTheme()
  showKeptSizes()
}
