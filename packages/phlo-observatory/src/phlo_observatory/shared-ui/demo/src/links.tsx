/** What is in the menu, and how a link of the package becomes one of the router. */
import {
  BlocksIcon,
  SettingsIcon,
  ShoppingBasketIcon,
  SproutIcon,
} from 'lucide-react'
import { Link } from 'react-router'
import type { MenuArea, RenderLink } from '@phlohouse/ui'

export const renderLink: RenderLink = (link) => <Link {...link} />

export const menu: Array<MenuArea> = [
  {
    id: 'beds',
    label: 'Beds',
    Icon: SproutIcon,
    pages: [{ label: 'Beds', to: '/', covers: ['/beds'] }],
  },
  {
    id: 'harvest',
    label: 'Harvest',
    Icon: ShoppingBasketIcon,
    pages: [
      { label: 'Every harvest', to: '/harvest' },
      { label: 'Totals', to: '/harvest/totals' },
    ],
  },
  {
    id: 'parts',
    label: 'Parts',
    Icon: BlocksIcon,
    pages: [{ label: 'Parts', to: '/parts' }],
  },
  {
    id: 'settings',
    label: 'Settings',
    Icon: SettingsIcon,
    pages: [{ label: 'Settings', to: '/settings' }],
  },
]
