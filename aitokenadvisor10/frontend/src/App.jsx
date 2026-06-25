import { useState } from 'react'
import './App.css'
import Dashboard from './Dashboard.jsx'
import ByModel from './ByModel.jsx'
import ByProject from './ByProject.jsx'
import Sessions from './Sessions.jsx'
import Caps from './Caps.jsx'
import Sources from './Sources.jsx'

const TABS = [
  { id: 'dashboard', label: 'Dashboard', Component: Dashboard },
  { id: 'by_model', label: 'By model', Component: ByModel },
  { id: 'by_project', label: 'By project', Component: ByProject },
  { id: 'sessions', label: 'Sessions', Component: Sessions },
  { id: 'caps', label: 'Caps', Component: Caps },
  { id: 'sources', label: 'Sources & Settings', Component: Sources },
]

export default function App() {
  const [active, setActive] = useState('dashboard')
  const ActiveComponent = TABS.find((t) => t.id === active)?.Component ?? Dashboard

  return (
    <div className="app">
      <header className="topnav">
        <div className="brand">
          <span className="brand-mark">▮</span>
          <span className="brand-name">aitokenadvisor10</span>
          <span className="brand-sub">Claude token usage</span>
        </div>
        <nav className="tabs">
          {TABS.map((t) => (
            <button
              key={t.id}
              className={`tab${active === t.id ? ' tab-active' : ''}`}
              onClick={() => setActive(t.id)}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </header>
      <main className="content">
        <ActiveComponent />
      </main>
      <footer className="foot">
        Figures are approximate. Cost from the Admin Cost API is authoritative where available;
        estimates and notional costs are indicative only.
      </footer>
    </div>
  )
}
