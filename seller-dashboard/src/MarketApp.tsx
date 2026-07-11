import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { QueryClient, QueryClientProvider, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BrowserRouter, Link, NavLink, Route, Routes, useNavigate, useParams } from 'react-router-dom'
import { api } from './api'
import type { Consignment, Offer } from './api'
import './market.css'

const queryClient = new QueryClient()

function money(value: number) {
  return new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' }).format(value)
}

export function LiquidationRunway({ offer }: { offer: Offer }) {
  const span = Math.max(0.01, offer.base_unit_price - offer.floor_unit_price)
  const progress = Math.min(100, Math.max(0, ((offer.base_unit_price - offer.current_unit_price) / span) * 100))
  return (
    <div className="runway" aria-label={`Price runway, ${progress.toFixed(0)} percent toward floor`}>
      <div className="runway-labels"><span>{money(offer.base_unit_price)}</span><span>floor {money(offer.floor_unit_price)}</span></div>
      <div className="runway-track">
        <div className="runway-progress" style={{ width: `${progress}%` }} />
        <div className="runway-marker" style={{ left: `${progress}%` }}><b>{money(offer.current_unit_price)}</b></div>
        {offer.tiers.map((tier) => <i key={tier.min_quantity} style={{ left: `${Math.min(94, tier.min_quantity)}%` }} title={`${tier.min_quantity}+ units`} />)}
      </div>
      <div className="runway-meta">{(offer.decay_percent * 100).toFixed(1)}% every {offer.decay_interval_seconds}s · {offer.completed_intervals} cuts</div>
    </div>
  )
}

function Shell() {
  const client = useQueryClient()
  useEffect(() => {
    const protocol = location.protocol === 'https:' ? 'wss' : 'ws'
    const socket = new WebSocket(`${protocol}://${location.host}/ws/market`)
    socket.onmessage = () => client.invalidateQueries({ queryKey: ['offers'] })
    return () => socket.close()
  }, [client])
  return (
    <div className="app-shell">
      <header>
        <Link className="brand" to="/seller"><span>GF</span><strong>SUPPLY DESK</strong></Link>
        <nav>
          <NavLink to="/seller">Seller floor</NavLink>
          <NavLink to="/seller/offers">Offers</NavLink>
          <NavLink to="/buyer/consignments/new">Build consignment</NavLink>
        </nav>
        <div className="live-pill"><i /> market live</div>
      </header>
      <Routes>
        <Route path="*" element={<SellerDashboard />} />
        <Route path="/seller" element={<SellerDashboard />} />
        <Route path="/seller/offers" element={<OfferList />} />
        <Route path="/seller/offers/:id" element={<OfferDetail />} />
        <Route path="/buyer/consignments/new" element={<ConsignmentBuilder />} />
        <Route path="/buyer/consignments/:id" element={<ConsignmentResult />} />
      </Routes>
    </div>
  )
}

function useSeller() {
  const suppliers = useQuery({ queryKey: ['suppliers'], queryFn: api.suppliers })
  const [sellerId, setSellerId] = useState<number>(() => Number(localStorage.getItem('sellerId')) || 0)
  useEffect(() => {
    if (!sellerId && suppliers.data?.length) setSellerId(suppliers.data[0].participant_id)
    if (sellerId) localStorage.setItem('sellerId', String(sellerId))
  }, [sellerId, suppliers.data])
  return { suppliers, sellerId, setSellerId }
}

