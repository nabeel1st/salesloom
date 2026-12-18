export interface AuthUser {
  id: string;
  name: string;
  email: string;
  role: string; // job title
  systemRole?: string | null; // access rights (server/core/permissions.yaml), e.g. "admin"
  createdAt: string;
}

export interface AuthResponse {
  message?: string;
  token?: string;
  user?: AuthUser;
  error?: string;
}

export interface AuthContextType {
  user: AuthUser | null;
  token: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  login: (email: string, password: string) => Promise<{ success: boolean; error?: string }>;
  signup: (name: string, email: string, password: string) => Promise<{ success: boolean; error?: string }>;
  logout: () => Promise<void>;
}
