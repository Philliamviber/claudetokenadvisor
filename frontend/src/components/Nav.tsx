import { NavLink } from 'react-router-dom';

const links = [
  { to: '/', label: 'Dashboard' },
  { to: '/sessions', label: 'Sessions' },
  { to: '/prompts', label: 'Prompts' },
  { to: '/stats', label: 'Stats' },
  { to: '/timeline', label: 'Timeline' },
  { to: '/advisor', label: 'Advisor' },
  { to: '/settings', label: 'Settings' },
];

export default function Nav() {
  return (
    <nav className="border-b" style={{ borderColor: 'var(--border)', background: 'var(--surface)' }}>
      <div className="max-w-7xl mx-auto px-4 flex items-center gap-1 h-12">
        <span className="font-semibold mr-4 text-base" style={{ color: 'var(--accent)' }}>
          ClaudeTokenAdvisor
        </span>
        {links.map(l => (
          <NavLink
            key={l.to}
            to={l.to}
            end={l.to === '/'}
            className={({ isActive }) =>
              `px-3 py-1 rounded text-sm transition-colors ${
                isActive
                  ? 'font-semibold'
                  : 'opacity-70 hover:opacity-100'
              }`
            }
            style={({ isActive }) =>
              isActive
                ? { background: 'var(--accent-light)', color: 'var(--accent)' }
                : { color: 'var(--text)' }
            }
          >
            {l.label}
          </NavLink>
        ))}
      </div>
    </nav>
  );
}
