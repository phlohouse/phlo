/**
 * The folders with the pages of packages. They have no libraries beside them, so each gets a link
 * to Observatory's, by which tests and checks find React and the others.
 */
import { existsSync, lstatSync, readdirSync, symlinkSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'

const root = resolve(import.meta.dirname, '..')
const packages = resolve(root, '../../..')

export const pageFolders = readdirSync(packages)
  .map((name) => join(packages, name, 'observatory_ui'))
  .filter((folder) => existsSync(folder))

for (const folder of pageFolders) {
  const link = join(folder, 'node_modules')
  if (!lstatSync(link, { throwIfNoEntry: false }))
    symlinkSync(relative(folder, join(root, 'node_modules')), link)
}
