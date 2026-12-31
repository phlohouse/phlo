/** Keeps the widths and heights that someone dragged parts of a page to, in this browser. */
import { remember } from '@/lib/remembered'
import type * as React from 'react'

const STORAGE_KEY = 'phlo-sizes'
const property = (name: string) => `--size-${name}`

/** Runs before paint (inlined in <head>), so that no part jumps to its size after the page shows. */
export const sizesInitScript = `(function(){try{var s=JSON.parse(localStorage.getItem('${STORAGE_KEY}'))||{};for(var k in s)if(/^[a-z-]+$/.test(k)&&typeof s[k]==='number')document.documentElement.style.setProperty('--size-'+k,s[k]+'px')}catch(e){}})()`

function kept(): Record<string, number> {
  try {
    const stored: unknown = JSON.parse(
      window.localStorage.getItem(STORAGE_KEY) ?? '{}',
    )
    return stored && typeof stored === 'object' ? { ...stored } : {}
  } catch {
    // Switched off, or not ours. The sizes then last until the page is loaded again.
    return {}
  }
}

/** Shows a size without keeping it, as while someone drags. */
export function showSize(name: string, pixels: number | null) {
  const { style } = document.documentElement
  if (pixels === null) style.removeProperty(property(name))
  else style.setProperty(property(name), `${Math.round(pixels)}px`)
}

/** What the inlined script does, for an app that only starts in the browser. */
export function showKeptSizes() {
  for (const [name, pixels] of Object.entries(kept()))
    if (typeof pixels === 'number') showSize(name, pixels)
}

/** Keeps a size. Without one, the part goes back to its usual size. */
export function keepSize(name: string, pixels: number | null) {
  showSize(name, pixels)
  const { [name]: _, ...others } = kept()
  remember(
    STORAGE_KEY,
    pixels === null ? others : { ...others, [name]: Math.round(pixels) },
  )
}

/**
 * Sets `--sized` to the size that someone gave this part, or its usual one. It never leaves
 * too little for the part or for what is beside it, also in a smaller window than before.
 */
export const sized = (
  name: string,
  { least, usual, most }: { least: string; usual: string; most: string },
) =>
  ({
    '--sized': `clamp(${least}, var(${property(name)}, ${usual}), ${most})`,
  }) as React.CSSProperties
