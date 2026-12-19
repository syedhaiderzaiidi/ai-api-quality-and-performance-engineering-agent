import { APIRequestContext, APIResponse } from '@playwright/test';

export class ApiClient {
  constructor(
    private readonly request: APIRequestContext,
    private readonly defaultHeaders: Record<string, string> = {}
  ) {}

  withToken(token: string): ApiClient {
    return new ApiClient(this.request, {
      ...this.defaultHeaders,
      Authorization: `Bearer ${token}`,
    });
  }

  async call(
    method: string,
    path: string,
    options: {
      headers?: Record<string, string>;
      params?: Record<string, string | number | boolean>;
      data?: unknown;
    } = {}
  ): Promise<APIResponse> {
    const headers = { ...this.defaultHeaders, ...(options.headers || {}) };
    return this.request.fetch(path, {
      method: method.toUpperCase(),
      headers,
      params: options.params,
      data: options.data,
    });
  }
}
