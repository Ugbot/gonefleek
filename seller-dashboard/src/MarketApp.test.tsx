// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { LiquidationRunway } from './MarketApp'
import type { Offer } from './api'
import { mergeMetricPoints } from './marketStream'

const offer: Offer = {
  id: 1,
  supplier_id: 1,
  title: 'Vintage Denim',
  description: '',
  category: 'denim',
  grade: 'A/B',
  country: 'UK',
  original_quantity: 40,
  remaining_quantity: 30,
  base_unit_price: 10,
  floor_unit_price: 6,
  current_unit_price: 8,
  decay_percent: 0.05,
  decay_interval_seconds: 60,
  completed_intervals: 4,
  status: 'active',
  version: 1,
  remainder_lot_id: null,
  tiers: [{ min_quantity: 20, discount_percent: 0.1 }],
  semantic_tags: ['denim'],
  created_at: '2026-07-11T12:00:00Z',
  updated_at: '2026-07-11T12:00:00Z',
  available_quantity: 30,
  reserved_quantity: 0,
  external_id: null,
  is_bundle: false,
}

describe('LiquidationRunway', () => {
  it('explains current decay and floor accessibly', () => {
    render(<LiquidationRunway offer={offer} />)
    expect(screen.getByLabelText(/50 percent toward floor/i)).toBeInTheDocument()
    expect(screen.getByText(/floor £6.00/i)).toBeInTheDocument()
    expect(screen.getByText(/5.0% every 60s/i)).toBeInTheDocument()
  })
})

describe('continuous metric stream', () => {
  it('deduplicates, orders, and updates points by monotonic id', () => {
    const merged = mergeMetricPoints(
      [
        { id: 2, time: 'old', active_supply: 5 },
        { id: 1, time: 'first', active_supply: 3 },
      ],
      [
        { id: 2, time: 'updated', active_supply: 6 },
        { id: 3, time: 'latest', active_supply: 8 },
      ],
    )
    expect(merged.map((point) => point.id)).toEqual([1, 2, 3])
    expect(merged[1].active_supply).toBe(6)
  })
})
