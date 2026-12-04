import { useState, type MouseEvent, type ReactNode } from 'react'
import {
  Activity,
  BookOpen,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  FileText,
  GitBranch,
  History,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  Plug,
  Settings,
  Shield,
  Sun,
  X,
} from 'lucide-react'
import { useAuth, useOptionalAuth } from '../auth/AuthContext'
import { useTheme } from '../theme/ThemeContext'
import { ROLE_LABELS } from '../types/auth'
import { Badge } from './ui/Badge'

interface LayoutProps {
  currentPath: string
  onNavigate: (path: string) => void
  children: ReactNode
}

interface NavItem {
  label: string
  path: string
  icon: ReactNode
  visible: boolean
}

interface NavGroup {
  title: string
  items: NavItem[]
}

function getPageTitle(path: string): string {
  if (path === '/' || path === '/login') return 'Overview'
  if (path === '/requests') return 'Requests'
  if (path === '/requests/new') return 'New Request'
  if (path.startsWith('/requests/')) return 'Request Workspace'
  if (path === '/workflows') return 'Workflows'
  if (path === '/approvals') return 'Approvals'
  if (path === '/executions') return 'Executions'
  if (path === '/knowledge') return 'Knowledge Base'
  if (path === '/audit') return 'Audit History'
  if (path === '/integrations') return 'Integrations'
  if (path === '/workspace') return 'Workspace Settings'
  if (path === '/account') return 'Account Settings'
  return 'OpsBridge AI'
}

function AuthHeaderControls({
  onNavigate,
}: {
  onNavigate: (path: string) => void
}) {
  const { session, activeWorkspace, switchActiveWorkspace, signOut } = useAuth()
  if (!session) return null
  return (
    <>
      {session.workspaces.length > 0 ? (
        <label className="flex items-center">
          <span className="sr-only">Active Workspace</span>
          <select
            aria-label="Active Workspace"
            value={activeWorkspace?.workspace_id ?? ''}
            onChange={(event) => {
              const targetId = event.target.value
              if (targetId && targetId !== activeWorkspace?.workspace_id) {
                void switchActiveWorkspace(targetId)
              }
            }}
            className="max-w-[180px] truncate rounded-lg border border-[var(--border-strong)] bg-[var(--bg-canvas)] px-2.5 py-1 text-xs font-medium text-[var(--text-primary)]"
          >
            {session.workspaces.map((ws) => (
              <option key={ws.workspace_id} value={ws.workspace_id}>
                {ws.workspace_name} ({ROLE_LABELS[ws.role]})
              </option>
            ))}
          </select>
        </label>
      ) : null}

      {activeWorkspace ? (
        <Badge variant="info" className="hidden sm:inline-flex">
          {ROLE_LABELS[activeWorkspace.role]}
        </Badge>
      ) : null}

      <button
        type="button"
        onClick={() => onNavigate('/account')}
        className="hidden rounded-lg px-2.5 py-1 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)] md:inline-flex"
      >
        {session.user.display_name}
      </button>
      <button
        type="button"
        onClick={() => void signOut()}
        aria-label="Sign out"
        className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] px-2.5 py-1 text-xs font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-subtle)]"
      >
        <LogOut className="h-3.5 w-3.5" />
        <span className="hidden sm:inline">Sign out</span>
      </button>
    </>
  )
}

