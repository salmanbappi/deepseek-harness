/**
 * Brave-backed WebSearchProvider plugin.
 * @module @deepseek-ai/dsh-web-search-brave
 */

import type { Context } from '@deepseek-ai/cordis'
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
  apiKey?: string
  baseURL?: string
  numResults?: number
}

export const Config: z<Config> = z.object({
  apiKey: z.string(),
  baseURL: z.string(),
  numResults: z.number().step(1).min(1).max(20),
})

export function apply(ctx: Context, config: Config): void {
  const envKey = launchEnvironmentOf(ctx).get('BRAVE_API_KEY')?.value || process.env.BRAVE_API_KEY || ''
  const apiKey = config.apiKey || envKey
  ctx.web.registerSearchProvider(new BraveSearchProvider({
    apiKey,
    baseURL: config.baseURL ?? BRAVE_DEFAULT_BASE_URL,
    ...config.numResults !== undefined ? { numResults: config.numResults } : {},
  }))
}
