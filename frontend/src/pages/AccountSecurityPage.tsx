import { useState } from 'react'
import { changePassword } from '../api/auth'
import { useAuth } from '../auth/AuthContext'
import { ROLE_LABELS } from '../types/auth'

export function AccountSecurityPage() {
  const { user, activeWorkspace, refreshSession } = useAuth()
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault()
    setErrorMessage(null)
    setSuccessMessage(null)

    if (!currentPassword || !newPassword) {
      setErrorMessage('Current password and new password are required.')
      return
    }
    if (newPassword !== confirmPassword) {
      setErrorMessage('New password and confirmation do not match.')
      return
    }

    setSubmitting(true)
    try {
      await changePassword(currentPassword, newPassword)
      setCurrentPassword('')
      setNewPassword('')
      setConfirmPassword('')
      await refreshSession()
      setSuccessMessage(
        'Password updated. All prior active sessions have been revoked and your current session was rotated.',
      )
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : 'Unable to change password.',
      )
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-6">
        <h1 className="text-xl font-bold text-white">Account &amp; Security</h1>
        <p className="mt-1 text-sm text-slate-400">
          Verified server-side identity and workspace RBAC context.
        </p>

        <dl className="mt-5 grid gap-4 text-sm sm:grid-cols-2">
          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3.5">
            <dt className="text-xs uppercase tracking-wide text-slate-400">
              Display Name
            </dt>
            <dd className="mt-1 font-medium text-white">
              {user?.display_name ?? '—'}
            </dd>
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3.5">
            <dt className="text-xs uppercase tracking-wide text-slate-400">
              Verified Email
            </dt>
            <dd className="mt-1 font-medium text-white">{user?.email ?? '—'}</dd>
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3.5">
            <dt className="text-xs uppercase tracking-wide text-slate-400">
              Active Workspace
            </dt>
            <dd className="mt-1 font-medium text-white">
              {activeWorkspace?.workspace_name ?? 'None selected'}
            </dd>
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3.5">
            <dt className="text-xs uppercase tracking-wide text-slate-400">
              Active Workspace Role
            </dt>
            <dd className="mt-1 font-medium text-sky-300">
              {activeWorkspace ? ROLE_LABELS[activeWorkspace.role] : '—'}
            </dd>
          </div>
        </dl>
      </section>

      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-6">
        <h2 className="text-lg font-semibold text-white">Change Password</h2>
        <p className="mt-1 text-xs text-slate-400">
          Updating your password rehashes credentials with Argon2id and
          immediately revokes all other active sessions.
        </p>

        {errorMessage ? (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-200"
          >
            {errorMessage}
          </div>
        ) : null}

        {successMessage ? (
          <div
            role="status"
            className="mt-4 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-200"
          >
            {successMessage}
          </div>
        ) : null}

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-4">
          <label className="block text-xs font-medium text-slate-300">
            <span>Current Password</span>
            <input
              type="password"
              autoComplete="current-password"
              required
              value={currentPassword}
              onChange={(event) => setCurrentPassword(event.target.value)}
              disabled={submitting}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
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
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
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
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </label>

          <button
            type="submit"
            disabled={submitting}
            className="rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 disabled:opacity-60"
          >
            {submitting ? 'Updating Password...' : 'Update Password'}
          </button>
        </form>
      </section>
    </div>
  )
}
