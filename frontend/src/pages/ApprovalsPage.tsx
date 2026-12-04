import { useEffect, useState } from 'react'
import { CheckSquare } from 'lucide-react'
import { listWorkspaceApprovals, type GovernanceApprovalItem } from '../api/governance'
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

export function ApprovalsPage({ onNavigate }: { onNavigate: (path: string) => void }) {
  const [items, setItems] = useState<GovernanceApprovalItem[]>([])
  const [statusFilter, setStatusFilter] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    listWorkspaceApprovals(statusFilter || undefined)
      .then((res) => {
        if (!active) return
        setItems(res.items)
        setError(null)
        setLoading(false)
      })
      .catch((err) => {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Unable to load approvals.')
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
            Human Approvals
          </h1>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">
            Workspace-scoped approval queue. Separation of duties prevents self-approval.
          </p>
        </div>
        <div className="w-48">
          <Select
            aria-label="Filter approval status"
            value={statusFilter}
            onChange={(e) => {
              setLoading(true)
              setStatusFilter(e.target.value)
            }}
          >
            <option value="">All statuses</option>
            <option value="pending">Pending</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
            <option value="cancelled">Cancelled</option>
            <option value="superseded">Superseded</option>
          </Select>
        </div>
      </div>

      {error ? <ErrorBanner message={error} /> : null}

      {loading ? (
        <SkeletonTableRows rows={5} cols={5} />
      ) : items.length === 0 ? (
        <EmptyState
          title="No approvals found"
          description="Approval requests created from operational workflows will appear here."
          icon={<CheckSquare className="h-5 w-5" />}
        />
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Request</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Bound Tool</TableHead>
              <TableHead>Requested By</TableHead>
              <TableHead>Decided By</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((app) => (
              <TableRow key={app.id}>
                <TableCell>
                  <button
                    type="button"
                    onClick={() => onNavigate(`/requests/${app.request_id}`)}
                    className="font-medium text-[var(--accent-primary)] hover:underline"
                  >
                    {app.request_title}
                  </button>
                </TableCell>
                <TableCell>
                  <Badge
                    variant={
                      app.status === 'approved'
                        ? 'success'
                        : app.status === 'pending'
                          ? 'governance'
                          : app.status === 'rejected'
                            ? 'danger'
                            : 'neutral'
                    }
                  >
                    {app.status}
                  </Badge>
                </TableCell>
                <TableCell className="font-mono text-xs text-[var(--text-secondary)]">
                  {app.bound_tool_name ?? '—'}
                </TableCell>
                <TableCell className="text-xs text-[var(--text-secondary)]">
                  {app.created_by ?? '—'}
                </TableCell>
                <TableCell className="text-xs text-[var(--text-secondary)]">
                  {app.decided_by ?? '—'}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  )
}
