import { useCallback, useEffect, useState } from 'react'
import { AuthProvider, useAuth } from './auth/AuthContext'
import { Layout } from './components/Layout'
import { ToastProvider } from './components/ui/Toast'
import { ThemeProvider } from './theme/ThemeContext'
import { AcceptInvitationPage } from './pages/AcceptInvitationPage'
import { AccountSecurityPage } from './pages/AccountSecurityPage'
import { CreateRequestPage } from './pages/CreateRequestPage'
import { ForgotPasswordPage } from './pages/ForgotPasswordPage'
import { HomePage } from './pages/HomePage'
import { KnowledgePage } from './pages/KnowledgePage'
import { LoginPage } from './pages/LoginPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { RequestDetailPage } from './pages/RequestDetailPage'
import { RequestsPage } from './pages/RequestsPage'
import { ResetPasswordPage } from './pages/ResetPasswordPage'
import { ApprovalsPage } from './pages/ApprovalsPage'
import { AuditHistoryPage } from './pages/AuditHistoryPage'
import { ExecutionsPage } from './pages/ExecutionsPage'
import { IntegrationsPage } from './pages/IntegrationsPage'
import { WorkflowsPage } from './pages/WorkflowsPage'
import { WorkspaceAdminPage } from './pages/WorkspaceAdminPage'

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

function AppRouter() {
  const { loading, session, activeWorkspace, workspaceEpoch } = useAuth()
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

  const inviteQueryToken =
    typeof window !== 'undefined'
      ? new URLSearchParams(window.location.search).get('token') ?? ''
      : ''

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-950 text-sm text-slate-300">
        Verifying session...
      </div>
    )
  }

  if (!session) {
    if (currentPath === '/accept-invitation') {
      return (
        <AcceptInvitationPage
          initialToken={inviteQueryToken}
          onDone={() => navigate('/')}
          onBackToLogin={() => navigate('/login')}
        />
      )
    }
    if (currentPath === '/forgot-password') {
      return (
        <ForgotPasswordPage
          onBackToLogin={() => navigate('/login')}
          onOpenResetPassword={() => navigate('/reset-password')}
        />
      )
    }
    if (currentPath === '/reset-password') {
      return (
        <ResetPasswordPage
          initialToken={inviteQueryToken}
          onBackToLogin={() => navigate('/login')}
        />
      )
    }
    return (
      <LoginPage
        onOpenAcceptInvitation={() => navigate('/accept-invitation')}
        onOpenForgotPassword={() => navigate('/forgot-password')}
      />
    )
  }

  if (currentPath === '/accept-invitation') {
    return (
      <Layout currentPath={currentPath} onNavigate={navigate}>
        <AcceptInvitationPage
          initialToken={inviteQueryToken}
          onDone={() => navigate('/workspace')}
        />
      </Layout>
    )
  }

  // Signed-in user without an active workspace is directed cleanly to Workspace creation/invitations
  if (!activeWorkspace && currentPath !== '/account') {
    return (
      <Layout currentPath="/workspace" onNavigate={navigate}>
        <WorkspaceAdminPage key={`ws-${workspaceEpoch}`} onNavigate={navigate} />
      </Layout>
    )
  }

  const detailId = matchDetailId(currentPath)
  const scopeKey = `${activeWorkspace?.workspace_id ?? 'none'}-${workspaceEpoch}`

  let content
  if (currentPath === '/' || currentPath === '/login') {
    content = <HomePage key={`home-${scopeKey}`} onNavigate={navigate} />
  } else if (currentPath === '/requests') {
    content = <RequestsPage key={`reqs-${scopeKey}`} onNavigate={navigate} />
  } else if (currentPath === '/requests/new') {
    content = (
      <CreateRequestPage key={`new-req-${scopeKey}`} onNavigate={navigate} />
    )
  } else if (currentPath === '/knowledge') {
    content = <KnowledgePage key={`kb-${scopeKey}`} />
  } else if (currentPath === '/workspace') {
    content = (
      <WorkspaceAdminPage key={`ws-${scopeKey}`} onNavigate={navigate} />
    )
  } else if (currentPath === '/account') {
    content = <AccountSecurityPage key={`acct-${scopeKey}`} />
  } else if (currentPath === '/workflows') {
    content = <WorkflowsPage key={`wf-${scopeKey}`} onNavigate={navigate} />
  } else if (currentPath === '/approvals') {
    content = <ApprovalsPage key={`app-${scopeKey}`} onNavigate={navigate} />
  } else if (currentPath === '/executions') {
    content = <ExecutionsPage key={`exec-${scopeKey}`} onNavigate={navigate} />
  } else if (currentPath === '/audit') {
    content = <AuditHistoryPage key={`audit-${scopeKey}`} onNavigate={navigate} />
  } else if (currentPath === '/integrations') {
    content = <IntegrationsPage key={`int-${scopeKey}`} />
  } else if (detailId !== null) {
    content = (
      <RequestDetailPage
        key={`${detailId}-${scopeKey}`}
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

export function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <AppRouter />
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  )
}

export default App