function SellerDashboard() {
  const { suppliers, sellerId, setSellerId } = useSeller()
  const offers = useQuery({ queryKey: ['offers', sellerId], queryFn: () => api.offers(sellerId), enabled: !!sellerId })
  const stats = useMemo(() => {
    const rows = offers.data ?? []
    return {
      units: rows.reduce((sum, offer) => sum + offer.remaining_quantity, 0),
      exposure: rows.reduce((sum, offer) => sum + offer.remaining_quantity * offer.current_unit_price, 0),
      floor: rows.reduce((sum, offer) => sum + offer.remaining_quantity * offer.floor_unit_price, 0),
      active: rows.filter((offer) => offer.status === 'active').length,
    }
  }, [offers.data])
  return (
    <main>
      <section className="hero-strip">
        <div><p className="eyebrow">Wholesale liquidation control</p><h1>Know your floor.<br />Move before it.</h1></div>
        <label className="seller-select">Operating as
          <select value={sellerId} onChange={(event) => setSellerId(Number(event.target.value))}>
            {suppliers.data?.map((supplier) => <option key={supplier.participant_id} value={supplier.participant_id}>{supplier.name}</option>)}
          </select>
        </label>
      </section>
      <section className="ledger">
        <article><small>Units exposed</small><b>{stats.units}</b><span>across {stats.active} active offers</span></article>
        <article><small>Current recovery</small><b>{money(stats.exposure)}</b><span>if cleared now</span></article>
        <article className="floor-card"><small>Protected floor</small><b>{money(stats.floor)}</b><span>minimum seller return</span></article>
      </section>
      <section className="section-head"><div><p className="eyebrow">Price runway</p><h2>Inventory in motion</h2></div><Link className="text-link" to="/seller/offers">Manage all offers →</Link></section>
      <div className="offer-grid">{offers.data?.slice(0, 4).map((offer) => <OfferCard key={offer.id} offer={offer} />)}</div>
    </main>
  )
}

function OfferCard({ offer }: { offer: Offer }) {
  return (
    <Link className="offer-card" to={`/seller/offers/${offer.id}`}>
      <div className="offer-top"><span className={`status ${offer.status}`}>{offer.status}</span><span className="mono">{offer.remaining_quantity}/{offer.original_quantity} units</span></div>
      <h3>{offer.title}</h3><p>{offer.category} · grade {offer.grade} · {offer.country ?? 'origin open'}</p>
      <LiquidationRunway offer={offer} />
    </Link>
  )
}

function OfferList() {
  const { suppliers, sellerId, setSellerId } = useSeller()
  const offers = useQuery({ queryKey: ['offers', sellerId], queryFn: () => api.offers(sellerId), enabled: !!sellerId })
  return <main><section className="section-head"><div><p className="eyebrow">Inventory ledger</p><h1>Offers</h1></div><select value={sellerId} onChange={(e) => setSellerId(Number(e.target.value))}>{suppliers.data?.map(s => <option key={s.participant_id} value={s.participant_id}>{s.name}</option>)}</select></section><div className="offer-grid">{offers.data?.map(offer => <OfferCard key={offer.id} offer={offer} />)}</div></main>
}

function OfferDetail() {
  const { id } = useParams()
  const client = useQueryClient()
  const offer = useQuery({ queryKey: ['offer', id], queryFn: () => api.offer(Number(id)) })
  const pause = useMutation({ mutationFn: () => offer.data?.status === 'paused' ? api.resumeOffer(Number(id)) : api.pauseOffer(Number(id)), onSuccess: () => client.invalidateQueries({ queryKey: ['offer', id] }) })
  const auction = useMutation({ mutationFn: () => api.auctionRemainder(Number(id)), onSuccess: () => client.invalidateQueries({ queryKey: ['offer', id] }) })
  if (!offer.data) return <main><p>Loading offer…</p></main>
  return <main><Link className="text-link" to="/seller/offers">← Offers</Link><section className="detail-title"><div><p className="eyebrow">Offer #{offer.data.id}</p><h1>{offer.data.title}</h1><p>{offer.data.description}</p></div><div className="detail-actions"><button onClick={() => pause.mutate()}>{offer.data.status === 'paused' ? 'Resume offer' : 'Pause offer'}</button><button className="danger" onClick={() => auction.mutate()}>Auction remainder</button></div></section><LiquidationRunway offer={offer.data} /><section className="tier-list"><h2>Volume breaks</h2>{offer.data.tiers.map(tier => <div key={tier.min_quantity}><b>{tier.min_quantity}+ units</b><span>{(tier.discount_percent * 100).toFixed(0)}% discount</span></div>)}</section></main>
}

