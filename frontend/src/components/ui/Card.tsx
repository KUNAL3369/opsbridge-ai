import type { HTMLAttributes, ReactNode } from 'react'

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode
}

export function Card({ children, className = '', ...rest }: CardProps) {
  return (
    <div
      className={`rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] ${className}`}
      {...rest}
    >
      {children}
    </div>
  )
}

export function CardHeader({
  children,
  className = '',
  ...rest
}: CardProps) {
  return (
    <div
      className={`border-b border-[var(--border-subtle)] px-5 py-4 ${className}`}
      {...rest}
    >
      {children}
    </div>
  )
}

export function CardTitle({
  children,
  className = '',
}: {
  children: ReactNode
  className?: string
}) {
  return (
    <h2
      className={`text-sm font-semibold tracking-tight text-[var(--text-primary)] ${className}`}
    >
      {children}
    </h2>
  )
}

export function CardDescription({
  children,
  className = '',
}: {
  children: ReactNode
  className?: string
}) {
  return (
    <p className={`mt-1 text-xs text-[var(--text-secondary)] ${className}`}>
      {children}
    </p>
  )
}

export function CardContent({ children, className = '', ...rest }: CardProps) {
  return (
    <div className={`p-5 ${className}`} {...rest}>
      {children}
    </div>
  )
}
