export type Supplier = {
  participant_id: number
  name: string
  source: string
  urgency: number
}

export type Tier = {
  min_quantity: number
  discount_percent: number
}

export type Offer = {
  id: number
  supplier_id: number
  title: string
  description: string
  category: string
  grade: string
  country: string | null
  original_quantity: number
  remaining_quantity: number
  base_unit_price: number
  floor_unit_price: number
  current_unit_price: number
  decay_percent: number
  decay_interval_seconds: number
  completed_intervals: number
  status: string
  version: number
  remainder_lot_id: number | null
  tiers: Tier[]
  semantic_tags: string[]
  created_at: string
  updated_at: string
}

export type Fill = {
  offer_id: number
  supplier_id: number
  quantity: number
  unit_price: number
  total_price: number
  price_score: number
  vector_score: number
  semantic_score: number
  weighted_score: number
}

export type Consignment = {
  id: number
  buyer_id: number
  query_text: string
  requested_quantity: number
  target_total: number
  tolerance_percent: number
  match_preset: string
  final_total: number | null
  status: string
  killed_reason: string | null
  fills: Fill[]
  created_at: string
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: response.statusText }))
    throw new Error(body.detail ?? 'Request failed')
  }
  return response.json()
}

export const api = {
  suppliers: () => request<Supplier[]>('/api/v1/simulation/suppliers'),
  buyers: () => request<Array<{ id: number; name: string }>>('/api/v1/participants?role=buyer'),
  offers: (supplierId?: number) =>
    request<Offer[]>(`/api/v1/offers${supplierId ? `?supplier_id=${supplierId}` : ''}`),
  offer: (id: number) => request<Offer>(`/api/v1/offers/${id}`),
  updateOffer: (id: number, payload: object) =>
    request<Offer>(`/api/v1/offers/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  pauseOffer: (id: number) =>
    request<Offer>(`/api/v1/offers/${id}/pause`, { method: 'POST' }),
  resumeOffer: (id: number) =>
    request<Offer>(`/api/v1/offers/${id}/resume`, { method: 'POST' }),
  auctionRemainder: (id: number) =>
    request<{ lot_id: number }>(`/api/v1/offers/${id}/auction-remainder`, {
      method: 'POST',
    }),
  fillOrKill: (payload: object) =>
    request<Consignment>('/api/v1/consignment-orders/fill-or-kill', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
}
