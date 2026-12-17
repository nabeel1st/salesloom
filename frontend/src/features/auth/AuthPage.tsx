import React, { useState } from 'react';
import {
  FiMail,
  FiLock,
  FiUser,
  FiArrowRight,
  FiAlertCircle,
  FiEye,
  FiEyeOff,
  FiCheck,
} from 'react-icons/fi';
import { BrandShieldMark } from '../../shared/assets/BrandIcons';
import { useAuth } from '../../context/AuthContext';

export function AuthPage() {
  const { login, signup } = useAuth();

  const [mode, setMode] = useState<'login' | 'signup'>('login');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);

    if (mode === 'signup' && (!name || name.trim().length < 2)) {
      setErrorMessage('Please enter your full name (at least 2 characters).');
      return;
    }

    if (!email || !email.includes('@')) {
      setErrorMessage('Please provide a valid work email address.');
      return;
    }

    if (!password || password.length < 6) {
      setErrorMessage('Password must be at least 6 characters.');
      return;
    }

    setIsSubmitting(true);

    try {
      if (mode === 'login') {
        const result = await login(email, password);
        if (!result.success) {
          setErrorMessage(result.error || 'Invalid email or password.');
        }
      } else {
        const result = await signup(name, email, password);
        if (!result.success) {
          setErrorMessage(result.error || 'Failed to create account. Please try again.');
        }
      }
    } catch {
      setErrorMessage('Unable to connect right now. Please try again in a moment.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="auth-page-container">
      <div className="auth-card-wrapper">
        {/* Left Context Column */}
        <div className="auth-hero-column">
          <div className="auth-brand-header">
            <BrandShieldMark size={32} />
            <span className="auth-brand-wordmark">RFP Bid Studio</span>
          </div>

          <div className="auth-hero-content">
            <h1 className="auth-hero-heading">
              Citation-grounded qualification and proposal delivery
            </h1>
            <p className="auth-hero-subtext">
              Screen live procurement notices against your local company knowledge base, run Gate 1 audits, and export
              client-ready Business and Technical proposals.
            </p>
          </div>

          <ul className="auth-hero-highlights">
            <li className="auth-highlight-item">
              <FiCheck size={14} className="auth-check-icon" aria-hidden="true" />
              <div>
                <div className="auth-highlight-title">Live portal discovery &amp; triage</div>
                <div className="auth-highlight-desc">Automated in-domain filtering and company capability fit</div>
              </div>
            </li>
            <li className="auth-highlight-item">
              <FiCheck size={14} className="auth-check-icon" aria-hidden="true" />
              <div>
                <div className="auth-highlight-title">Gate 1 Go / No-Go verification</div>
                <div className="auth-highlight-desc">Mandatory vs. desirable compliance grounded in local citations</div>
              </div>
            </li>
            <li className="auth-highlight-item">
              <FiCheck size={14} className="auth-check-icon" aria-hidden="true" />
              <div>
                <div className="auth-highlight-title">Sanitized Business &amp; Technical exports</div>
                <div className="auth-highlight-desc">Branded Word deliverables generated per opportunity</div>
              </div>
            </li>
          </ul>
        </div>

        {/* Right Form Column */}
        <div className="auth-form-column">
          <div className="auth-form-inner">
            <div className="auth-form-header">
              <h2 className="auth-form-title">
                {mode === 'login' ? 'Sign in' : 'Create account'}
              </h2>
              <p className="auth-form-subtitle">
                {mode === 'login'
                  ? 'Access your discovery queues, bid workspaces, and qualification gates.'
                  : 'Set up your local Bid Studio profile.'}
              </p>
            </div>

            <div className="auth-tabs-nav" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'login'}
                className={`auth-tab-btn ${mode === 'login' ? 'active' : ''}`}
                onClick={() => {
                  setMode('login');
                  setErrorMessage(null);
                }}
              >
                Sign In
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'signup'}
                className={`auth-tab-btn ${mode === 'signup' ? 'active' : ''}`}
                onClick={() => {
                  setMode('signup');
                  setErrorMessage(null);
                }}
              >
                Create Account
              </button>
            </div>

            {errorMessage && (
              <div className="auth-error-banner" role="alert">
                <FiAlertCircle size={15} className="auth-error-icon" />
                <span>{errorMessage}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} className="auth-main-form" noValidate>
              {mode === 'signup' && (
                <div className="auth-field-group">
                  <label className="auth-label" htmlFor="fullName">Full name</label>
                  <div className="auth-input-wrapper">
                    <FiUser className="auth-input-icon" size={15} />
                    <input
                      id="fullName"
                      type="text"
                      className="auth-input"
                      placeholder="Alex Morgan"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      autoComplete="name"
                      required
                    />
                  </div>
                </div>
              )}

              <div className="auth-field-group">
                <label className="auth-label" htmlFor="emailAddress">Work email</label>
                <div className="auth-input-wrapper">
                  <FiMail className="auth-input-icon" size={15} />
                  <input
                    id="emailAddress"
                    type="email"
                    className="auth-input"
                    placeholder="name@company.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    autoComplete="email"
                    required
                  />
                </div>
              </div>

              <div className="auth-field-group">
                <div className="auth-label-row">
                  <label className="auth-label" htmlFor="userPassword">Password</label>
                  {mode === 'login' && (
                    <span className="auth-forgot-hint">Min. 6 characters</span>
                  )}
                </div>
                <div className="auth-input-wrapper">
                  <FiLock className="auth-input-icon" size={15} />
                  <input
                    id="userPassword"
                    type={showPassword ? 'text' : 'password'}
                    className="auth-input"
                    placeholder="Enter password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                    required
                  />
                  <button
                    type="button"
                    className="auth-eye-btn"
                    onClick={() => setShowPassword(!showPassword)}
                    tabIndex={-1}
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                  >
                    {showPassword ? <FiEyeOff size={15} /> : <FiEye size={15} />}
                  </button>
                </div>
              </div>

              <button
                type="submit"
                className="auth-submit-btn"
                disabled={isSubmitting}
              >
                {isSubmitting ? (
                  <span className="auth-btn-spinner" />
                ) : (
                  <>
                    <span>{mode === 'login' ? 'Sign In' : 'Create Account'}</span>
                    <FiArrowRight size={15} className="auth-submit-arrow" />
                  </>
                )}
              </button>
            </form>

            <div className="auth-form-footer">
              <p>Connected to local Bid Studio workspace runtime</p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
export default AuthPage;
