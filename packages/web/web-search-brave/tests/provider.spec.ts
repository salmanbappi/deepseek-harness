import { describe, expect, it } from 'vitest'
import { BraveSearchProvider, mapBraveResult } from '../src/provider.ts'

describe('BraveSearchProvider', () => {
  it('reports availability based on non-empty apiKey', () => {
    expect(new BraveSearchProvider({ apiKey: '' }).available()).toBe(false)
    expect(new BraveSearchProvider({ apiKey: '  ' }).available()).toBe(false)
    expect(new BraveSearchProvider({ apiKey: 'BSA-test' }).available()).toBe(true)
  })

  it('maps Brave web results into WebSearchSource', () => {
    expect(mapBraveResult({ url: 'https://example.com', title: 'Example', description: ' hello ', page_age: '2026-01-01' }))
      .toEqual({ url: 'https://example.com', title: 'Example', snippet: 'hello', publishedAt: '2026-01-01' })
    expect(mapBraveResult({})).toBeUndefined()
  })
})
