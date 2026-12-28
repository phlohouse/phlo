/** Picks out what someone has not been told of yet. */
import type { NotificationItem } from '@/lib/data/api/notifications'

/** What it is about and since when. A load that fails once more for the same reason stays the same. */
const newsKey = (item: NotificationItem) =>
  item.type === 'incident'
    ? item.id
    : `${item.type === 'failed_load' ? item.reason.id : item.id.split(':')[1]}@${item.occurred_at}`

const most = 200

/**
 * What is new among the unread ones, and what to remember. Nothing is new the first time, so
 * that turning notifications on does not bring a week of them at once.
 */
export function newsSince(
  unread: Array<NotificationItem>,
  told: Array<string> | null,
) {
  const known = new Set(told)
  const fresh = unread.filter((item) => !known.has(newsKey(item)))
  return {
    news: told ? fresh : [],
    told: [...(told ?? []), ...fresh.map(newsKey)].slice(-most),
  }
}
