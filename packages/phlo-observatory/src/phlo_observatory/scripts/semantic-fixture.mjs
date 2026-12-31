/** Answers about two metrics: the graphs of them on Home. */
const oneDay = 24 * 3600 * 1000
const dayBefore = (days) =>
  new Date(Date.now() - days * oneDay).toISOString().slice(0, 10)

const graph = (metric, label, by, more) => ({
  graph: {
    metric,
    by,
    title: null,
    days: null,
    order: null,
    most: null,
    share: false,
  },
  label,
  description: null,
  by_label: by ? 'City' : null,
  adds_up: true,
  days: by ? 7 : 28,
  order: by ? 'largest' : null,
  most: by ? 5 : null,
  since: by ? dayBefore(7) : null,
  until: by ? dayBefore(1) : null,
  by_day: [],
  parts: [],
  steps: false,
  more: false,
  said: null,
  ...more,
})
const daily = (metric, label, value) =>
  graph(metric, label, null, {
    by_day: Array.from({ length: 28 }, (_, index) => ({
      day: dayBefore(28 - index),
      value: value(index),
    })),
  })

export const homeGraphs = (env) => ({
  env,
  chosen: false,
  revision: 'e3b0c44298fc1c14',
  total: 2,
  today: dayBefore(0),
  counted_at: new Date().toISOString(),
  graphs: [
    daily('revenue', 'Revenue', (index) => 900.5 + (index % 7) * 40),
    daily('orders', 'Orders', (index) => 20 + (index % 7)),
    graph('revenue', 'Revenue', 'customers__city', {
      parts: [
        { name: 'Leeds', value: 3120.5 },
        { name: 'York', value: 2210.25 },
        { name: 'Hull', value: 1804 },
      ],
    }),
  ],
})
