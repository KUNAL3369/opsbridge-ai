import { useId, type SelectHTMLAttributes } from 'react'

export interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  label?: string
  hint?: string
  error?: string | null
}

export function Select({
  label,
  hint,
  error,
  id,
  className = '',
  children,
  ...rest
}: SelectProps) {
  const autoId = useId()
  const selectId = id ?? autoId

  return (
    <div className="space-y-1.5">
      {label ? (
        <label
          htmlFor={selectId}
          className="block text-xs font-medium text-[var(--text-secondary)]"
        >
          {label}
        </label>
      ) : null}
      <select
        id={selectId}
        aria-invalid={error ? 'true' : undefined}
        className={`w-full rounded-lg border bg-[var(--bg-canvas)] px-3 py-2 text-sm text-[var(--text-primary)] transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${
          error
            ? 'border-[var(--status-danger)]'
            : 'border-[var(--border-strong)] focus:border-[var(--accent-primary)]'
        } ${className}`}
        {...rest}
      >
        {children}
      </select>
      {error ? (
        <p role="alert" className="text-xs text-[var(--status-danger)]">
          {error}
        </p>
      ) : hint ? (
        <p className="text-xs text-[var(--text-muted)]">{hint}</p>
      ) : null}
    </div>
  )
}
