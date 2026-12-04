import { useEffect, useState } from 'react'
import { GitBranch } from 'lucide-react'
import { listWorkspaceWorkflows, type WorkflowListItem } from '../api/governance'
import { WorkflowPipeline } from '../components/WorkflowPipeline'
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

export function WorkflowsPage({ onNavigate }: { onNavigate: (path: string) => void }) {
  const [items, setItems] = useState<WorkflowListItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    listWorkspaceWorkflows()
      .then((res) => {
        if (!active) return
        setItems(res.items)
        setError(null)
        setLoading(false)
      })
      .catch((err) => {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Unable to load workflows.')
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
          LangGraph Workflows
        </h1>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Workspace-scoped AI operations workflow runs and evidence evaluations.
        </p>
      </div>

      <WorkflowPipeline workflowRun={null} />

      {error ? <ErrorBanner message={error} /> : null}

      {loading ? (
        <SkeletonTableRows rows={5} cols={5} />
      ) : items.length === 0 ? (
        <EmptyState
          title="No workflow runs yet"
          description="Run the AI Operations Assistant from any request to inspect LangGraph recommendations."
          icon={<GitBranch className="h-5 w-5" />}
        />
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Request</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Evidence</TableHead>
              <TableHead>Recommendation</TableHead>
              <TableHead>Created</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((wf) => (
              <TableRow key={wf.id}>
                <TableCell>
                  <button
                    type="button"
                    onClick={() => onNavigate(`/requests/${wf.request_id}`)}
                    className="font-medium text-[var(--accent-primary)] hover:underline"
                  >
                    {wf.request_title}
                  </button>
                </TableCell>
                <TableCell>
                  <Badge variant={wf.workflow_status === 'completed' ? 'ai' : 'danger'}>
                    {wf.workflow_status}
                  </Badge>
                </TableCell>
                <TableCell className="capitalize text-xs text-[var(--text-secondary)]">
                  {wf.evidence_status?.replace(/_/g, ' ') ?? '—'}
                </TableCell>
                <TableCell className="capitalize text-xs text-[var(--text-secondary)]">
                  {wf.recommendation_status?.replace(/_/g, ' ') ?? '—'}
                </TableCell>
                <TableCell className="tabular-nums text-xs text-[var(--text-muted)]">
                  {new Date(wf.created_at).toLocaleString()}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  )
}
