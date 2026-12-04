import { useId, type KeyboardEvent, type ReactNode } from 'react'

export interface TabItem {
  id: string
  label: string
  badge?: string | number
  content: ReactNode
}

export interface TabsProps {
  items: TabItem[]
  activeId: string
  onChange: (id: string) => void
  ariaLabel?: string
}

export function Tabs({
  items,
  activeId,
  onChange,
  ariaLabel = 'Sections',
}: TabsProps) {
  const baseId = useId()
  const activeItem = items.find((item) => item.id === activeId) ?? items[0]

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, idx: number) => {
    if (event.key === 'ArrowRight') {
      event.preventDefault()
      const next = items[(idx + 1) % items.length]
      if (next) onChange(next.id)
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault()
      const prev = items[(idx - 1 + items.length) % items.length]
      if (prev) onChange(prev.id)
    }
  }

  return (
    <div className="space-y-4">
      <div
        role="tablist"
        aria-label={ariaLabel}
        className="flex flex-wrap gap-1 border-b border-[var(--border-subtle)]"
      >
        {items.map((item, idx) => {
          const isSelected = item.id === activeItem?.id
          return (
            <button
              key={item.id}
              id={`${baseId}-tab-${item.id}`}
              role="tab"
              type="button"
              aria-selected={isSelected}
              aria-controls={`${baseId}-panel-${item.id}`}
              tabIndex={isSelected ? 0 : -1}
              onClick={() => onChange(item.id)}
              onKeyDown={(e) => handleKeyDown(e, idx)}
              className={`inline-flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-sm font-medium transition-colors ${
                isSelected
                  ? 'border-[var(--accent-primary)] text-[var(--text-primary)]'
                  : 'border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <span>{item.label}</span>
              {item.badge !== undefined ? (
                <span className="rounded-md bg-[var(--bg-elevated)] px-1.5 py-0.5 text-xs tabular-nums text-[var(--text-secondary)]">
                  {item.badge}
                </span>
              ) : null}
            </button>
          )
        })}
      </div>

      {activeItem ? (
        <div
          id={`${baseId}-panel-${activeItem.id}`}
          role="tabpanel"
          aria-labelledby={`${baseId}-tab-${activeItem.id}`}
        >
          {activeItem.content}
        </div>
      ) : null}
    </div>
  )
}
