/** Answers about two metrics, each with a number for the last 28 days. */
const oneDay = 24 * 3600 * 1000
const dayBefore = (days) =>
  new Date(Date.now() - days * oneDay).toISOString().slice(0, 10)

export const semanticByDay = (env) => {
  const metric = (name, label, value) => ({
    name,
    label,
    description: null,
    days: Array.from({ length: 28 }, (_, index) => ({
      day: dayBefore(28 - index),
      value: value(index),
    })),
    said: null,
  })
  return {
    env,
    total: 2,
    today: dayBefore(0),
    counted_at: new Date().toISOString(),
    metrics: [
      metric('revenue', 'Revenue', (index) => 900.5 + (index % 7) * 40),
      metric('orders', 'Orders', (index) => 20 + (index % 7)),
    ],
    splits: [
      {
        metric: 'revenue',
        label: 'Revenue',
        dimension: 'customers__city',
        dimension_label: 'City',
        since: dayBefore(7),
        until: dayBefore(1),
        parts: [
          { name: 'Leeds', value: 3120.5 },
          { name: 'York', value: 2210.25 },
          { name: 'Hull', value: 1804 },
        ],
      },
    ],
  }
}
