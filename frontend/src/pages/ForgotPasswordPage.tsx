import { useState } from 'react'
import { forgotPassword } from '../api/auth'

interface ForgotPasswordPageProps {
  onBackToLogin: () => void
  onOpenResetPassword: () => void
}

export function ForgotPasswordPage({
  onBackToLogin,
  onOpenResetPassword,
}: ForgotPasswordPageProps) {
  const [email, setEmail] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [confirmationMessage, setConfirmationMessage] = useState<string | null>(
    null,
  )
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault()
    setErrorMessage(null)
    setConfirmationMessage(null)
    const cleanEmail = email.trim()
    if (!cleanEmail) {
      setErrorMessage('Work email is required.')
      return
    }

    setSubmitting(true)
    try {
      const res = await forgotPassword(cleanEmail)
      setConfirmationMessage(res.message)
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Unable to submit password recovery request.',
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
          Recover Your Password
        </h1>
        <p className="mt-1.5 text-sm text-slate-400">
          Enter your work email address. If an active account matches, a
          single-use recovery link will be processed.
        </p>

        {errorMessage ? (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-200"
          >
            {errorMessage}
          </div>
        ) : null}

        {confirmationMessage ? (
          <div
            role="status"
            className="mt-4 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200"
          >
            {confirmationMessage}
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

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? 'Submitting...' : 'Request Password Recovery'}
          </button>
        </form>

        <div className="mt-6 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-4 text-xs">
          <button
            type="button"
            onClick={onBackToLogin}
            className="font-medium text-sky-400 hover:text-sky-300"
          >
            Back to Sign In
          </button>
          <button
            type="button"
            onClick={onOpenResetPassword}
            className="font-medium text-slate-400 hover:text-slate-200"
          >
            Have a recovery token?
          </button>
        </div>
      </div>
    </div>
  )
}
