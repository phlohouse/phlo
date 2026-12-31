# @phlohouse/ui

The components, theme and app frame of [phlo](https://phlohouse.com)'s Observatory, for any app
with React 19 and Tailwind CSS 4. It works with every router, and has a light and a dark theme.

## Install

```sh
npm install https://github.com/phlohouse/phlo/releases/download/ui-v0.1.1/phlohouse-ui-0.1.1.tgz
```

It is on GitHub only for now. To update, install the address of
[a newer version](https://github.com/phlohouse/phlo/releases?q=ui-v).

Import the styles after Tailwind:

```css
@import 'tailwindcss';
@import '@phlohouse/ui/styles.css';
```

Then put the provider around the app:

```tsx
import { createRoot } from 'react-dom/client'
import { AppProvider, showKept } from '@phlohouse/ui'

showKept() // the theme and the widths that someone chose before
createRoot(document.getElementById('root')!).render(
  <AppProvider>
    <App />
  </AppProvider>,
)
```

If a server draws your pages, leave out `showKept()` and put `themeInitScript` and
`sizesInitScript` in a script in the head instead.

## The app frame

`AppFrame` holds the sidebar, the page and the bars of a phone. You give it your own pages:

```tsx
import { AppFrame, MobileTabBar, Sidebar, currentPage } from '@phlohouse/ui'
import type { MenuArea, RenderLink } from '@phlohouse/ui'

const menu: Array<MenuArea> = [
  {
    id: 'garden',
    label: 'Garden',
    Icon: SproutIcon,
    pages: [
      { label: 'Beds', to: '/' },
      { label: 'Harvest', to: '/harvest' },
    ],
  },
]

// Only with a router. Without this, links are plain <a> elements.
const renderLink: RenderLink = (link) => <Link {...link} />

const current = currentPage(menu, pathname)
const shared = { menu, current, renderLink }

<AppFrame
  sidebar={<Sidebar {...shared} top={<Logo />} bottom={<ThemeSwitch />} />}
  bottom={<MobileTabBar {...shared} />}
>
  <Page />
</AppFrame>
```

## The rest

- Pages: `PageHeader`, `PageBody`, `Split` (a list beside its details), `Panel`, `Block`
- Data: `DataTable`, `VirtualTable`, `Facts`, `FactStrip`, `Marks`, `ColumnBars`, `Bars`
- Forms: `Button`, `Input`, `Select`, `CheckLine`, `Switch`, `Segmented`, `Labelled`, and `Field`
  with `FieldLabel` and `FieldError`
- Messages: `Notice`, `Said`, `EmptyState`, `PageSkeleton`, `Badge`
- On top of the page: `Dialog`, `DropdownMenu`, `Tooltip`, `Command`

Charts need `recharts`, so they are apart: `import { ChartContainer } from '@phlohouse/ui/chart'`.

[The demo](https://github.com/phlohouse/phlo/tree/main/packages/phlo-observatory/src/phlo_observatory/shared-ui/demo)
is an app of its own that uses most of these: a router, forms, a table with six thousand rows and its
own colour.

## Your own colours

Every colour is a CSS variable. Set `--primary` after the import, for both themes, and links, focus
and what is picked follow it:

```css
:root {
  --primary: #7a3fc2;
}
.dark {
  --primary: #a06be0;
}
```

[theme.css](https://github.com/phlohouse/phlo/blob/main/packages/phlo-observatory/src/phlo_observatory/src/theme.css)
lists the others, such as `--background` and `--radius`. The names of shadcn/ui are among them, so its components fit in as well.

For a font of your own, load it and name it after the import:

```css
@theme inline {
  --font-sans: 'Inter', sans-serif;
}
```

## Working on it

The components live in Observatory (`src/components/ui`), and Observatory uses the same files. From
`packages/phlo-observatory/src/phlo_observatory`:

```sh
npm run shared-ui                      # builds the package into shared-ui/dist
npm run shared-ui -- --check           # also installs it in the demo and builds that
npm run shared-ui -- --demo /tmp/demo  # the same, and keeps the built demo
```

To publish, raise `version` in `shared-ui/package.json` and in the address above, merge it, and run
the workflow "Publish UI package".

## Licence

AGPL-3.0-or-later, like the rest of phlo. An app that uses the package and is given to others, or
that others use over a network, has to follow the AGPL as well. If yours can't, contact us about a
commercial licence. The few parts that come from MIT projects keep their notices, in
`THIRD_PARTY_NOTICES.md`.
