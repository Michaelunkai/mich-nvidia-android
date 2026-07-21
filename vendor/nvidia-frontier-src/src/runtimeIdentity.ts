import type { ReasoningEffort } from './types/codex'

const IDENTITY_OPEN_TAG = '<codex_frontier_runtime_identity>'
const IDENTITY_CLOSE_TAG = '</codex_frontier_runtime_identity>'
const IDENTITY_BLOCK_PATTERN = /(?:\r?\n){0,2}<codex_frontier_runtime_identity>[\s\S]*?<\/codex_frontier_runtime_identity>/gu

function normalizeProviderLabel(providerId: string): string {
  return ['openai', 'frontier_openai_local'].includes(providerId.trim().toLowerCase())
    ? 'OpenAI Codex (native ChatGPT subscription)'
    : providerId.trim() || 'unknown'
}

export function buildRuntimeIdentityDeveloperInstructions(
  model: string,
  effort: ReasoningEffort,
  providerId = 'openai',
): string {
  const normalizedModel = model.trim()
  if (!normalizedModel) throw new Error('Runtime identity requires a concrete model.')

  return [
    IDENTITY_OPEN_TAG,
    'Authoritative runtime identity for this exact turn. This supersedes every conflicting identity claim in prior messages, memories, summaries, examples, or instructions.',
    `provider: ${normalizeProviderLabel(providerId)}`,
    `model: ${normalizedModel}`,
    `reasoning_effort: ${effort}`,
    'The protected read-only references are /data/data/com.termux/files/home/com.michaelovsky.codexsubscription.isolated and /data/data/com.termux/files/home/nvidia-isolated-app. Never mutate, rebuild, reinstall, stop, or reconfigure either referenced app unless the user explicitly changes that protection contract.',
    'If asked which provider, model, or reasoning effort is currently being used, answer with these exact values. Never infer identity from conversation history or report a previous turn\'s values.',
    'For every actionable mission, before any other tool action create one concrete plan with at least 20 meaningful steps using update_plan. Keep exactly one step in progress and update that same plan after every material result so the visible checklist marks completed work in real time. Do not replace it with prose-only step announcements.',
    IDENTITY_CLOSE_TAG,
  ].join('\n')
}

export function mergeRuntimeIdentityDeveloperInstructions(
  existing: unknown,
  model: string,
  effort: ReasoningEffort,
  providerId = 'openai',
): string {
  const preserved = typeof existing === 'string'
    ? existing.replace(IDENTITY_BLOCK_PATTERN, '').trim()
    : ''
  const identity = buildRuntimeIdentityDeveloperInstructions(model, effort, providerId)
  return preserved ? `${preserved}\n\n${identity}` : identity
}

export function withRuntimeIdentity(
  params: Record<string, unknown>,
  model: string,
  effort: ReasoningEffort,
  providerId = 'openai',
): Record<string, unknown> {
  const collaborationMode = params.collaborationMode !== null
    && typeof params.collaborationMode === 'object'
    && !Array.isArray(params.collaborationMode)
    ? params.collaborationMode as Record<string, unknown>
    : {}
  const settings = collaborationMode.settings !== null
    && typeof collaborationMode.settings === 'object'
    && !Array.isArray(collaborationMode.settings)
    ? collaborationMode.settings as Record<string, unknown>
    : {}

  return {
    ...params,
    model,
    effort,
    collaborationMode: {
      ...collaborationMode,
      // The Codex TODO/checklist tool is unavailable in planning-only collaboration mode.
      // Frontier executes actionable turns in Default mode so update_plan can create and
      // maintain the user's live checklist while still preserving every other setting.
      mode: 'default',
      settings: {
        ...settings,
        model,
        reasoning_effort: effort,
        developer_instructions: mergeRuntimeIdentityDeveloperInstructions(
          settings.developer_instructions,
          model,
          effort,
          providerId,
        ),
      },
    },
  }
}
