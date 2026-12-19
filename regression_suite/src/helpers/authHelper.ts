import { APIRequestContext, expect } from '@playwright/test';

export interface AuthSession {
  accessToken: string;
  role: string;
  tenantId: string;
  email: string;
}

export class AuthHelper {
  constructor(private readonly request: APIRequestContext) {}

  async login(email: string, password: string, loginPath = '/api/v1/auth/login'): Promise<AuthSession> {
    const res = await this.request.post(loginPath, {
      data: { email, password },
    });
    expect(res.status(), `Login failed for ${email}`).toBe(200);
    const body = await res.json();
    expect(body.access_token).toBeTruthy();
    return {
      accessToken: body.access_token,
      role: body.role || 'user',
      tenantId: body.tenant_id || 'default',
      email: body.email || email,
    };
  }

  authHeaders(token: string, extra: Record<string, string> = {}): Record<string, string> {
    return {
      Authorization: `Bearer ${token}`,
      ...extra,
    };
  }
}
