import { useCallback, useEffect, useState } from 'react'
import { Layout } from './components/Layout'
import { CreateRequestPage } from './pages/CreateRequestPage'
import { HomePage } from './pages/HomePage'
import { KnowledgePage } from './pages/KnowledgePage'
import { NotFoundPage } from './pages/NotFoundPage'
import { RequestDetailPage } from './pages/RequestDetailPage'
import { RequestsPage } from './pages/RequestsPage'

function normalizePath(pathname: string): string {
  if (!pathname || pathname === '/') {
    return '/'
  }
  const stripped = pathname.replace(/\/+$/, '')
  return stripped || '/'
}

function matchDetailId(path: string): string | null {
  const match = /^\/requests\/([^/]+)$/.exec(path)
  if (!match) return null
  const segment = match[1]
  if (segment === 'new') return null
  return decodeURIComponent(segment)
}

export function App() {
  const [currentPath, setCurrentPath] = useState<string>(() =>
    normalizePath(window.location.pathname),
  )
  const [routeNotice, setRouteNotice] = useState<string | null>(null)

  useEffect(() => {
    const handlePopState = () => {
      setCurrentPath(normalizePath(window.location.pathname))
      setRouteNotice(null)
    }

    window.addEventListener('popstate', handlePopState)
    return () => window.removeEventListener('popstate', handlePopState)
  }, [])

  const navigate = useCallback((targetPath: string, notice?: string) => {
    const normalized = normalizePath(targetPath)
    if (normalizePath(window.location.pathname) !== normalized) {
      window.history.pushState({}, '', normalized)
    }
    setCurrentPath(normalized)
    setRouteNotice(notice ?? null)
  }, [])

  const detailId = matchDetailId(currentPath)

  let content
  if (currentPath === '/') {
    content = <HomePage onNavigate={navigate} />
  } else if (currentPath === '/requests') {
    content = <RequestsPage onNavigate={navigate} />
  } else if (currentPath === '/requests/new') {
    content = <CreateRequestPage onNavigate={navigate} />
  } else if (currentPath === '/knowledge') {
    content = <KnowledgePage />
  } else if (detailId !== null) {
    content = (
      <RequestDetailPage
        key={detailId}
        requestId={detailId}
        initialNotice={routeNotice}
        onNavigate={navigate}
      />
    )
  } else {
    content = <NotFoundPage path={currentPath} onNavigate={navigate} />
  }

  return (
    <Layout currentPath={currentPath} onNavigate={navigate}>
      {content}
    </Layout>
  )
}

export default App
