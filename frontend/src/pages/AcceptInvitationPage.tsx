import { useState } from 'react'
import { acceptInvitation } from '../api/auth'
import { useAuth } from '../auth/AuthContext'

interface AcceptInvitationPageProps {
  initialToken?: string
  onDone: () => void
  onBackToLogin?: () => void
}

export function AcceptInvitationPage({
  initialToken = '',
  onDone,
  onBackToLogin,
}: AcceptInvitationPageProps) {
  const { user, applySessionResponse } = useAuth()
  const [token, setToken] = useState(initialToken)
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const isSignedInExistingUser = Boolean(user)

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault()
    setErrorMessage(null)

    const trimmedToken = token.trim()
    if (!trimmedToken) {
      setErrorMessage('Invitation token is required.')
      return
    }

    if (!isSignedInExistingUser) {
      if (password && password !== confirmPassword) {
        setErrorMessage('Password confirmation does not match.')
        return
      }
    }

    setSubmitting(true)
    try {
      const nextSession = await acceptInvitation({
        token: trimmedToken,
        ...(displayName.trim() ? { display_name: displayName.trim() } : {}),
        ...(password ? { password } : {}),
      })
      await applySessionResponse(nextSession)
      onDone()
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'Unable to redeem workspace invitation.',
      )
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-950 px-4 py-10 text-slate-100">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/90 p-8 shadow-2xl">
        <div className="flex items-center gap-2 text-lg font-semibold text-white">
          <span className="inline-block h-2.5 w-2.5 rounded-full bg-sky-400" />
          OpsBridge AI
        </div>
        <h1 className="mt-4 text-2xl font-bold tracking-tight text-white">
          Accept Workspace Invitation
        </h1>
        <p className="mt-1.5 text-sm text-slate-400">
          {isSignedInExistingUser
            ? `Signed in as ${user?.email}. Paste your invitation token to join the workspace.`
            : 'Paste the single-use invitation token provided by your workspace administrator. New users set display name and password below.'}
        </p>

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
            <span>Invitation Token</span>
            <input
              type="text"
              required
              value={token}
              onChange={(event) => setToken(event.target.value)}
              disabled={submitting}
              placeholder="Paste single-use token..."
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
            />
          </label>

          {!isSignedInExistingUser ? (
            <>
              <label className="block text-xs font-medium text-slate-300">
                <span>Full Display Name (new users)</span>
                <input
                  type="text"
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  disabled={submitting}
                  placeholder="Alex Rivera"
                  className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
                />
              </label>

              <label className="block text-xs font-medium text-slate-300">
                <span>Password (minimum 12 characters for new users)</span>
                <input
                  type="password"
                  autoComplete="new-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  disabled={submitting}
                  placeholder="Choose a strong password"
                  className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
                />
              </label>

              <label className="block text-xs font-medium text-slate-300">
                <span>Confirm Password</span>
                <input
                  type="password"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                  disabled={submitting}
                  placeholder="Repeat password"
                  className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
                />
              </label>
            </>
          ) : null}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-60"
          >
            {submitting ? 'Accepting...' : 'Accept Invitation'}
          </button>
        </form>

        {onBackToLogin ? (
          <div className="mt-6 border-t border-slate-800 pt-4 text-center">
            <button
              type="button"
              onClick={onBackToLogin}
              className="text-xs font-medium text-sky-400 hover:text-sky-300"
            >
              Back to Sign In
            </button>
          </div>
        ) : null}
      </div>
    </div>
  )
}
