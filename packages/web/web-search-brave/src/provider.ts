/**
 * BraveSearchProvider: a WebSearchProvider backed by the Brave Search API.
 * @module @deepseek-ai/dsh-web-search-brave/provider
 */

import { WebError } from '@deepseek-ai/dsh-web'
import type {
  WebSearchProvider,
  WebSearchRequest,
  WebSearchResult,
  WebSearchSource,
} from '@deepseek-ai/dsh-web'

export const BRAVE_PROVIDER_ID = 'brave'
export const BRAVE_DEFAULT_BASE_URL = 'https://api.search.brave.com/res/v1'
const USER_AGENT = 'deepseek-harness/0.0.1'

export interface BraveSearchProviderOptions {
  apiKey: string
  baseURL?: string
  numResults?: number
}

interface BraveWebResultItem {
  url?: string
  title?: string
  description?: string
  page_age?: string
}

interface BraveSearchResponse {
  web?: {
    results?: BraveWebResultItem[]
  }
  message?: string
}

/** Map a single Brave Search web result into a normalized {@link WebSearchSource}. */
export function mapBraveResult(item: BraveWebResultItem): WebSearchSource | undefined {
  if (!item.url) return undefined
  return {
    url: item.url,
    ...item.title != null && item.title.length > 0 ? { title: item.title } : {},
    snippet: item.description?.trim() || '',
    ...item.page_age != null && item.page_age.length > 0 ? { publishedAt: item.page_age } : {},
  }
}

/** Search provider backed by Brave Search REST API (`/web/search`). */
export class BraveSearchProvider implements WebSearchProvider {
  readonly id = BRAVE_PROVIDER_ID
  private readonly getOptions: () => BraveSearchProviderOptions

  constructor(options: BraveSearchProviderOptions | (() => BraveSearchProviderOptions)) {
    this.getOptions = typeof options === 'function' ? options : () => options
  }

  available(): boolean {
    const key = this.getOptions().apiKey
    return typeof key === 'string' && key.trim().length > 0
  }

  async search(request: WebSearchRequest, signal?: AbortSignal): Promise<WebSearchResult> {
    const options = this.getOptions()
    const count = Math.min(20, Math.max(1, request.maxResults ?? options.numResults ?? 5))
    const base = (options.baseURL || BRAVE_DEFAULT_BASE_URL).replace(/\/+$/, '')
    const url = new URL(`${base}/web/search`)
    url.searchParams.set('q', request.query)
    url.searchParams.set('count', String(count))

    let response: Response
    try {
      response = await fetch(url.toString(), {
        method: 'GET',
        headers: {
          'Accept': 'application/json',
          'X-Subscription-Token': options.apiKey,
          'User-Agent': USER_AGENT,
        },
        ...signal === undefined ? {} : { signal },
      })
    } catch (error: unknown) {
      if (signal?.aborted) throw new WebError('search aborted', 'WEB_ABORTED')
      throw new WebError(`Brave search network request failed: ${String(error)}`, 'WEB_PROVIDER_ERROR', { cause: error })
    }

    if (!response.ok) {
      let message = `Brave search failed with HTTP status ${response.status}`
      try {
        const body = (await response.json()) as BraveSearchResponse
        if (body.message) message = `Brave: ${body.message}`
      } catch {}
      throw new WebError(message, 'WEB_PROVIDER_ERROR')
    }

    try {
      const payload = (await response.json()) as BraveSearchResponse
      const sources = (payload.web?.results ?? [])
        .map(mapBraveResult)
        .filter((source): source is WebSearchSource => source !== undefined)
      return { sources, truncated: false }
    } catch (error: unknown) {
      throw new WebError(`Brave returned invalid response: ${String(error)}`, 'WEB_PROVIDER_ERROR', { cause: error })
    }
  }
}
