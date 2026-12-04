import { useEffect, useState } from 'react'
import { History } from 'lucide-react'
import { listWorkspaceAuditLogs, type UnifiedAuditLogItem } from '../api/governance'
import {
  Badge,
  EmptyState,
  ErrorBanner,
  SkeletonTableRows,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../components/ui'

export function AuditHistoryPage({ onNavigate }: { onNavigate: (path: string) => void }) {
  const [items, setItems] = useState<UnifiedAuditLogItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    listWorkspaceAuditLogs()
      .then((res) => {
        if (!active) return
        setItems(res.items)
        setError(null)
        setLoading(false)
      })
      .catch((err) => {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Unable to load audit history.')
        setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-[var(--text-primary)]">
          Immutable Audit History
        </h1>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Chronological workspace-scoped feed of approval and execution audit events.
        </p>
      </div>

      {error ? <ErrorBanner message={error} /> : null}

      {loading ? (
        <SkeletonTableRows rows={6} cols={5} />
      ) : items.length === 0 ? (
        <EmptyState
          title="No audit events yet"
          description="Immutable approval and execution audit records will appear here."
          icon={<History className="h-5 w-5" />}
        />
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Source</TableHead>
              <TableHead>Event</TableHead>
              <TableHead>Actor</TableHead>
              <TableHead>Request</TableHead>
              <TableHead>Timestamp</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((log) => (
              <TableRow key={log.id}>
                <TableCell>
                  <Badge variant={log.source === 'approval' ? 'governance' : 'execution'}>
                    {log.source}
                  </Badge>
                </TableCell>
                <TableCell className="text-xs font-medium capitalize">
                  {log.event_type.replace(/_/g, ' ')} → {log.to_status.replace(/_/g, ' ')}
                </TableCell>
                <TableCell className="text-xs text-[var(--text-secondary)]">
                  {log.actor_name ?? 'System'}{' '}
                  {log.identity_verified ? '(verified)' : ''}
                </TableCell>
                <TableCell>
                  <button
                    type="button"
                    onClick={() => onNavigate(`/requests/${log.request_id}`)}
                    className="font-mono text-xs text-[var(--accent-primary)] hover:underline"
                  >
                    {log.request_id.slice(0, 8)}
                  </button>
                </TableCell>
                <TableCell className="tabular-nums text-xs text-[var(--text-muted)]">
                  {new Date(log.created_at).toLocaleString()}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  )
}
