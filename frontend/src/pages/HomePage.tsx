import { useEffect, useState } from 'react'
import {
  Activity,
  BookOpen,
  CheckSquare,
  FileText,
  Plus,
} from 'lucide-react'
import {
  getDashboardSummary,
  type DashboardSummaryResponse,
} from '../api/dashboard'
import { useOptionalAuth } from '../auth/AuthContext'
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  ErrorBanner,
  Skeleton,
} from '../components/ui'

interface HomePageProps {
  onNavigate: (path: string) => void
}

function DistributionBars({
  title,
  data,
  tone = 'primary',
}: {
  title: string
  data: Record<string, number> | null
  tone?: 'primary' | 'execution'
}) {
  if (data === null) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>{title}</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-xs text-[var(--text-muted)]">
            Unavailable for your current role.
          </p>
        </CardContent>
      </Card>
    )
  }

  const entries = Object.entries(data)
  const total = entries.reduce((acc, [, v]) => acc + v, 0)

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>
        {entries.length === 0 ? (
          <p className="text-xs text-[var(--text-muted)]">No records yet.</p>
        ) : (
          <div className="space-y-3">
            {entries.map(([key, count]) => {
              const pct = total > 0 ? Math.round((count / total) * 100) : 0
              return (
                <div key={key} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="capitalize text-[var(--text-secondary)]">
                      {key.replace(/_/g, ' ')}
                    </span>
                    <span className="font-medium tabular-nums text-[var(--text-primary)]">
                      {count} ({pct}%)
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--bg-elevated)]">
                    <div
                      className={`h-full rounded-full ${
                        tone === 'execution'
                          ? 'bg-[var(--accent-execution)]'
                          : 'bg-[var(--accent-primary)]'
                      }`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </CardContent>
    </Card>
  )
}

export function HomePage({ onNavigate }: HomePageProps) {
  const { activeWorkspace, hasPermission } = useOptionalAuth()
  const canCreateRequest = hasPermission('request:create')
  const [summary, setSummary] = useState<DashboardSummaryResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [reloadTick, setReloadTick] = useState(0)

  useEffect(() => {
    let active = true
    getDashboardSummary()
      .then((res) => {
        if (!active) return
        setSummary(res)
        setError(null)
        setLoading(false)
      })
      .catch((err) => {
        if (!active) return
        setError(
          err instanceof Error
            ? err.message
            : 'Unable to load workspace dashboard.',
        )
        setLoading(false)
      })
    return () => {
      active = false
    }
  }, [reloadTick])

  const succeededExecutions =
    summary?.executions_by_status !== null &&
    summary?.executions_by_status !== undefined
      ? (summary.executions_by_status.succeeded ?? 0)
      : null

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
            {activeWorkspace
              ? `${activeWorkspace.workspace_name} Overview`
              : 'Operations Overview'}
          </h1>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">
            Workspace-scoped operational telemetry, governance queues, and recent activity.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => onNavigate('/requests')}
          >
            View Requests
          </Button>
          {canCreateRequest ? (
            <Button
              variant="primary"
              size="sm"
              onClick={() => onNavigate('/requests/new')}
            >
              <Plus className="h-3.5 w-3.5" />
              Create Request
            </Button>
          ) : null}
        </div>
      </div>

      {error ? (
        <ErrorBanner
          message={error}
          onRetry={() => {
            setLoading(true)
            setReloadTick((t) => t + 1)
          }}
        />
      ) : null}

      {loading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Card key={i}>
              <CardContent className="space-y-2">
                <Skeleton className="h-3 w-24" />
                <Skeleton className="h-7 w-16" />
              </CardContent>
            </Card>
          ))}
        </div>
      ) : summary ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card>
              <CardContent className="flex items-start justify-between">
                <div>
                  <p className="text-xs font-medium text-[var(--text-secondary)]">
                    Total Requests
                  </p>
                  <p className="mt-1.5 text-2xl font-semibold tabular-nums text-[var(--text-primary)]">
                    {summary.requests_total ?? '—'}
                  </p>
                  {summary.requests_active !== null ? (
                    <p className="mt-1 text-xs text-[var(--text-muted)]">
                      {summary.requests_active} active
                    </p>
                  ) : null}
                </div>
                <FileText className="h-4 w-4 text-[var(--accent-primary)]" />
              </CardContent>
            </Card>

            <Card>
              <CardContent className="flex items-start justify-between">
                <div>
                  <p className="text-xs font-medium text-[var(--text-secondary)]">
                    Pending Approvals
                  </p>
                  <p className="mt-1.5 text-2xl font-semibold tabular-nums text-[var(--text-primary)]">
                    {summary.pending_approvals_count ?? '—'}
                  </p>
                  <p className="mt-1 text-xs text-[var(--text-muted)]">
                    Human governance gate
                  </p>
                </div>
                <CheckSquare className="h-4 w-4 text-[var(--accent-governance)]" />
              </CardContent>
            </Card>

            <Card>
              <CardContent className="flex items-start justify-between">
                <div>
                  <p className="text-xs font-medium text-[var(--text-secondary)]">
                    Succeeded Executions
                  </p>
                  <p className="mt-1.5 text-2xl font-semibold tabular-nums text-[var(--text-primary)]">
                    {succeededExecutions ?? '—'}
                  </p>
                  <p className="mt-1 text-xs text-[var(--text-muted)]">
                    Audited tool runs
                  </p>
                </div>
                <Activity className="h-4 w-4 text-[var(--accent-execution)]" />
              </CardContent>
            </Card>

            <Card>
              <CardContent className="flex items-start justify-between">
                <div>
                  <p className="text-xs font-medium text-[var(--text-secondary)]">
                    Knowledge Documents
                  </p>
                  <p className="mt-1.5 text-2xl font-semibold tabular-nums text-[var(--text-primary)]">
                    {summary.knowledge_documents_total ?? '—'}
                  </p>
                  {summary.knowledge_documents_completed !== null ? (
                    <p className="mt-1 text-xs text-[var(--text-muted)]">
                      {summary.knowledge_documents_completed} indexed
                    </p>
                  ) : null}
                </div>
                <BookOpen className="h-4 w-4 text-[var(--accent-ai)]" />
              </CardContent>
            </Card>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <DistributionBars
              title="Request Status Distribution"
              data={summary.requests_by_status}
              tone="primary"
            />
            <DistributionBars
              title="Execution Outcomes"
              data={summary.executions_by_status}
              tone="execution"
            />
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Recent Operational Activity</CardTitle>
            </CardHeader>
            <CardContent>
              {summary.recent_activity.length === 0 ? (
                <EmptyState
                  title="No recent activity"
                  description="Submit an operational request to begin tracking AI analysis, approvals, and executions."
                />
              ) : (
                <ul className="divide-y divide-[var(--border-subtle)]">
                  {summary.recent_activity.map((item) => (
                    <li
                      key={item.id}
                      className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs"
                    >
                      <div className="flex items-center gap-2.5">
                        <Badge
                          variant={
                            item.source === 'approval'
                              ? 'governance'
                              : item.source === 'execution'
                                ? 'execution'
                                : 'info'
                          }
                        >
                          {item.source}
                        </Badge>
                        <button
                          type="button"
                          onClick={() => onNavigate(`/requests/${item.request_id}`)}
                          className="font-medium text-[var(--text-primary)] hover:underline"
                        >
                          {item.title}
                        </button>
                      </div>
                      <div className="flex items-center gap-3 text-[var(--text-muted)]">
                        <span className="capitalize">
                          {item.status.replace(/_/g, ' ')}
                        </span>
                        <span className="tabular-nums">
                          {new Date(item.timestamp).toLocaleString()}
                        </span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  )
}
