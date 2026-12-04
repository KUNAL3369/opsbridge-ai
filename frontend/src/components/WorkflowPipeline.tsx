import { CheckCircle2, Circle, Clock, ShieldCheck, XCircle, Zap } from 'lucide-react'
import type { ApprovalSummary } from '../types/approval'
import type { ExecutionSummary } from '../types/execution'
import type { WorkflowRunResponse } from '../types/workflow'
import { Badge } from './ui/Badge'

interface WorkflowPipelineProps {
  workflowRun: WorkflowRunResponse | null
  approvals?: ApprovalSummary[]
  executions?: ExecutionSummary[]
}

const LANGGRAPH_NODES = [
  { id: 'load_request', label: 'Load Request' },
  { id: 'understand_request', label: 'Understand' },
  { id: 'retrieve_knowledge', label: 'Retrieve RAG' },
  { id: 'evaluate_evidence', label: 'Evaluate' },
  { id: 'generate_recommendation', label: 'Recommend' },
  { id: 'persist_workflow_run', label: 'Persist Run' },
] as const

export function WorkflowPipeline({
  workflowRun,
  approvals = [],
  executions = [],
}: WorkflowPipelineProps) {
  const wfStatus = workflowRun?.workflow_status ?? null
  const latestApproval = approvals[0] ?? null
  const latestExecution = executions[0] ?? null

  return (
    <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold text-[var(--text-primary)]">
            LangGraph Pipeline &amp; Governance Gates
          </h3>
          <p className="text-[11px] text-[var(--text-muted)]">
            6 deterministic LangGraph nodes (advisory) followed by human authorization and controlled execution.
          </p>
        </div>
        {wfStatus ? (
          <Badge variant={wfStatus === 'completed' ? 'ai' : 'danger'}>
            Workflow: {wfStatus}
          </Badge>
        ) : (
          <Badge variant="neutral">Not yet run</Badge>
        )}
      </div>

      <ol
        aria-label="Workflow and governance stages"
        className="mt-4 grid gap-2 sm:grid-cols-4 lg:grid-cols-8"
      >
        {LANGGRAPH_NODES.map((node) => {
          const isCompleted = wfStatus === 'completed'
          const isFailed = wfStatus === 'failed'
          return (
            <li
              key={node.id}
              className={`flex items-center gap-2 rounded-lg border px-2.5 py-2 text-xs ${
                isCompleted
                  ? 'border-[var(--accent-ai-border)] bg-[var(--accent-ai-bg)] text-[var(--accent-ai)]'
                  : isFailed
                    ? 'border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] text-[var(--status-danger)]'
                    : 'border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-muted)]'
              }`}
            >
              {isCompleted ? (
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
              ) : isFailed ? (
                <XCircle className="h-3.5 w-3.5 shrink-0" />
              ) : (
                <Circle className="h-3.5 w-3.5 shrink-0" />
              )}
              <span className="truncate font-medium">{node.label}</span>
            </li>
          )
        })}

        {/* Gate 7: Human Approval */}
        <li
          className={`flex items-center gap-2 rounded-lg border px-2.5 py-2 text-xs ${
            latestApproval?.status === 'approved'
              ? 'border-[var(--status-success-border)] bg-[var(--status-success-bg)] text-[var(--status-success)]'
              : latestApproval?.status === 'pending'
                ? 'border-[var(--accent-governance-border)] bg-[var(--accent-governance-bg)] text-[var(--accent-governance)]'
                : latestApproval?.status === 'rejected'
                  ? 'border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] text-[var(--status-danger)]'
                  : 'border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-muted)]'
          }`}
        >
          {latestApproval?.status === 'pending' ? (
            <Clock className="h-3.5 w-3.5 shrink-0" />
          ) : (
            <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
          )}
          <span className="truncate font-medium">
            {latestApproval ? `Approval: ${latestApproval.status}` : 'Human Gate'}
          </span>
        </li>

        {/* Gate 8: Controlled Execution */}
        <li
          className={`flex items-center gap-2 rounded-lg border px-2.5 py-2 text-xs ${
            latestExecution?.status === 'succeeded'
              ? 'border-[var(--accent-execution-border)] bg-[var(--accent-execution-bg)] text-[var(--accent-execution)]'
              : latestExecution?.status === 'failed' ||
                  latestExecution?.status === 'unknown_outcome'
                ? 'border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] text-[var(--status-danger)]'
                : 'border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-muted)]'
          }`}
        >
          <Zap className="h-3.5 w-3.5 shrink-0" />
          <span className="truncate font-medium">
            {latestExecution ? `Exec: ${latestExecution.status}` : 'Execution'}
          </span>
        </li>
      </ol>
    </div>
  )
}
