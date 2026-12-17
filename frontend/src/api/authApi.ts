import config from '../shared/config/config';
import type { AuthResponse, AuthUser } from '../features/auth/auth.types';

const BASE_URL = config.apiBaseUrl;

async function readJsonSafe(res: Response): Promise<Record<string, any>> {
  const text = await res.text().catch(() => '');
  if (!text) return {};
  try {
    return JSON.parse(text) as Record<string, any>;
  } catch {
    return {};
  }
}

export async function loginUser(email: string, password: string): Promise<AuthResponse> {
  let res: Response;
  try {
    res = await fetch(`${BASE_URL}/auth/login`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'ngrok-skip-browser-warning': 'true',
      },
      body: JSON.stringify({ email, password }),
    });
  } catch {
    throw new Error('Unable to connect right now. Please try again in a moment.');
  }

  const data = await readJsonSafe(res);
  if (!res.ok) {
    if (res.status >= 500 && !data.error && !data.detail) {
      throw new Error('Sign-in service is temporarily unavailable. Please try again shortly.');
    }
    throw new Error(data.error || data.detail || 'Invalid email or password.');
  }

  return data as AuthResponse;
}

export async function signupUser(name: string, email: string, password: string): Promise<AuthResponse> {
  let res: Response;
  try {
    res = await fetch(`${BASE_URL}/auth/signup`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'ngrok-skip-browser-warning': 'true',
      },
      body: JSON.stringify({ name, email, password }),
    });
  } catch {
    throw new Error('Unable to connect right now. Please try again in a moment.');
  }

  const data = await readJsonSafe(res);
  if (!res.ok) {
    if (res.status >= 500 && !data.error && !data.detail) {
      throw new Error('Account service is temporarily unavailable. Please try again shortly.');
    }
    throw new Error(data.error || data.detail || 'Failed to create account. Please try again.');
  }

  return data as AuthResponse;
}

export async function getCurrentUser(token: string): Promise<AuthUser> {
  const res = await fetch(`${BASE_URL}/auth/me`, {
    method: 'GET',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
      'ngrok-skip-browser-warning': 'true',
    },
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok || !data.user) {
    throw new Error(data.error || 'Session expired.');
  }

  return data.user as AuthUser;
}

export async function logoutUser(token: string): Promise<void> {
  try {
    await fetch(`${BASE_URL}/auth/logout`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
        'ngrok-skip-browser-warning': 'true',
      },
    });
  } catch {
    // Graceful silent fail on network error
  }
}
