import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import * as echarts from 'echarts/core'
import type { EChartsOption } from 'echarts'
import { LineChart, SankeyChart, ScatterChart } from 'echarts/charts'
import {
  GridComponent,
  LegendComponent,
  TooltipComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { Link, useNavigate } from 'react-router-dom'
import { api } from './api'

const chartColors = ['#2457D6', '#F05A3C', '#16242D', '#8C98A4', '#19A866']
echarts.use([
  LineChart,
  SankeyChart,
  ScatterChart,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  CanvasRenderer,
])

export function Chart({ option, height = 300 }: { option: EChartsOption; height?: number }) {
  const ref = useRef<HTMLDivElement>(null)
  const chartRef = useRef<echarts.ECharts | null>(null)
  useEffect(() => {
    if (!ref.current) return
    const chart = echarts.init(ref.current)
    chartRef.current = chart
    const resize = () => chart.resize()
    window.addEventListener('resize', resize)
    return () => {
      window.removeEventListener('resize', resize)
      chart.dispose()
      chartRef.current = null
    }
  }, [])
  useEffect(() => {
    chartRef.current?.setOption(
      {
        animationDurationUpdate: 650,
        animationEasingUpdate: 'cubicOut',
        ...option,
      },
      {
        notMerge: false,
        lazyUpdate: true,
        replaceMerge: ['series'],
      },
    )
  }, [option])
  return <div ref={ref} style={{ height }} role="img" aria-label="Market visualization" />
}

export function BundleBuilder() {
  const navigate = useNavigate()
  const suppliers = useQuery({ queryKey: ['suppliers'], queryFn: api.suppliers })
  const [sellerId, setSellerId] = useState(
    () => Number(localStorage.getItem('sellerId')) || 0,
  )
  const offers = useQuery({
    queryKey: ['bundle-sources', sellerId],
    queryFn: () => api.offers(sellerId),
    enabled: !!sellerId,
  })
  const [selected, setSelected] = useState<Record<number, number>>({})
  const create = useMutation({
    mutationFn: api.createBundle,
    onSuccess: (bundle) => navigate(`/seller/offers/${bundle.bundle_offer_id}`),
  })
  const sources = (offers.data ?? []).filter(
    (offer) => offer.status === 'active' && !offer.is_bundle && offer.available_quantity > 0,
  )
  const totals = useMemo(() => {
    let pieces = 0
    let base = 0
    let floor = 0
    for (const offer of sources) {
      const quantity = selected[offer.id] ?? 0
      pieces += quantity
      base += quantity * offer.current_unit_price
      floor += quantity * offer.floor_unit_price
    }
    return { pieces, base, floor }
  }, [selected, sources])
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    create.mutate({
      supplier_id: sellerId,
      title: form.get('title'),
      description: form.get('description'),
      components: Object.entries(selected)
        .filter(([, quantity]) => quantity > 0)
        .map(([offerId, quantity]) => ({ offer_id: Number(offerId), quantity })),
      discount_percent: Number(form.get('discount')) / 100,
      decay_percent: Number(form.get('decay')) / 100,
      decay_interval_seconds: Number(form.get('interval')),
      semantic_tags: String(form.get('tags')).split(',').map((tag) => tag.trim()).filter(Boolean),
    })
  }
  return (
    <main>
      <Link className="text-link" to="/seller/offers">← Offers</Link>
      <section className="bundle-intro">
        <div><p className="eyebrow">Composite inventory</p><h1>Build a protected bundle.</h1>
          <p className="lede">Reserve exact quantities from two or more listings. Buyers receive the composition as one atomic offer; releasing it restores every reserved unit.</p></div>
        <label>Seller<select value={sellerId} onChange={(event) => setSellerId(Number(event.target.value))}><option value="">Choose seller</option>{suppliers.data?.map((seller) => <option key={seller.participant_id} value={seller.participant_id}>{seller.name}</option>)}</select><small>Only inventory owned by this seller can be bundled.</small></label>
      </section>
      <form className="bundle-form" onSubmit={submit}>
        <section><p className="step">Step 1 · Reserve components</p>
          {sources.length === 0 && <div className="empty-state"><b>No unreserved stock available.</b><span>Create a listing or release an existing bundle first.</span></div>}
          <div className="component-picker">{sources.map((offer) => <label key={offer.id} className={(selected[offer.id] ?? 0) > 0 ? 'component selected' : 'component'}><div><b>{offer.title}</b><span>{offer.category} · {offer.available_quantity} available</span></div><input aria-label={`Quantity from ${offer.title}`} type="number" min="0" max={offer.available_quantity} value={selected[offer.id] ?? 0} onChange={(event) => setSelected({ ...selected, [offer.id]: Number(event.target.value) })}/><em>{offer.current_unit_price.toFixed(2)} / unit</em></label>)}</div>
        </section>
        <section className="bundle-review"><p className="step">Step 2 · Price the composition</p><div className="bundle-totals"><span><small>Pieces locked</small><b>{totals.pieces}</b></span><span><small>Current component value</small><b>£{totals.base.toFixed(2)}</b></span><span><small>Protected component floor</small><b>£{totals.floor.toFixed(2)}</b></span></div><div className="form-row"><label>Bundle discount (%)<input name="discount" type="number" min="0" max="90" defaultValue="7"/><small>Applied once to current component value, never below combined floors.</small></label><label>Decay per interval (%)<input name="decay" type="number" min="0" max="90" step=".1" defaultValue="1"/><small>Compounds after publication.</small></label><label>Interval seconds<input name="interval" type="number" min="1" defaultValue="3600"/></label></div></section>
        <section><p className="step">Step 3 · Publish</p><label>Bundle title<input name="title" required placeholder="Y2K denim + baby tee reseller starter pack"/></label><label>Description<textarea name="description" placeholder="Explain the assortment and intended buyer."/></label><label>Semantic tags<input name="tags" defaultValue="vintage, reseller starter, mixed bundle"/></label><button className="primary" disabled={create.isPending || Object.values(selected).filter((value) => value > 0).length < 2}>{create.isPending ? 'Locking inventory…' : 'Publish atomic bundle'}</button>{create.error && <p className="error">{create.error.message}</p>}</section>
      </form>
    </main>
  )
}

