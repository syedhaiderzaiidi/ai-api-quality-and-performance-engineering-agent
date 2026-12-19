import { test, expect } from '@playwright/test';
import { ApiClient } from '../../src/clients/apiClient';
import { AuthHelper } from '../../src/helpers/authHelper';

/**
 * Generated Zero-AI Playwright API Regression Workflows
 * Source Run: run_1c00e49d64
 * Environment Variables:
 *   API_BASE_URL (default configured in playwright.config.ts)
 *   API_DISPATCHER_EMAIL / API_DISPATCHER_PASSWORD
 *   API_CUSTOMER_EMAIL / API_CUSTOMER_PASSWORD
 */

const OPERATOR_EMAIL = process.env.API_OPERATOR_EMAIL || 'operator@example.test';
const OPERATOR_PASS = process.env.API_OPERATOR_PASSWORD || 'change-me';
const CUSTOMER_EMAIL = process.env.API_CUSTOMER_EMAIL || 'customer@example.test';
const CUSTOMER_PASS = process.env.API_CUSTOMER_PASSWORD || 'change-me';

test.describe('Verified API Lifecycle & Security Workflows', () => {
  test('Health endpoint reports operational status within latency budget', async ({ request }) => {
    const client = new ApiClient(request);
    const t0 = Date.now();
    const res = await client.call('GET', '/health');
    const elapsedMs = Date.now() - t0;

    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.status).toBe('ok');
    expect(elapsedMs).toBeLessThan(500);
  });

  test('Unauthenticated access to protected resource is denied (OWASP API2)', async ({ request }) => {
    const client = new ApiClient(request);
    const res = await client.call('GET', '/api/v1/shipments');
    expect([401, 403]).toContain(res.status());
  });

  test('Authenticated CRUD workflow: create, retrieve, update, and clean up shipment', async ({ request }) => {
    const auth = new AuthHelper(request);
    const session = await auth.login(OPERATOR_EMAIL, OPERATOR_PASS);
    const client = new ApiClient(request).withToken(session.accessToken);

    // Precondition & Create
    const createRes = await client.call('POST', '/api/v1/shipments', {
      data: {
        sender_name: 'Regression Sender',
        recipient_name: 'Regression Recipient',
        origin_city: 'Newark',
        destination_city: 'Boston',
        destination_country: 'US',
        destination_postal_code: '02110',
        weight_kg: 3.5,
        service_level: 'EXPRESS',
      },
    });
    expect(createRes.status()).toBe(201);
    const created = await createRes.json();
    expect(created.shipment_id).toBeTruthy();

    try {
      // Retrieve & Verify Persistence
      const getRes = await client.call('GET', `/api/v1/shipments/${created.shipment_id}`);
      expect(getRes.status()).toBe(200);
      const fetched = await getRes.json();
      expect(fetched.recipient_name).toBe('Regression Recipient');

      // Update
      const patchRes = await client.call('PATCH', `/api/v1/shipments/${created.shipment_id}`, {
        data: { recipient_name: 'Updated Recipient' },
      });
      expect(patchRes.status()).toBe(200);
      expect((await patchRes.json()).recipient_name).toBe('Updated Recipient');
    } finally {
      // Cleanup
      const delRes = await client.call('DELETE', `/api/v1/shipments/${created.shipment_id}`);
      expect([204, 404]).toContain(delRes.status());
    }
  });

  test('Address validation accepts valid US address and rejects invalid postal code', async ({ request }) => {
    const client = new ApiClient(request);
    const validRes = await client.call('POST', '/api/v1/addresses/validate', {
      data: { street: '120 Commerce Way', city: 'Newark', postal_code: '07102', country: 'US' },
    });
    expect(validRes.status()).toBe(200);
    expect((await validRes.json()).valid).toBe(true);

    const invalidRes = await client.call('POST', '/api/v1/addresses/validate', {
      data: { street: '120 Commerce Way', city: 'Newark', postal_code: 'ABC', country: 'US' },
    });
    expect(invalidRes.status()).toBe(200);
    expect((await invalidRes.json()).valid).toBe(false);
  });

  test('Invalid shipment identifier returns 404 Not Found', async ({ request }) => {
    const auth = new AuthHelper(request);
    const session = await auth.login(OPERATOR_EMAIL, OPERATOR_PASS);
    const client = new ApiClient(request).withToken(session.accessToken);
    const res = await client.call('GET', '/api/v1/shipments/SHP-NONEXISTENT-999');
    expect(res.status()).toBe(404);
  });

  test('Customer profile endpoint returns authenticated tenant identity', async ({ request }) => {
    const auth = new AuthHelper(request);
    const session = await auth.login(CUSTOMER_EMAIL, CUSTOMER_PASS);
    const client = new ApiClient(request).withToken(session.accessToken);
    const res = await client.call('GET', '/api/v1/auth/me');
    expect(res.status()).toBe(200);
    const profile = await res.json();
    expect(profile.email).toBe(CUSTOMER_EMAIL);
    expect(profile.role).toBe('customer');
  });
});
