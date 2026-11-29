import type { MouseEvent, ReactNode } from 'react'

interface LayoutProps {
  currentPath: string
  onNavigate: (path: string) => void
  children: ReactNode
}

const NAV_ITEMS = [
  { label: 'Home', path: '/' },
  { label: 'Requests', path: '/requests' },
  { label: 'Create Request', path: '/requests/new' },
  { label: 'Knowledge Base', path: '/knowledge' },
]

export function Layout({ currentPath, onNavigate, children }: LayoutProps) {
  const handleNavClick = (event: MouseEvent<HTMLAnchorElement>, path: string) => {
    if (
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey ||
      event.button !== 0
    ) {
      return
    }
    event.preventDefault()
    onNavigate(path)
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/90">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4">
          <a
            href="/"
            onClick={(event) => handleNavClick(event, '/')}
            className="flex items-center gap-2 text-lg font-semibold tracking-tight text-white"
          >
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-sky-400" />
            OpsBridge AI
          </a>

          <nav aria-label="Primary navigation" className="flex items-center gap-2">
            {NAV_ITEMS.map((item) => {
              const isActive =
                item.path === '/'
                  ? currentPath === '/'
                  : item.path === '/requests'
                    ? currentPath === '/requests' ||
                      (currentPath.startsWith('/requests/') &&
                        currentPath !== '/requests/new')
                    : currentPath === item.path

              return (
                <a
                  key={item.path}
                  href={item.path}
                  onClick={(event) => handleNavClick(event, item.path)}
                  aria-current={isActive ? 'page' : undefined}
                  className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                    isActive
                      ? 'bg-sky-500/20 text-sky-300 ring-1 ring-sky-500/40'
                      : 'text-slate-300 hover:bg-slate-800 hover:text-white'
                  }`}
                >
                  {item.label}
                </a>
              )
            })}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-6 py-8">{children}</main>
    </div>
  )
}
