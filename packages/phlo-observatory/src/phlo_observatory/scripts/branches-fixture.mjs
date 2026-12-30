/** A made-up product that keeps branches, and two of them for the Branches page to show. */

/** It can do less than Nessie: it has no way to update a branch or to compare columns. */
export const branchPages = [
  {
    page: 'branches',
    provider: 'Orchard',
    actions: ['create', 'delete', 'merge'],
  },
]
const commit = (hash, message, minutes) => ({
  hash,
  parent_hashes: [],
  message,
  author: 'ana',
  committer: 'ana',
  committed_at: new Date(Date.now() - minutes * 60_000).toISOString(),
})

/** What the API says about branches, or null for another address. */
export function branchAnswer({ pathname, searchParams }, env, installed) {
  if (!installed || !pathname.startsWith('/api/v1/branches/')) return null
  const branches = [
    {
      env,
      name: 'main',
      type: 'BRANCH',
      hash: 'aa11bb22cc33',
      protected: true,
    },
    {
      env,
      name: 'new-prices',
      type: 'BRANCH',
      hash: 'dd44ee55ff66',
      protected: false,
    },
  ]
  if (pathname === '/api/v1/branches/refs') return { env, items: branches }
  const [name, part] = pathname
    .slice('/api/v1/branches/'.length)
    .split('/')
    .map(decodeURIComponent)
  const branch = branches.find((one) => one.name === name)
  if (!branch) return null
  const target = branches.find((one) => one.name === searchParams.get('target'))
  const own = branch.protected
    ? []
    : [commit(branch.hash, 'Load the new prices', 12)]
  const between = {
    env,
    source: name,
    target: target?.name,
    source_hash: branch.hash,
    target_hash: target?.hash,
  }
  return {
    undefined: branch,
    commits: {
      env,
      branch: name,
      items: [...own, commit('aa11bb22cc33', 'Load orders', 90)],
      next_cursor: null,
    },
    diff: {
      ...between,
      items: own.map(() => ({
        key: 'silver.prices',
        status: 'modified',
        from_content_id: 'one',
        to_content_id: 'two',
      })),
      truncated: false,
    },
    compare: {
      ...between,
      merge_base: 'aa11bb22cc33',
      ahead: own.length,
      behind: 0,
      merged: own.length === 0,
      status: 'compared',
    },
  }[part]
}
