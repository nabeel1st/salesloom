import React, { useState } from 'react';
import { FiMail, FiLock, FiUser, FiArrowRight, FiEye, FiEyeOff, FiCheck } from 'react-icons/fi';
import { BrandShieldMark } from '../../shared/assets/BrandIcons';
import { useAuth } from '../../context/AuthContext';

import { Button, IconButton, Input, Tabs } from '../../shared/ui/primitives';
import { Alert } from '../../shared/ui/feedback';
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
              Find, qualify and win the right tenders
            </h1>
            <p className="auth-hero-subtext">
              Find tenders that fit your company, check every requirement against what you can prove, and write the
              proposal, with a source behind every answer.
            </p>
          </div>

          <ul className="auth-hero-highlights">
            <li className="auth-highlight-item">
              <FiCheck size={14} className="auth-check-icon" aria-hidden="true" />
              <div>
                <div className="auth-highlight-title">Tender discovery</div>
                <div className="auth-highlight-desc">Procurement portals are swept and matched to your company profile</div>
              </div>
            </li>
            <li className="auth-highlight-item">
              <FiCheck size={14} className="auth-check-icon" aria-hidden="true" />
              <div>
                <div className="auth-highlight-title">Go / No-go qualification</div>
                <div className="auth-highlight-desc">Each requirement checked against company knowledge, with citations</div>
              </div>
            </li>
            <li className="auth-highlight-item">
              <FiCheck size={14} className="auth-check-icon" aria-hidden="true" />
              <div>
                <div className="auth-highlight-title">Proposals in Word</div>
                <div className="auth-highlight-desc">Technical and financial proposals, ready to review and submit</div>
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
                  ? 'Welcome back. Sign in with your work email.'
                  : 'Create your RFP Bid Studio account.'}
              </p>
            </div>

            <Tabs
              id="auth-mode"
              className="auth-tabs"
              label="Sign in or create an account"
              value={mode}
              onChange={(next) => {
                setMode(next);
                setErrorMessage(null);
              }}
              items={[
                { id: 'login', label: 'Sign In' },
                { id: 'signup', label: 'Create Account' },
              ]}
            />

            {errorMessage && (
              <Alert tone="danger" className="auth-error">{errorMessage}</Alert>
            )}

            <form onSubmit={handleSubmit} className="auth-main-form" noValidate
              role="tabpanel" id="auth-mode-panel" aria-labelledby={`auth-mode-tab-${mode}`}>
              {mode === 'signup' && (
                <div className="auth-field-group">
                  <label className="auth-label" htmlFor="fullName">Full name</label>
                  <Input
                    id="fullName"
                    type="text"
                    icon={<FiUser size={15} />}
                    placeholder="Alex Morgan"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    autoComplete="name"
                    required
                  />
                </div>
              )}

              <div className="auth-field-group">
                <label className="auth-label" htmlFor="emailAddress">Work email</label>
                <Input
                  id="emailAddress"
                  type="email"
                  icon={<FiMail size={15} />}
                  placeholder="name@company.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  autoComplete="email"
                  required
                />
              </div>

              <div className="auth-field-group">
                <div className="auth-label-row">
                  <label className="auth-label" htmlFor="userPassword">Password</label>
                  {mode === 'signup' && (
                    <span className="auth-forgot-hint">At least 6 characters</span>
                  )}
                </div>
                <div className="auth-input-wrapper">
                  <Input
                    id="userPassword"
                    type={showPassword ? 'text' : 'password'}
                    icon={<FiLock size={15} />}
                    className="auth-password-input"
                    placeholder="Enter password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                    required
                  />
                  <IconButton label={showPassword ? 'Hide password' : 'Show password'} icon={showPassword ? <FiEyeOff size={15} /> : <FiEye size={15} />} size="sm" className="auth-eye-btn" onClick={() => setShowPassword(!showPassword)} />
                </div>
              </div>

              <Button type="submit" variant="primary" size="lg" fullWidth loading={isSubmitting}
                iconEnd={isSubmitting ? undefined : <FiArrowRight size={15} />}>
                {mode === 'login' ? 'Sign In' : 'Create Account'}
              </Button>
            </form>

          </div>
        </div>
      </div>
    </div>
  );
}
export default AuthPage;
