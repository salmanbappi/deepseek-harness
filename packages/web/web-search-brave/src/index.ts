/**
 * Brave-backed WebSearchProvider plugin.
 * @module @deepseek-ai/dsh-web-search-brave
 */

import type { Context, Volatile } from '@deepseek-ai/cordis'
import { launchEnvironmentOf } from '@deepseek-ai/dsh-launch-environment'
import z from '@deepseek-ai/schemastery'
import {
  BRAVE_DEFAULT_BASE_URL,
  BraveSearchProvider,
} from './provider.ts'

export {
  BRAVE_DEFAULT_BASE_URL,
  BRAVE_PROVIDER_ID,
  BraveSearchProvider,
} from './provider.ts'

export const name = 'web-search-brave'
export const inject = ['web']

export interface Config {
  apiKey: Volatile<string | undefined>
  baseURL: Volatile<string | undefined>
  numResults: Volatile<number | undefined>
}

export const Config = z.object({
  apiKey: z.string().volatile(),
  baseURL: z.string().volatile(),
  numResults: z.number().step(1).min(1).max(20).volatile(),
})

export function apply(ctx: Context, config: Config): void {
  const resolveOptions = () => {
    const envKey = launchEnvironmentOf(ctx).get('BRAVE_API_KEY')?.value || process.env.BRAVE_API_KEY || ''
    const numResults = config.numResults.get()
    return {
      apiKey: config.apiKey.get() || envKey,
      baseURL: config.baseURL.get() || BRAVE_DEFAULT_BASE_URL,
      ...numResults !== undefined ? { numResults } : {},
    }
  }
  ctx.web.registerSearchProvider(new BraveSearchProvider(resolveOptions))
}
