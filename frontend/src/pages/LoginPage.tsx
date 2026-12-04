import { useState } from 'react'
import { ApiError } from '../api/client'
import { useAuth } from '../auth/AuthContext'

interface LoginPageProps {
  onOpenAcceptInvitation: () => void
  onOpenForgotPassword?: () => void
}

export function LoginPage({
  onOpenAcceptInvitation,
  onOpenForgotPassword,
}: LoginPageProps) {
  const { signIn, sessionNotice, clearSessionNotice } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault()
    clearSessionNotice()
    setErrorMessage(null)

    const trimmedEmail = email.trim()
    if (!trimmedEmail || !password) {
      setErrorMessage('Email and password are required.')
      return
    }

    setSubmitting(true)
    try {
      await signIn(trimmedEmail, password)
    } catch (error) {
      if (error instanceof ApiError && error.status === 429) {
        setErrorMessage(error.message)
      } else {
        setErrorMessage(
          error instanceof Error ? error.message : 'Invalid email or password.',
        )
      }
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-950 px-4 text-slate-100">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/90 p-8 shadow-2xl">
        <div className="flex items-center gap-2 text-lg font-semibold text-white">
          <span className="inline-block h-2.5 w-2.5 rounded-full bg-sky-400" />
          OpsBridge AI
        </div>
        <h1 className="mt-4 text-2xl font-bold tracking-tight text-white">
          Sign in to your workspace
        </h1>
        <p className="mt-1.5 text-sm text-slate-400">
          Human-in-the-loop IT &amp; operations platform with workspace isolation
          and verified RBAC.
        </p>

        {sessionNotice ? (
          <div
            role="status"
            className="mt-4 rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200"
          >
            {sessionNotice}
          </div>
        ) : null}

        {errorMessage ? (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-200"
          >
            {errorMessage}
          </div>
        ) : null}

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-6 space-y-4">
          <label className="block text-xs font-medium text-slate-300">
            <span>Work Email</span>
            <input
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              disabled={submitting}
              placeholder="operator@company.com"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
            />
          </label>

          <label className="block text-xs font-medium text-slate-300">
            <span>Password</span>
            <input
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              disabled={submitting}
              placeholder="Enter password"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
            />
          </label>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? 'Signing in...' : 'Sign In'}
          </button>
        </form>

        <div className="mt-6 flex flex-col gap-2 border-t border-slate-800 pt-4 text-center">
          {onOpenForgotPassword ? (
            <button
              type="button"
              onClick={onOpenForgotPassword}
              className="text-xs font-medium text-slate-300 hover:text-white"
            >
              Forgot your password?
            </button>
          ) : null}
          <button
            type="button"
            onClick={onOpenAcceptInvitation}
            className="text-xs font-medium text-sky-400 hover:text-sky-300"
          >
            Have a workspace invitation token? Accept invitation
          </button>
        </div>
      </div>
    </div>
  )
}
