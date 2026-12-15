import { useEffect, useState } from 'react'
import { api } from './api'
import type { Json } from './api'

// Machine rates, material prices and the main cycle constants; saved as overrides on the example defaults.
export default function ShopPage() {
  const [shop, setShop] = useState<Json | null>(null)
  const [over, setOver] = useState<Json>({})
  const [saved, setSaved] = useState(false)
  useEffect(() => { api.shop().then((r) => { setShop(r.shop); setOver(r.overrides || {}) }) }, [])
  if (!shop) return <div className="page-pad muted">Loading…</div>
  const set = (path: string[], v: number | string) => {
    const o = JSON.parse(JSON.stringify(over))
    let x = o
    for (const k of path.slice(0, -1)) x = x[k] = x[k] || {}
    x[path[path.length - 1]] = v
    setOver(o)
    setSaved(false)
  }
  const val = (path: string[]) => {
    let o: Json = over, d: Json = shop
    for (const k of path) { o = o?.[k]; d = d?.[k] }
    return o ?? d
  }
  const num = (path: string[], step = 1) => (
    <input type="number" step={step} value={val(path)} onChange={(e) => set(path, Number(e.target.value))} />
  )
  return (
    <div className="page-pad shop">
      <h1>Shop rates</h1>
      <p className="muted">Every quote uses these. They start as examples: put in your own machine rates, material prices and times. Saved in this workspace only.</p>
      <div className="shop-grid">
        <section>
          <h2>Machine rates ({shop.currency}/h)</h2>
          {Object.keys(shop.machine_rate_per_hour).map((m) => <label key={m} className="shop-row"><span>{m.replace(/_/g, ' ')}</span>{num(['machine_rate_per_hour', m])}</label>)}
          <h2>Setup minutes</h2>
          {Object.keys(shop.setup_minutes).map((m) => <label key={m} className="shop-row"><span>{m.replace(/_/g, ' ')}</span>{num(['setup_minutes', m])}</label>)}
          <h2>Commercial</h2>
          <label className="shop-row"><span>Margin (0.15 = 15%)</span>{num(['margin'], 0.01)}</label>
          <label className="shop-row"><span>Scrap allowance</span>{num(['scrap_rate'], 0.01)}</label>
        </section>
        <section>
          <h2>Materials</h2>
          <table className="mini">
            <thead><tr><th>Class</th><th>g/cm³</th><th>{shop.currency}/kg</th><th>time ×</th></tr></thead>
            <tbody>{Object.keys(shop.materials).map((m) => (
              <tr key={m}><td>{m}</td><td>{num(['materials', m, 'density'], 0.01)}</td><td>{num(['materials', m, 'price_per_kg'], 0.1)}</td><td>{num(['materials', m, 'time_factor'], 0.05)}</td></tr>
            ))}</tbody>
          </table>
          <h2>Cycle constants (aluminium)</h2>
          {Object.keys(shop.cycle).map((m) => <label key={m} className="shop-row"><span>{m.replace(/_/g, ' ')}</span>{num(['cycle', m], 0.05)}</label>)}
        </section>
      </div>
      <div className="row gap sticky-foot">
        <button className="btn primary" onClick={async () => { const r = await api.putShop(over); setShop(r.shop); setSaved(true) }}>Save rates</button>
        <button className="btn" onClick={async () => { const r = await api.putShop({}); setShop(r.shop); setOver({}); setSaved(true) }}>Back to the examples</button>
        {saved && <span className="muted">Saved. Quotes use the new rates.</span>}
      </div>
    </div>
  )
}
