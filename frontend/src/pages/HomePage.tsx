interface HomePageProps {
  onNavigate: (path: string) => void
}

export function HomePage({ onNavigate }: HomePageProps) {
  return (
    <section className="mx-auto max-w-2xl rounded-2xl border border-slate-800 bg-slate-900/80 p-8 shadow-xl">
      <p className="text-xs font-semibold uppercase tracking-widest text-sky-400">
        OPS-003 Request Management
      </p>
      <h1 className="mt-2 text-3xl font-bold tracking-tight text-white">
        OpsBridge AI
      </h1>
      <p className="mt-3 text-base text-slate-300">
        Human-in-the-Loop Operations Copilot
      </p>
      <p className="mt-4 text-sm leading-relaxed text-slate-400">
        Submit internal IT and operations requests, track lifecycle status, and
        manage request details with persistent PostgreSQL storage.
      </p>

      <div className="mt-6 flex flex-wrap gap-3">
        <button
          type="button"
          onClick={() => onNavigate('/requests')}
          className="rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400"
        >
          View Requests
        </button>
        <button
          type="button"
          onClick={() => onNavigate('/requests/new')}
          className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-sm font-semibold text-slate-100 transition hover:border-slate-600 hover:bg-slate-700"
        >
          Create Request
        </button>
      </div>
    </section>
  )
}