export function Layout({ currentPath, onNavigate, children }: LayoutProps) {
  const {
    hasPermission,
    isAuthenticatedContext,
  } = useOptionalAuth()
  const { resolvedTheme, toggleTheme } = useTheme()
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)

  const navGroups: NavGroup[] = [
    {
      title: 'Operations',
      items: [
        {
          label: 'Overview',
          path: '/',
          icon: <LayoutDashboard className="h-4 w-4 shrink-0" />,
          visible: true,
        },
        {
          label: 'Requests',
          path: '/requests',
          icon: <FileText className="h-4 w-4 shrink-0" />,
          visible: hasPermission('request:read'),
        },
        {
          label: 'Workflows',
          path: '/workflows',
          icon: <GitBranch className="h-4 w-4 shrink-0" />,
          visible: hasPermission('workflow:read'),
        },
        {
          label: 'Approvals',
          path: '/approvals',
          icon: <CheckSquare className="h-4 w-4 shrink-0" />,
          visible: hasPermission('approval:read'),
        },
        {
          label: 'Executions',
          path: '/executions',
          icon: <Activity className="h-4 w-4 shrink-0" />,
          visible: hasPermission('execution:read'),
        },
      ],
    },
    {
      title: 'Knowledge & Audit',
      items: [
        {
          label: 'Knowledge Base',
          path: '/knowledge',
          icon: <BookOpen className="h-4 w-4 shrink-0" />,
          visible: hasPermission('knowledge:read'),
        },
        {
          label: 'Audit History',
          path: '/audit',
          icon: <History className="h-4 w-4 shrink-0" />,
          visible:
            hasPermission('approval:read') || hasPermission('execution:read'),
        },
      ],
    },
    {
      title: 'Administration',
      items: [
        {
          label: 'Integrations',
          path: '/integrations',
          icon: <Plug className="h-4 w-4 shrink-0" />,
          visible: hasPermission('tool:read'),
        },
        {
          label: 'Workspace Settings',
          path: '/workspace',
          icon: <Settings className="h-4 w-4 shrink-0" />,
          visible: isAuthenticatedContext,
        },
        {
          label: 'Account Settings',
          path: '/account',
          icon: <Shield className="h-4 w-4 shrink-0" />,
          visible: isAuthenticatedContext,
        },
      ],
    },
  ]

  const isRouteActive = (itemPath: string) => {
    if (itemPath === '/') return currentPath === '/'
    if (itemPath === '/requests') {
      return (
        currentPath === '/requests' ||
        currentPath.startsWith('/requests/')
      )
    }
    return currentPath === itemPath
  }

  const handleNavClick = (
    event: MouseEvent<HTMLAnchorElement>,
    path: string,
  ) => {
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
    setMobileOpen(false)
    onNavigate(path)
  }

  const pageTitle = getPageTitle(currentPath)

  const sidebarContent = (isMobile: boolean) => (
    <div className="flex h-full flex-col">
      <div className="flex h-14 items-center justify-between border-b border-[var(--border-subtle)] px-4">
        <a
          href="/"
          onClick={(e) => handleNavClick(e, '/')}
          className="flex items-center gap-2.5 text-sm font-semibold tracking-tight text-[var(--text-primary)]"
        >
          <span className="inline-block h-2.5 w-2.5 shrink-0 rounded-full bg-[var(--accent-primary)]" />
          {(!collapsed || isMobile) && <span>OpsBridge AI</span>}
        </a>
        {isMobile ? (
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            aria-label="Close navigation"
            className="rounded-md p-1 text-[var(--text-muted)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)]"
          >
            <X className="h-4 w-4" />
          </button>
        ) : (
          <button
            type="button"
            onClick={() => setCollapsed((prev) => !prev)}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            className="rounded-md p-1 text-[var(--text-muted)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)]"
          >
            {collapsed ? (
              <ChevronRight className="h-4 w-4" />
            ) : (
              <ChevronLeft className="h-4 w-4" />
            )}
          </button>
        )}
      </div>

      <nav
        aria-label="Primary navigation"
        className="flex-1 space-y-5 overflow-y-auto px-3 py-4"
      >
        {navGroups.map((group) => {
          const visibleItems = group.items.filter((i) => i.visible)
          if (visibleItems.length === 0) return null
          return (
            <div key={group.title}>
              {(!collapsed || isMobile) && (
                <p className="mb-1.5 px-2.5 text-[11px] font-medium text-[var(--text-muted)]">
                  {group.title}
                </p>
              )}
              <ul className="space-y-0.5">
                {visibleItems.map((item) => {
                  const active = isRouteActive(item.path)
                  return (
                    <li key={item.path}>
                      <a
                        href={item.path}
                        onClick={(e) => handleNavClick(e, item.path)}
                        aria-current={active ? 'page' : undefined}
                        title={collapsed && !isMobile ? item.label : undefined}
                        className={`flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm font-medium transition-colors ${
                          active
                            ? 'bg-[var(--bg-elevated)] text-[var(--text-primary)]'
                            : 'text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]/60 hover:text-[var(--text-primary)]'
                        }`}
                      >
                        <span
                          className={
                            active
                              ? 'text-[var(--accent-primary)]'
                              : 'text-[var(--text-muted)]'
                          }
                        >
                          {item.icon}
                        </span>
                        {(!collapsed || isMobile) && (
                          <span className="truncate">{item.label}</span>
                        )}
                      </a>
                    </li>
                  )
                })}
              </ul>
            </div>
          )
        })}
      </nav>
    </div>
  )

  return (
    <div className="flex min-h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      {/* Desktop Sidebar */}
      <aside
        className={`hidden shrink-0 border-r border-[var(--border-subtle)] bg-[var(--bg-surface)] transition-[width] duration-150 lg:block ${
          collapsed ? 'w-16' : 'w-60'
        }`}
      >
        {sidebarContent(false)}
      </aside>

      {/* Mobile Navigation Drawer */}
      {mobileOpen ? (
        <div
          className="fixed inset-0 z-50 flex lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Mobile navigation"
        >
          <div
            className="fixed inset-0 bg-black/50"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 w-64 border-r border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            {sidebarContent(true)}
          </aside>
        </div>
      ) : null}

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation"
              className="rounded-md p-1.5 text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)] lg:hidden"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="flex min-w-0 items-center gap-2 text-sm">
              <span className="truncate font-semibold text-[var(--text-primary)]">
                {pageTitle}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            {isAuthenticatedContext ? (
              <AuthHeaderControls onNavigate={onNavigate} />
            ) : null}

            <button
              type="button"
              onClick={toggleTheme}
              aria-label={`Switch to ${resolvedTheme === 'dark' ? 'light' : 'dark'} theme`}
              className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] p-1.5 text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
            >
              {resolvedTheme === 'dark' ? (
                <Sun className="h-4 w-4" />
              ) : (
                <Moon className="h-4 w-4" />
              )}
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
          {children}
        </main>
      </div>
    </div>
  )
}
