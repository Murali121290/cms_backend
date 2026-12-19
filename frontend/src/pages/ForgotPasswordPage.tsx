import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft, GitBranch, Loader2, Mail, Lock, CheckCircle2, Eye, EyeOff } from 'lucide-react'
import api from '@/api/client'

export function ForgotPasswordPage() {
  const [email,     setEmail]     = useState('')
  const [step,      setStep]      = useState<'email' | 'reset' | 'done'>('email')
  const [otp,       setOtp]       = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showNewPassword, setShowNewPassword] = useState(false)
  const [showConfirmPassword, setShowConfirmPassword] = useState(false)
  const [loading,   setLoading]   = useState(false)
  const [error,     setError]     = useState('')

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!email.trim()) { setError('Email is required.'); return }
    setError('')
    setLoading(true)
    try {
      await api.post('/auth/forgot-password', { email: email.trim() })
      setStep('reset')
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Something went wrong. Please try again.')
    } finally {
      setLoading(false)
    }
  }

  async function handleReset(e: React.FormEvent) {
    e.preventDefault()
    if (!otp.trim()) { setError('OTP is required.'); return }
    if (newPassword.length < 8) { setError('Password must be at least 8 characters.'); return }
    if (newPassword !== confirmPassword) { setError('Passwords do not match.'); return }
    setError('')
    setLoading(true)
    try {
      await api.post('/auth/reset-password', { email: email.trim(), otp: otp.trim(), new_password: newPassword })
      setStep('done')
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to reset password.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-background flex items-center justify-center p-4">
      <div className="w-full max-w-sm">

        {/* Logo */}
        <div className="flex flex-col items-center mb-8 gap-3">
          <div className="w-12 h-12 rounded-2xl bg-primary flex items-center justify-center shadow-lg">
            <GitBranch size={22} className="text-white"/>
          </div>
          <div className="text-center">
            <h1 className="text-xl font-bold text-text">Reset Password</h1>
            <p className="text-sm text-muted mt-0.5">Enter your email to receive a reset link</p>
          </div>
        </div>

        <div className="bg-card border border-border rounded-2xl shadow-lg p-6">

          {step === 'done' ? (
            <div className="text-center space-y-4">
              <div className="w-12 h-12 rounded-full bg-emerald-100 flex items-center justify-center mx-auto">
                <CheckCircle2 size={20} className="text-emerald-600"/>
              </div>
              <div>
                <p className="text-sm font-semibold text-text">Password Reset Successful</p>
                <p className="text-xs text-muted mt-1">
                  Your password for <span className="font-medium text-text">{email}</span> has been updated.
                </p>
              </div>
              <Link
                to="/login"
                className="block w-full text-center py-2.5 text-sm font-semibold text-white bg-primary rounded-xl hover:bg-primary/90 transition-colors"
              >
                Back to Sign In
              </Link>
            </div>
          ) : step === 'reset' ? (
            <>
              {error && (
                <div className="mb-4 px-3 py-2.5 bg-red-50 border border-red-200 rounded-xl text-xs text-red-700 font-medium">
                  {error.includes('https://peoplehub.s4carlisle.com/login') ? (
                    <>
                      Please change your password through PeopleHub:{' '}
                      <a
                        href="https://peoplehub.s4carlisle.com/login"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="underline font-semibold text-red-800 hover:text-red-900"
                      >
                        https://peoplehub.s4carlisle.com/login
                      </a>
                    </>
                  ) : error}
                </div>
              )}
              <form onSubmit={handleReset} className="space-y-4" noValidate>
                <p className="text-xs text-muted m-0">
                  A 6-digit OTP has been sent to <strong className="text-text">{email}</strong>.
                </p>
                <div>
                  <label className="block text-xs font-semibold text-text mb-1.5">6-Digit OTP</label>
                  <input
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    value={otp}
                    onChange={e => { setOtp(e.target.value); setError('') }}
                    placeholder="Enter 6-digit OTP"
                    disabled={loading}
                    className="w-full px-3 py-2.5 text-sm bg-surface border border-border rounded-xl text-text placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary transition-all disabled:opacity-50 tracking-widest"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-text mb-1.5">New Password</label>
                  <div className="relative">
                    <Lock size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none"/>
                    <input
                      type={showNewPassword ? 'text' : 'password'}
                      value={newPassword}
                      onChange={e => { setNewPassword(e.target.value); setError('') }}
                      placeholder="Min 8 characters"
                      disabled={loading}
                      className="w-full pl-9 pr-9 py-2.5 text-sm bg-surface border border-border rounded-xl text-text placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary transition-all disabled:opacity-50"
                    />
                    <button
                      type="button"
                      onClick={() => setShowNewPassword(p => !p)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-muted hover:text-text cursor-pointer"
                      title={showNewPassword ? 'Hide password' : 'Show password'}
                    >
                      {showNewPassword ? <EyeOff size={15} /> : <Eye size={15} />}
                    </button>
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-text mb-1.5">Confirm Password</label>
                  <div className="relative">
                    <Lock size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none"/>
                    <input
                      type={showConfirmPassword ? 'text' : 'password'}
                      value={confirmPassword}
                      onChange={e => { setConfirmPassword(e.target.value); setError('') }}
                      placeholder="Re-enter password"
                      disabled={loading}
                      className="w-full pl-9 pr-9 py-2.5 text-sm bg-surface border border-border rounded-xl text-text placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary transition-all disabled:opacity-50"
                    />
                    <button
                      type="button"
                      onClick={() => setShowConfirmPassword(p => !p)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-muted hover:text-text cursor-pointer"
                      title={showConfirmPassword ? 'Hide password' : 'Show password'}
                    >
                      {showConfirmPassword ? <EyeOff size={15} /> : <Eye size={15} />}
                    </button>
                  </div>
                </div>
                <button
                  type="submit"
                  disabled={loading}
                  className="w-full py-2.5 text-sm font-semibold text-white bg-primary rounded-xl hover:bg-primary/90 transition-colors disabled:opacity-50 flex items-center justify-center gap-2"
                >
                  {loading && <Loader2 size={14} className="animate-spin" />}
                  Reset Password
                </button>
              </form>
            </>
          ) : (
            <>
              {error && (
                <div className="mb-4 px-3 py-2.5 bg-red-50 border border-red-200 rounded-xl text-xs text-red-700 font-medium">
                  {error.includes('https://peoplehub.s4carlisle.com/login') ? (
                    <>
                      Please change your password through PeopleHub:{' '}
                      <a
                        href="https://peoplehub.s4carlisle.com/login"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="underline font-semibold text-red-800 hover:text-red-900"
                      >
                        https://peoplehub.s4carlisle.com/login
                      </a>
                    </>
                  ) : error}
                </div>
              )}

              <form onSubmit={handleSubmit} className="space-y-4" noValidate>
                <div>
                  <label className="block text-xs font-semibold text-text mb-1.5">
                    Email Address
                  </label>
                  <div className="relative">
                    <Mail size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none"/>
                    <input
                      type="email"
                      autoComplete="email"
                      value={email}
                      onChange={e => { setEmail(e.target.value); setError('') }}
                      placeholder="you@example.com"
                      disabled={loading}
                      className="w-full pl-9 pr-3 py-2.5 text-sm bg-surface border border-border rounded-xl text-text placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary transition-all disabled:opacity-50"
                    />
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={loading}
                  className="w-full flex items-center justify-center gap-2 py-2.5 text-sm font-semibold text-white bg-primary rounded-xl hover:bg-primary/90 transition-colors shadow-sm disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {loading
                    ? <><Loader2 size={15} className="animate-spin"/> Sending…</>
                    : 'Send Reset Link'
                  }
                </button>
              </form>
            </>
          )}

        </div>

        {step !== 'done' && (
          <div className="text-center mt-5">
            <Link to="/login" className="inline-flex items-center gap-1.5 text-xs text-muted hover:text-text transition-colors">
              <ArrowLeft size={12}/> Back to Sign In
            </Link>
          </div>
        )}

      </div>
    </div>
  )
}