function ConsignmentBuilder() {
  const buyers = useQuery({ queryKey: ['buyers'], queryFn: api.buyers })
  const navigate = useNavigate()
  const mutation = useMutation({ mutationFn: api.fillOrKill, onSuccess: (result) => { sessionStorage.setItem(`consignment:${result.id}`, JSON.stringify(result)); navigate(`/buyer/consignments/${result.id}`) } })
  const [preset, setPreset] = useState('balanced')
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    mutation.mutate({ buyer_id: Number(form.get('buyer')), query_text: form.get('query'), semantic_tags: String(form.get('tags')).split(',').map(v => v.trim()).filter(Boolean), quantity: Number(form.get('quantity')), target_total: Number(form.get('target')), tolerance_percent: Number(form.get('tolerance')) / 100, match_preset: preset, idempotency_key: crypto.randomUUID() })
  }
  return <main><section className="builder-layout"><div><p className="eyebrow">Immediate fill or kill</p><h1>Build the consignment,<br />not the shopping cart.</h1><p className="lede">Describe the goods, set the total you need to land, and choose what “best match” means. The market fills every unit or touches nothing.</p></div><form onSubmit={submit}><label>Buyer<select name="buyer" required>{buyers.data?.map(b => <option key={b.id} value={b.id}>{b.name}</option>)}</select></label><label>Goods brief<textarea name="query" required defaultValue="Vintage blue denim jeans, mixed waist, grade A/B" /></label><label>Semantic tags<input name="tags" defaultValue="denim, vintage, jeans" /></label><div className="form-row"><label>Exact quantity<input name="quantity" type="number" min="1" defaultValue="20" /></label><label>Target total (£)<input name="target" type="number" min="1" defaultValue="200" /></label><label>Tolerance (%)<input name="tolerance" type="number" min="0" max="100" defaultValue="10" /></label></div><fieldset><legend>Match priority</legend><div className="preset-grid">{[['balanced','Balanced','45 · 35 · 20'],['cheapest','Cheapest','70 · 15 · 15'],['closest_match','Closest match','20 · 55 · 25']].map(([value,label,weights]) => <button type="button" key={value} className={preset === value ? 'selected' : ''} onClick={() => setPreset(value)}><b>{label}</b><span>price · vector · tags</span><em>{weights}</em></button>)}</div></fieldset><button className="primary" disabled={mutation.isPending}>{mutation.isPending ? 'Matching the market…' : 'Fill or kill now'}</button>{mutation.error && <p className="error">{mutation.error.message}</p>}</form></section></main>
}

function ConsignmentResult() {
  const { id } = useParams()
  const [result] = useState<Consignment | null>(() => JSON.parse(sessionStorage.getItem(`consignment:${id}`) ?? 'null'))
  if (!result) return <main><p>Order result is not available in this session.</p></main>
  return <main><p className="eyebrow">Consignment #{result.id}</p><h1 className={result.status === 'filled' ? 'success' : 'killed'}>{result.status === 'filled' ? 'Fully filled.' : 'Killed cleanly.'}</h1><p className="lede">{result.status === 'filled' ? `${result.requested_quantity} units landed for ${money(result.final_total ?? 0)}.` : result.killed_reason}</p><div className="fills">{result.fills.map(fill => <article key={fill.offer_id}><div><b>Offer #{fill.offer_id}</b><span>{fill.quantity} units · {money(fill.total_price)}</span></div><div className="score-bars"><Score label="Price" value={fill.price_score}/><Score label="Vector" value={fill.vector_score}/><Score label="Tags" value={fill.semantic_score}/></div></article>)}</div><Link className="text-link" to="/buyer/consignments/new">Build another consignment →</Link></main>
}

function Score({ label, value }: { label: string; value: number }) {
  return <div><span>{label}</span><i><b style={{ width: `${value * 100}%` }} /></i><em>{Math.round(value * 100)}</em></div>
}

export default function MarketApp() {
  return <QueryClientProvider client={queryClient}><BrowserRouter><Shell /></BrowserRouter></QueryClientProvider>
}
