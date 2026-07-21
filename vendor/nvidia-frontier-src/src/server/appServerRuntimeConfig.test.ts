import { describe, expect, it } from 'vitest'
import {
  FRONTIER_LOCAL_COMPACTION_PROVIDER_ID,
  bindFrontierLocalCompactionProvider,
  buildAppServerArgs,
  getFrontierLocalCompactionProviderArgs,
  shouldIncludeProviderCompatibilityConfig,
} from './appServerRuntimeConfig'

describe('app-server runtime config', () => {
  it('enables Codex memories by default for spawned app-server processes', () => {
    const args = buildAppServerArgs()
    const featureIndex = args.indexOf('features.memories=true')

    expect(featureIndex).toBeGreaterThan(0)
    expect(args[featureIndex - 1]).toBe('-c')
  })

  it('can disable Codex memories through runtime configuration', () => {
    process.env.CODEXUI_MEMORIES = 'false'
    try {
      const args = buildAppServerArgs()
      const featureIndex = args.indexOf('features.memories=false')

      expect(featureIndex).toBeGreaterThan(0)
      expect(args[featureIndex - 1]).toBe('-c')
      expect(args).not.toContain('features.memories=true')
    } finally {
      delete process.env.CODEXUI_MEMORIES
    }
  })

  it('disables recursive custom-provider compatibility for the isolated Frontier runtime', () => {
    process.env.CODEXAPP_GUI_OWNER_MODE = 'codex-frontier'
    try {
      expect(shouldIncludeProviderCompatibilityConfig()).toBe(false)
      const args = buildAppServerArgs()
      expect(args).toContain(`model_provider="${FRONTIER_LOCAL_COMPACTION_PROVIDER_ID}"`)
      expect(args).toContain(`model_providers.${FRONTIER_LOCAL_COMPACTION_PROVIDER_ID}.requires_openai_auth=true`)
      expect(args).toContain(`model_providers.${FRONTIER_LOCAL_COMPACTION_PROVIDER_ID}.supports_websockets=false`)
      expect(args).toContain('features.remote_compaction_v2=false')
      expect(args.some((value) => value.includes(`${FRONTIER_LOCAL_COMPACTION_PROVIDER_ID}.base_url`))).toBe(false)
    } finally {
      delete process.env.CODEXAPP_GUI_OWNER_MODE
    }
  })

  it('defines a first-party-auth provider alias without a custom endpoint or token', () => {
    const args = getFrontierLocalCompactionProviderArgs()
    expect(args).toContain(`model_providers.${FRONTIER_LOCAL_COMPACTION_PROVIDER_ID}.name="OpenAI Codex Native"`)
    expect(args).not.toContain(expect.stringContaining('base_url'))
    expect(args).not.toContain(expect.stringContaining('env_key'))
    expect(args).not.toContain(expect.stringContaining('experimental_bearer_token'))
  })

  it('rebinds new, resumed, and forked Frontier threads to local compaction', () => {
    process.env.CODEXAPP_GUI_OWNER_MODE = 'codex-frontier'
    try {
      for (const method of ['thread/start', 'thread/resume', 'thread/fork']) {
        expect(bindFrontierLocalCompactionProvider(method, {
          threadId: 'thread-1',
          modelProvider: 'openai',
          config: { model_reasoning_effort: 'ultra' },
        })).toEqual({
          threadId: 'thread-1',
          modelProvider: FRONTIER_LOCAL_COMPACTION_PROVIDER_ID,
          config: {
            model_reasoning_effort: 'ultra',
            model_provider: FRONTIER_LOCAL_COMPACTION_PROVIDER_ID,
            'features.remote_compaction_v2': false,
          },
        })
      }
    } finally {
      delete process.env.CODEXAPP_GUI_OWNER_MODE
    }
  })

  it('preserves provider compatibility for other CodexApp runtimes', () => {
    process.env.CODEXAPP_GUI_OWNER_MODE = 'codex'
    try {
      expect(shouldIncludeProviderCompatibilityConfig()).toBe(true)
    } finally {
      delete process.env.CODEXAPP_GUI_OWNER_MODE
    }
  })
})
