/** Verifies response validation, environment isolation, and exact Iceberg integer digits. */
import { describe, expect, it } from 'vitest'
import { z } from 'zod'
import {
  PhloApiError,
  environmentServices,
  optionalRead,
  parseApiResponse,
  serviceHealthLabel,
  servicesSchema,
} from './client'

describe('Phlo API response boundary', () => {
  it('retains only explicit pre-write rejection evidence, not a retry guess from HTTP status', async () => {
    for (const rejected of [true, false]) {
      await expect(
        parseApiResponse({
          response: new Response('private compiler details', {
            status: 503,
            headers: rejected
              ? { 'X-Phlo-Mutation-Outcome': 'rejected-before-write' }
              : {},
          }),
          schema: z.object({}),
        }),
      ).rejects.toMatchObject({
        reasonCode: rejected ? 'rejected_before_write' : undefined,
      })
    }
  })
  it('isolates optional dependency failures but never identity or permission failures', async () => {
    expect(await optionalRead(Promise.resolve({ count: 3 }))).toEqual({
      state: 'available',
      data: { count: 3 },
    })
    expect(await optionalRead(Promise.reject(new PhloApiError(503)))).toEqual({
      state: 'unavailable',
      error: 'Phlo API request failed (503).',
    })
    for (const status of [401, 403]) {
      await expect(
        optionalRead(Promise.reject(new PhloApiError(status))),
      ).rejects.toMatchObject({ status })
    }
  })

  const snapshot = z.object({
    env: z.enum(['prod', 'staging']),
    snapshot_id: z.string(),
    rows: z.number().int(),
  })

  it('shows the public backend-unavailable message and retains the HTTP status', async () => {
    await expect(
      parseApiResponse({
        response: new Response('private backend details', { status: 403 }),
        schema: snapshot,
      }),
    ).rejects.toThrow('Your account does not have permission')
    await expect(
      parseApiResponse({
        response: Response.json(
          {
            error: {
              code: 'backend_unavailable',
              message:
                'Check definitions cannot be isolated: repository-local hasAssetChecks proof is missing or another repository declares checks for this asset. Use a workspace with uniquely scoped check definitions.',
            },
          },
          { status: 503 },
        ),
        schema: snapshot,
      }),
    ).rejects.toThrow(
      'Check definitions cannot be isolated: repository-local hasAssetChecks proof is missing or another repository declares checks for this asset. Use a workspace with uniquely scoped check definitions.',
    )
    await expect(
      parseApiResponse({
        response: Response.json(
          {
            error: { code: 'backend_unavailable', message: 'Check scope.' },
          },
          { status: 503 },
        ),
        schema: snapshot,
      }),
    ).rejects.toMatchObject({ status: 503, name: 'PhloApiError' })
    await expect(
      parseApiResponse({
        response: new Response('private backend details', { status: 503 }),
        schema: snapshot,
      }),
    ).rejects.toThrow('Phlo API request failed (503).')
  })

  it('translates recognized reclamation guards and shows other conflicts as written', async () => {
    for (const [reason, explanation] of [
      [
        'retention_minimum_not_elapsed',
        'The configured minimum audit retention period has not elapsed. Archiving alone does not permit reclamation.',
      ],
      [
        'reclamation_requires_resolved_mutations',
        'Reclamation requires resolved mutation evidence. Reconcile durable receipts first; do not retry an unknown mutation.',
      ],
    ]) {
      await expect(
        parseApiResponse({
          response: Response.json(
            {
              error: {
                code: 'bad_input',
                message: `${reason}: token=private-backend-value`,
              },
            },
            { status: 409 },
          ),
          schema: snapshot,
        }),
      ).rejects.toMatchObject({
        status: 409,
        reasonCode: reason,
        message: explanation,
      })
    }
    await expect(
      parseApiResponse({
        response: Response.json(
          {
            error: {
              code: 'conflict',
              message:
                'Select a new table name. bronze.orders was created on main after this upload was prepared.',
            },
          },
          { status: 409 },
        ),
        schema: snapshot,
      }),
    ).rejects.toThrow(
      /^Select a new table name\. bronze\.orders was created on main after this upload was prepared\.$/,
    )
  })

  it('keeps unreadable error payloads generic, shortens long ones and hides secrets', async () => {
    await expect(
      parseApiResponse({
        response: new Response('{"error":', { status: 503 }),
        schema: snapshot,
      }),
    ).rejects.toThrow('Phlo API request failed (503).')
    await expect(
      parseApiResponse({
        response: Response.json(
          {
            error: {
              code: 'backend_unavailable',
              message: `Trino did not answer ${'x'.repeat(900)}`,
            },
          },
          { status: 503 },
        ),
        schema: snapshot,
      }),
    ).rejects.toThrow(/^Trino did not answer x{578}…$/)
    await expect(
      parseApiResponse({
        response: Response.json(
          {
            error: {
              code: 'access_denied',
              message: 'access_denied',
            },
          },
          { status: 403 },
        ),
        schema: snapshot,
      }),
    ).rejects.toThrow(
      /^Your account does not have permission for this page or action\. Contact a Phlo administrator\. Reason: access_denied\.$/,
    )
    await expect(
      parseApiResponse({
        response: Response.json(
          {
            error: {
              code: 'backend_unavailable',
              message:
                'Trino refused authorization=Bearer private-token at http://phlo:hunter2@trino:8080',
            },
          },
          { status: 503 },
        ),
        schema: snapshot,
      }),
    ).rejects.toThrow(
      /^Trino refused authorization=\[redacted\] at http:\/\/\[redacted\]@trino:8080$/,
    )
  })

  it.each([
    ['Trino failed: select * from secret_table', undefined],
    ['Could not run Insert Into gold.pay values (1)', undefined],
    ['Query failed near select id, pay from staff', undefined],
    [
      'Name the metrics to select; SELECT * is not supported.',
      'Name the metrics to select; SELECT * is not supported.',
    ],
    [
      'Only SELECT * FROM <known_table> is supported.',
      'Only SELECT * FROM <known_table> is supported.',
    ],
    [
      'Select a table before you upload the file.',
      'Select a table before you upload the file.',
    ],
    [
      'Cannot read https://store/bucket/a.csv?X-Amz-Signature=abc now',
      'Cannot read https://store/bucket/a.csv now',
    ],
  ])('filters %s', (message, shown) => {
    expect(new PhloApiError(503, message).detail).toBe(shown)
  })

  it('keeps an internal error generic', async () => {
    await expect(
      parseApiResponse({
        response: Response.json(
          { error: { code: 'internal_error', message: 'pool of db-1 broke' } },
          { status: 500 },
        ),
        schema: snapshot,
      }),
    ).rejects.toThrow(
      /^Phlo API request failed \(500\)\. Reason: internal_error\.$/,
    )
  })

  it('passes notebook explanations through the same safety filter', async () => {
    const refused = (code: string, message: string, status = 422) =>
      parseApiResponse({
        response: Response.json({ error: { code, message } }, { status }),
        schema: snapshot,
      }).catch((error: unknown) => error)
    const invalid = await refused(
      'notebook_invalid',
      'Model names use lowercase letters, digits and _.',
    )
    expect(invalid).toMatchObject({
      status: 422,
      reasonCode: 'notebook_invalid',
      detail: 'Model names use lowercase letters, digits and _.',
    })
    const sql = await refused(
      'notebook_invalid_query',
      'SELECT * FROM secret_table failed',
    )
    expect(sql).toMatchObject({ status: 422, detail: undefined })
    const other = await refused(
      'unprocessable_input',
      'sql must be a SELECT that reads FROM semantic.metrics.',
    )
    expect(other).toMatchObject({
      status: 422,
      detail: 'sql must be a SELECT that reads FROM semantic.metrics.',
    })
    const busy = await refused(
      'notebook_kernel_busy',
      'The kernel is still running a cell.',
      409,
    )
    expect(busy).toMatchObject({
      status: 409,
      detail: 'The kernel is still running a cell.',
    })
  })

  it('preserves unsafe integer digits while keeping safe integers numeric', async () => {
    const result = await parseApiResponse({
      response: new Response(
        '{"env":"staging","snapshot_id":9007199254740993,"rows":7}',
      ),
      schema: snapshot,
      env: 'staging',
    })
    expect(result).toEqual({
      env: 'staging',
      snapshot_id: '9007199254740993',
      rows: 7,
    })
  })

  it('reads a large float, which Python writes as 1e+16, as a number', async () => {
    const result = await parseApiResponse({
      response: new Response('{"e":1e+16,"f":10000000000000000.0}'),
      schema: z.object({ e: z.number(), f: z.number() }),
    })
    expect(result).toEqual({ e: 1e16, f: 1e16 })
  })

  it('exposes safe reason and correlation identifiers but never SQL or unsafe IDs', async () => {
    await expect(
      parseApiResponse({
        response: Response.json(
          {
            error: {
              code: 'bad_gateway',
              message: 'Dagster returned an invalid response.',
            },
          },
          { status: 502, headers: { 'x-request-id': 'request-1129' } },
        ),
        schema: snapshot,
      }),
    ).rejects.toMatchObject({
      status: 502,
      reasonCode: 'bad_gateway',
      correlationId: 'request-1129',
      message: expect.stringContaining('Reference: request-1129.'),
    })
    await expect(
      parseApiResponse({
        response: Response.json(
          {
            error: {
              code: 'backend_unavailable',
              message: 'SELECT confidential FROM table',
            },
          },
          { status: 503, headers: { 'x-request-id': 'password=private' } },
        ),
        schema: snapshot,
      }),
    ).rejects.toMatchObject({
      message: 'Phlo API request failed (503). Reason: backend_unavailable.',
      correlationId: undefined,
    })
  })

  it('rejects valid data returned for the wrong environment', async () => {
    await expect(
      parseApiResponse({
        response: Response.json({ env: 'prod', snapshot_id: '42', rows: 3 }),
        schema: snapshot,
        env: 'staging',
      }),
    ).rejects.toThrow('Phlo API returned data for a different environment.')
  })

  it('rejects a response that does not satisfy the declared schema', async () => {
    await expect(
      parseApiResponse({
        response: Response.json({
          env: 'staging',
          snapshot_id: '42',
          rows: '7',
        }),
        schema: snapshot,
        env: 'staging',
      }),
    ).rejects.toThrow('Phlo API response did not match the expected contract.')
  })

  it('takes an answer without content for what it is, and an empty one for a fault', async () => {
    expect(
      await parseApiResponse({
        response: new Response(null, { status: 204 }),
        schema: z.unknown(),
      }),
    ).toBeNull()
    await expect(
      parseApiResponse({ response: new Response(''), schema: z.unknown() }),
    ).rejects.toThrow('Phlo API returned invalid JSON.')
  })

  it('rejects malformed JSON rather than returning empty data', async () => {
    await expect(
      parseApiResponse({
        response: new Response('{"env":'),
        schema: snapshot,
      }),
    ).rejects.toThrow('Phlo API returned invalid JSON.')
  })

  it('returns CSV text without trying to parse it as JSON', async () => {
    const csv = 'order_id,status\nO-7,fulfilled\n'
    await expect(
      parseApiResponse({
        response: new Response(csv),
        schema: z.string(),
        responseType: 'text',
      }),
    ).resolves.toBe(csv)
  })
})

