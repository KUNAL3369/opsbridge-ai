import type { ReactNode } from 'react'

export type BadgeVariant =
  | 'neutral'
  | 'info'
  | 'ai'
  | 'governance'
  | 'execution'
  | 'success'
  | 'warning'
  | 'danger'

export interface BadgeProps {
  variant?: BadgeVariant
  children: ReactNode
  className?: string
}

const VARIANT_CLASSES: Record<BadgeVariant, string> = {
  neutral:
    'border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]',
  info: 'border-sky-500/30 bg-sky-500/10 text-sky-600 dark:text-sky-300',
  ai: 'border-[var(--accent-ai-border)] bg-[var(--accent-ai-bg)] text-[var(--accent-ai)]',
  governance:
    'border-[var(--accent-governance-border)] bg-[var(--accent-governance-bg)] text-[var(--accent-governance)]',
  execution:
    'border-[var(--accent-execution-border)] bg-[var(--accent-execution-bg)] text-[var(--accent-execution)]',
  success:
    'border-[var(--status-success-border)] bg-[var(--status-success-bg)] text-[var(--status-success)]',
  warning:
    'border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning)]',
  danger:
    'border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] text-[var(--status-danger)]',
}

export function Badge({
  variant = 'neutral',
  children,
  className = '',
}: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium leading-tight ${VARIANT_CLASSES[variant]} ${className}`}
    >
      {children}
    </span>
  )
}
