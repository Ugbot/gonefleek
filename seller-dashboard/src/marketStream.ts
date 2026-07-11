import type { QueryClient } from '@tanstack/react-query'
import { api } from './api'

export type MetricPoint = Record<string, number | string | null> & { id: number }
export type MarketSocketEvent = {
  event: string
  payload?: Record<string, unknown>
}

export function mergeMetricPoints(
  current: MetricPoint[] | undefined,
  incoming: MetricPoint[],
): MetricPoint[] {
  const byId = new Map<number, MetricPoint>()
  for (const point of current ?? []) byId.set(point.id, point)
  for (const point of incoming) byId.set(point.id, point)
  return [...byId.values()].sort((left, right) => left.id - right.id).slice(-300)
}

export async function applyMarketEvent(
  client: QueryClient,
  message: MarketSocketEvent,
): Promise<void> {
  if (message.event === 'market_metric_point' && message.payload?.id) {
    client.setQueryData<MetricPoint[]>(['market-timeseries'], (current) =>
      mergeMetricPoints(current, [message.payload as MetricPoint]),
    )
    client.invalidateQueries({ queryKey: ['market-summary'] })
    return
  }
  const orderbookEvents = new Set([
    'bid_placed',
    'bid_accepted',
    'offer_created',
    'offer_price_changed',
    'offer_inventory_changed',
    'consignment_filled',
    'lot_matched',
  ])
  const structureEvents = new Set([
    'offer_created',
    'bundle_created',
    'bundle_released',
    'offer_remainder_auctioned',
  ])
  if (orderbookEvents.has(message.event)) {
    client.invalidateQueries({ queryKey: ['orderbook'] })
    client.invalidateQueries({ queryKey: ['offers'] })
  }
  if (structureEvents.has(message.event)) {
    client.invalidateQueries({ queryKey: ['semantic-map'] })
  }
  if (message.event === 'consignment_filled' || message.event === 'lot_matched') {
    client.invalidateQueries({ queryKey: ['category-flow'] })
  }
}

export function connectMarketStream(client: QueryClient): () => void {
  let socket: WebSocket | null = null
  let stopped = false
  let reconnectTimer: number | null = null

  const connect = () => {
    const protocol = location.protocol === 'https:' ? 'wss' : 'ws'
    socket = new WebSocket(`${protocol}://${location.host}/ws/market`)
    socket.onopen = async () => {
      const current = client.getQueryData<MetricPoint[]>(['market-timeseries'])
      const lastId = current?.at(-1)?.id ?? 0
      const missed = (await api.marketTimeseries(lastId)) as MetricPoint[]
      client.setQueryData<MetricPoint[]>(['market-timeseries'], (existing) =>
        mergeMetricPoints(existing, missed),
      )
    }
    socket.onmessage = (event) => {
      const message = JSON.parse(event.data) as MarketSocketEvent
      void applyMarketEvent(client, message)
    }
    socket.onclose = () => {
      if (!stopped) reconnectTimer = window.setTimeout(connect, 1500)
    }
  }
  connect()
  return () => {
    stopped = true
    if (reconnectTimer !== null) window.clearTimeout(reconnectTimer)
    socket?.close()
  }
}
