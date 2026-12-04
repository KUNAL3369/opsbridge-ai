import { useEffect, useState } from 'react'
import { Activity } from 'lucide-react'
import { listWorkspaceExecutions, type GovernanceExecutionItem } from '../api/governance'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Select,
  SkeletonTableRows,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../components/ui'

export function ExecutionsPage({ onNavigate }: { onNavigate: (path: string) => void }) {
  const [items, setItems] = useState<GovernanceExecutionItem[]>([])
  const [statusFilter, setStatusFilter] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    listWorkspaceExecutions(statusFilter || undefined)
      .then((res) => {
        if (!active) return
        setItems(res.items)
        setError(null)
        setLoading(false)
      })
      .catch((err) => {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Unable to load executions.')
        setLoading(false)
      })
    return () => {
      active = false
    }
  }, [statusFilter])

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-[var(--text-primary)]">
            Tool Executions
          </h1>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">
            Controlled simulated and external tool executions with idempotency and audit tracking.
          </p>
        </div>
        <div className="w-48">
          <Select
            aria-label="Filter execution status"
            value={statusFilter}
            onChange={(e) => {
              setLoading(true)
              setStatusFilter(e.target.value)
            }}
          >
            <option value="">All statuses</option>
            <option value="succeeded">Succeeded</option>
            <option value="failed">Failed</option>
            <option value="running">Running</option>
            <option value="interrupted">Interrupted</option>
            <option value="unknown_outcome">Unknown Outcome</option>
          </Select>
        </div>
      </div>

      {error ? <ErrorBanner message={error} /> : null}

      {loading ? (
        <SkeletonTableRows rows={5} cols={5} />
      ) : items.length === 0 ? (
        <EmptyState
          title="No tool executions recorded"
          description="Executions triggered from approved requests will appear here."
          icon={<Activity className="h-5 w-5" />}
        />
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Request</TableHead>
              <TableHead>Tool</TableHead>
              <TableHead>Risk</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Executor</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((ex) => (
              <TableRow key={ex.id}>
                <TableCell>
                  <button
                    type="button"
                    onClick={() => onNavigate(`/requests/${ex.request_id}`)}
                    className="font-medium text-[var(--accent-primary)] hover:underline"
                  >
                    {ex.request_title}
                  </button>
                </TableCell>
                <TableCell className="font-mono text-xs">{ex.tool_name}</TableCell>
                <TableCell>
                  <Badge variant={ex.tool_risk === 'external_write' ? 'danger' : 'neutral'}>
                    {ex.tool_risk}
                  </Badge>
                </TableCell>
                <TableCell>
                  <Badge
                    variant={
                      ex.status === 'succeeded'
                        ? 'execution'
                        : ex.status === 'unknown_outcome' || ex.status === 'failed'
                          ? 'danger'
                          : 'warning'
                    }
                  >
                    {ex.status}
                  </Badge>
                </TableCell>
                <TableCell className="text-xs text-[var(--text-secondary)]">
                  {ex.executed_by ?? '—'}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  )
}
