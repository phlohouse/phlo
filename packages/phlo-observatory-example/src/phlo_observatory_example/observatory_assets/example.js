/**
 * The example page of phlo-observatory-example, a line on the page of a table, and a panel in
 * Settings. Each export is a React component. Observatory gives React.
 */
const { createElement: el } = globalThis.__phloReact

export function ExamplePage({ env }) {
  return el('p', null, `This page comes from a package. It shows ${env}.`)
}

export function ExampleAction({ asset }) {
  return el('span', null, `The example package knows ${asset.name}.`)
}

export function ExampleSettings() {
  return el('p', null, 'A package can add a panel to Settings.')
}
