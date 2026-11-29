import {
  PRIORITY_LABELS,
  STATUS_LABELS,
  type RequestPriority,
  type RequestStatus,
} from '../types/request'

const STATUS_STYLES: Record<RequestStatus, string> = {
  submitted: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  under_review: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30',
  awaiting_information: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  resolved: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  rejected: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  cancelled: 'bg-slate-500/15 text-slate-300 border-slate-500/30',
}

const PRIORITY_STYLES: Record<RequestPriority, string> = {
  low: 'bg-slate-500/15 text-slate-300 border-slate-500/30',
  medium: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  high: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  urgent: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
}

export function StatusBadge({ status }: { status: RequestStatus }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${STATUS_STYLES[status]}`}
    >
      {STATUS_LABELS[status]}
    </span>
  )
}

export function PriorityBadge({ priority }: { priority: RequestPriority }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${PRIORITY_STYLES[priority]}`}
    >
      {PRIORITY_LABELS[priority]}
    </span>
  )
}
