import type { HTMLAttributes, ReactNode, TdHTMLAttributes, ThHTMLAttributes } from 'react'

export function Table({
  children,
  className = '',
}: {
  children: ReactNode
  className?: string
}) {
  return (
    <div className="w-full overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
      <table className={`w-full border-collapse text-left text-sm ${className}`}>
        {children}
      </table>
    </div>
  )
}

export function TableHeader({
  children,
  className = '',
}: {
  children: ReactNode
  className?: string
}) {
  return (
    <thead
      className={`border-b border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-xs font-medium text-[var(--text-secondary)] ${className}`}
    >
      {children}
    </thead>
  )
}

export function TableBody({
  children,
  className = '',
}: {
  children: ReactNode
  className?: string
}) {
  return (
    <tbody
      className={`divide-y divide-[var(--border-subtle)] text-[var(--text-primary)] ${className}`}
    >
      {children}
    </tbody>
  )
}

export function TableRow({
  children,
  className = '',
  ...rest
}: HTMLAttributes<HTMLTableRowElement>) {
  return (
    <tr
      className={`transition-colors hover:bg-[var(--bg-elevated)]/60 ${className}`}
      {...rest}
    >
      {children}
    </tr>
  )
}

export function TableHead({
  children,
  className = '',
  ...rest
}: ThHTMLAttributes<HTMLTableCellElement>) {
  return (
    <th className={`px-4 py-3 font-medium ${className}`} {...rest}>
      {children}
    </th>
  )
}

export function TableCell({
  children,
  className = '',
  ...rest
}: TdHTMLAttributes<HTMLTableCellElement>) {
  return (
    <td className={`px-4 py-3 align-middle ${className}`} {...rest}>
      {children}
    </td>
  )
}
