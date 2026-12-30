/** The pages that the made-up project has, as made-up products fill them. */
const page = (name, provider = null, actions = []) => ({
  page: name,
  provider,
  actions,
})

export const installedPages = [
  page('query', 'Abacus'),
  page('notebooks'),
  page('reports'),
  page('models', 'Loom', ['create']),
  page('changes', 'Loom'),
]
