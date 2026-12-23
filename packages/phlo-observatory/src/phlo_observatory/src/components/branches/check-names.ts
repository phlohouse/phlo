/** What the three groups of checks are called, for a branch and for staging. */
export const checkNames: Record<'tests' | 'contracts' | 'audits', string> = {
  tests: 'Tests',
  contracts: 'Contracts: columns are what they should be',
  audits: 'Audits: rows are what they should be',
}