export function MarketCommandCenter({ demo = false }: { demo?: boolean }) {
  const summary = useQuery({ queryKey: ['market-summary'], queryFn: api.marketSummary, refetchInterval: 15000 })
  const timeseries = useQuery({ queryKey: ['market-timeseries'], queryFn: () => api.marketTimeseries(), refetchInterval: 15000 })
  const orderbook = useQuery({ queryKey: ['orderbook'], queryFn: () => api.orderbook(), refetchInterval: 15000 })
  const semantic = useQuery({ queryKey: ['semantic-map'], queryFn: api.semanticMap, refetchInterval: 30000 })
  const flow = useQuery({ queryKey: ['category-flow'], queryFn: api.categoryFlow, refetchInterval: 30000 })
  const run = useMutation({ mutationFn: api.runDemo })
  const asks = orderbook.data?.asks ?? []
  const bids = orderbook.data?.bids ?? []
  const times = timeseries.data ?? []
  return <main className="market-center">
    <section className="market-hero"><div><p className="eyebrow">{demo ? 'Hackathon market story' : 'Live market command center'}</p><h1>The market,<br/>while it moves.</h1></div><div className="process-panel"><div><i className="supply-dot"/>Supply simulator <b>ready</b></div><div><i className="demand-dot"/>Demand simulator <b>ready</b></div>{demo && <button className="primary" onClick={() => run.mutate()} disabled={run.isPending}>{run.isPending ? 'Starting story…' : 'Run market story'}</button>}</div></section>
    <section className="market-kpis"><article><small>Active supply</small><b>{summary.data?.active_supply ?? 0}</b></article><article><small>Market value</small><b>£{(summary.data?.gross_market_value ?? 0).toFixed(0)}</b></article><article><small>Realized revenue</small><b>£{(summary.data?.realized_revenue ?? 0).toFixed(0)}</b></article><article><small>FOK fills / kills</small><b>{summary.data?.filled_consignments ?? 0} / {summary.data?.killed_consignments ?? 0}</b></article></section>
    <section className="chart-primary"><div className="chart-heading"><div><p className="eyebrow">Price discovery</p><h2>Order-book depth</h2></div><span className="mono">{orderbook.data?.crossed ? 'crossed market · ' : ''}spread {orderbook.data?.spread?.toFixed(2) ?? '—'} · midpoint {orderbook.data?.midpoint?.toFixed(2) ?? '—'}</span></div><Chart height={420} option={{color:chartColors,tooltip:{trigger:'axis'},legend:{data:['Bids','Asks']},xAxis:{type:'value',name:'Unit price £'},yAxis:{type:'value',name:'Cumulative units'},series:[{id:'orderbook-bids',name:'Bids',type:'line',step:'end',areaStyle:{opacity:.25},data:bids.map((level) => [level.price,level.cumulative])},{id:'orderbook-asks',name:'Asks',type:'line',step:'start',areaStyle:{opacity:.2},data:asks.map((level) => [level.price,level.cumulative])}]}}/></section>
    <section className="chart-grid"><article><h2>Supply and sell-through</h2><Chart option={{color:chartColors,tooltip:{trigger:'axis'},xAxis:{type:'category',data:times.map((point) => String(point.time).slice(11,19))},yAxis:{type:'value'},series:[{name:'Active',type:'line',stack:'supply',areaStyle:{},data:times.map((point) => point.active_supply)},{name:'Sold',type:'line',stack:'supply',areaStyle:{},data:times.map((point) => point.sold_units)}]}}/></article><article><h2>Value above protected floor</h2><Chart option={{color:chartColors,tooltip:{trigger:'axis'},xAxis:{type:'category',data:times.map((point) => String(point.time).slice(11,19))},yAxis:{type:'value'},series:[{name:'Market value',type:'line',data:times.map((point) => point.gross_market_value)},{name:'Floor',type:'line',areaStyle:{opacity:.12},data:times.map((point) => point.floor_value)}]}}/></article><article><h2>Semantic goods map</h2><Chart option={{color:chartColors,tooltip:{formatter:'{b}<br/>£{@[2]}'},xAxis:{show:false},yAxis:{show:false},series:[{type:'scatter',symbolSize:12,data:(semantic.data ?? []).map((point) => ({name:point.title,value:[point.x,point.y,point.price]}))}]}}/></article><article><h2>Category flow</h2><Chart option={{tooltip:{trigger:'item'},series:[{type:'sankey',data:flow.data?.nodes ?? [],links:flow.data?.links ?? [],lineStyle:{color:'gradient',curveness:.5}}]}}/></article></section>
  </main>
}
