import { describe, expect, it, vi } from 'vitest'
import { HttpFetchProvider } from '@deepseek-ai/dsh-web-fetch-http'

const { mockFetch } = vi.hoisted(() => ({
  mockFetch: vi.fn(async () => new Response('<html><body><p>ok</p></body></html>', {
    status: 200,
    headers: { 'content-type': 'text/html; charset=utf-8' },
  })),
}))

vi.mock('undici', () => ({
  default: { fetch: mockFetch },
}))

describe('HttpFetchProvider CJS-in-ESM undici interop', () => {
  it('resolves fetch from undici.default when bundled as CJS-in-ESM', async () => {
    const provider = new HttpFetchProvider({
      maxResponseBytes: 1_000,
      maxBodyChars: 1_000,
      timeoutMs: 5_000,
      maxRedirects: 0,
      userAgent: 'test-agent/1.0',
    })

    const result = await provider.fetch({ url: 'http://example.com/' })
    expect(mockFetch).toHaveBeenCalledTimes(1)
    expect(result.url).toBe('http://example.com/')
    expect(result.statusCode).toBe(200)
    expect(result.body.content).toContain('ok')
  })
})
