// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { LiquidationRunway } from './MarketApp'
import type { Offer } from './api'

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
}

describe('LiquidationRunway', () => {
  it('explains current decay and floor accessibly', () => {
    render(<LiquidationRunway offer={offer} />)
    expect(screen.getByLabelText(/50 percent toward floor/i)).toBeInTheDocument()
    expect(screen.getByText(/floor £6.00/i)).toBeInTheDocument()
    expect(screen.getByText(/5.0% every 60s/i)).toBeInTheDocument()
  })
})
