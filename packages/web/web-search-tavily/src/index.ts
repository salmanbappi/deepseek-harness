/**
 * Tavily-backed WebSearchProvider plugin.
 * @module @deepseek-ai/dsh-web-search-tavily
 */

import type { Context, Volatile } from "@deepseek-ai/cordis"
import { launchEnvironmentOf } from "@deepseek-ai/dsh-launch-environment"
import z from "@deepseek-ai/schemastery"
import {
  TavilySearchProvider,
  TAVILY_DEFAULT_BASE_URL,
} from "./provider.ts"

export {
  TAVILY_DEFAULT_BASE_URL,
  TAVILY_PROVIDER_ID,
  TavilySearchProvider,
} from "./provider.ts"

export const name = "web-search-tavily"
export const inject = ["web"]

export interface Config {
  apiKey: Volatile<string | undefined>
  baseURL: Volatile<string | undefined>
  searchDepth: Volatile<"basic" | "advanced" | undefined>
  numResults: Volatile<number | undefined>
}

export const Config = z.object({
  apiKey: z.string().volatile(),
  baseURL: z.string().volatile(),
  searchDepth: z.union(["basic", "advanced"] as const).volatile(),
  numResults: z.number().step(1).min(1).volatile(),
})

export function apply(ctx: Context, config: Config): void {
  const resolveOptions = () => {
    const envKey = launchEnvironmentOf(ctx).get("TAVILY_API_KEY")?.value || process.env.TAVILY_API_KEY || ""
    const numResults = config.numResults.get()
    return {
      apiKey: config.apiKey.get() || envKey,
      baseURL: config.baseURL.get() || TAVILY_DEFAULT_BASE_URL,
      searchDepth: config.searchDepth.get() ?? "basic",
      ...numResults !== undefined ? { numResults } : {},
    }
  }
  ctx.web.registerSearchProvider(new TavilySearchProvider(resolveOptions))
}
