import { useEffect, useState } from 'react'
import { resetPassword } from '../api/auth'

interface ResetPasswordPageProps {
  initialToken?: string
  onBackToLogin: () => void
}

export function ResetPasswordPage({
  initialToken = '',
  onBackToLogin,
}: ResetPasswordPageProps) {
  const [token, setToken] = useState(initialToken)
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [completed, setCompleted] = useState(false)

  useEffect(() => {
    // Scrub ?token=... from address bar cleanly so it never lingers in URL/Referrer headers.
    if (
      typeof window !== 'undefined' &&
      window.location.search.includes('token=')
    ) {
      window.history.replaceState({}, '', '/reset-password')
    }
  }, [])

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault()
    setErrorMessage(null)

    const cleanToken = token.trim()
    if (!cleanToken) {
      setErrorMessage('Recovery token is required.')
      return
    }
    if (newPassword.length < 12) {
      setErrorMessage('New password must be at least 12 characters.')
      return
    }
    if (newPassword !== confirmPassword) {
      setErrorMessage('Password confirmation does not match.')
      return
    }

    setSubmitting(true)
    try {
      await resetPassword(cleanToken, newPassword)
      setCompleted(true)
      setToken('')
      setNewPassword('')
      setConfirmPassword('')
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Password recovery link is invalid or has expired.',
      )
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
          Reset Password
        </h1>
        <p className="mt-1.5 text-sm text-slate-400">
          Set a new password (minimum 12 characters). All existing sessions will
          be revoked automatically.
        </p>

        {errorMessage ? (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-200"
          >
            {errorMessage}
          </div>
        ) : null}

        {completed ? (
          <div className="mt-6 space-y-4">
            <div
              role="status"
              className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200"
            >
              Your password has been reset and all prior sessions were revoked.
              Sign in with your new password.
            </div>
            <button
              type="button"
              onClick={onBackToLogin}
              className="w-full rounded-lg bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 hover:bg-sky-400"
            >
              Return to Sign In
            </button>
          </div>
        ) : (
          <form onSubmit={(e) => void handleSubmit(e)} className="mt-6 space-y-4">
            <label className="block text-xs font-medium text-slate-300">
              <span>Recovery Token</span>
              <input
                type="password"
                autoComplete="off"
                required
                value={token}
                onChange={(event) => setToken(event.target.value)}
                disabled={submitting}
                placeholder="Paste single-use recovery token..."
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
              />
            </label>

            <label className="block text-xs font-medium text-slate-300">
              <span>New Password</span>
              <input
                type="password"
                autoComplete="new-password"
                required
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                disabled={submitting}
                placeholder="Minimum 12 characters"
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
              />
            </label>

            <label className="block text-xs font-medium text-slate-300">
              <span>Confirm New Password</span>
              <input
                type="password"
                autoComplete="new-password"
                required
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                disabled={submitting}
                placeholder="Repeat new password"
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
              />
            </label>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-60"
            >
              {submitting ? 'Resetting...' : 'Reset Password'}
            </button>
          </form>
        )}

        <div className="mt-6 border-t border-slate-800 pt-4 text-center">
          <button
            type="button"
            onClick={onBackToLogin}
            className="text-xs font-medium text-sky-400 hover:text-sky-300"
          >
            Back to Sign In
          </button>
        </div>
      </div>
    </div>
  )
}
