interface NotFoundPageProps {
  path: string
  onNavigate: (path: string) => void
}

export function NotFoundPage({ path, onNavigate }: NotFoundPageProps) {
  return (
    <section className="mx-auto max-w-xl rounded-2xl border border-slate-800 bg-slate-900/80 p-8 text-center">
      <p className="text-xs font-semibold uppercase tracking-widest text-amber-400">
        404 — Page Not Found
      </p>
      <h1 className="mt-2 text-2xl font-bold text-white">Route not found</h1>
      <p className="mt-2 text-sm text-slate-400">
        No view exists for <code className="text-slate-200">{path}</code>.
      </p>
      <div className="mt-6 flex justify-center gap-3">
        <button
          type="button"
          onClick={() => onNavigate('/')}
          className="rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-sky-400"
        >
          Go Home
        </button>
        <button
          type="button"
          onClick={() => onNavigate('/requests')}
          className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-sm font-semibold text-slate-100 hover:bg-slate-700"
        >
          View Requests
        </button>
      </div>
    </section>
  )
}