describe('service health setup labels', () => {
  it('distinguishes missing bindings and failed configured probes', () => {
    const items = servicesSchema.parse({
      env: 'staging',
      items: [
        {
          id: 'trino',
          status: 'unknown',
          observed_at: null,
          response_time_seconds: null,
          reason: 'no_environment_binding',
        },
        {
          id: 'catalog-api',
          status: 'unavailable',
          observed_at: '2026-10-03T10:00:00Z',
          response_time_seconds: 0.1,
          reason: 'health_probe_failed',
        },
        {
          id: 'shared-platform',
          status: 'unavailable',
          observed_at: '2026-10-03T10:00:00Z',
          response_time_seconds: 5,
          reason: 'health_probe_deadline_exceeded',
        },
        {
          id: 'nessie',
          status: 'unknown',
          observed_at: null,
          response_time_seconds: null,
          reason: 'probe_not_configured',
        },
        {
          id: 'unused-plugin',
          status: 'inactive',
          observed_at: null,
          response_time_seconds: null,
          reason: 'disabled',
        },
      ],
      next_cursor: null,
    }).items

    expect(serviceHealthLabel(items[0])).toBe('not bound')
    expect(serviceHealthLabel(items[1])).toBe('probe failed')
    expect(serviceHealthLabel(items[2])).toBe('probe timed out')
    expect(environmentServices(items).map((service) => service.id)).toEqual([
      'catalog-api',
      'shared-platform',
      'nessie',
    ])
  })

  it('lists a service that keeps restarting first and leaves finished setup jobs out', () => {
    const observed_at = new Date().toISOString()
    const service = (id: string, status: string, reason: string) => ({
      id,
      status,
      observed_at,
      response_time_seconds: null,
      reason,
    })
    const items = servicesSchema.parse({
      env: 'dev',
      items: [
        service('dagster', 'healthy', 'healthy'),
        service('minio-setup', 'inactive', 'completed'),
        {
          ...service('superset', 'unhealthy', 'restarting'),
          detail: 'restarted 12 times, last exit code 1',
        },
        service('trino', 'degraded', 'starting'),
      ],
      next_cursor: null,
    }).items

    expect(
      environmentServices(items).map((item) => [
        item.id,
        serviceHealthLabel(item),
      ]),
    ).toEqual([
      ['superset', 'keeps restarting'],
      ['dagster', 'healthy'],
      ['trino', 'starting'],
    ])
  })
})
