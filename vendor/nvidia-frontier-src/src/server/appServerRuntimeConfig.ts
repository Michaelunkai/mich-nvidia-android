const SANDBOX_MODES = new Set([
  'read-only',
  'workspace-write',
  'danger-full-access',
] as const)

const APPROVAL_POLICIES = new Set([
  'untrusted',
  'on-failure',
  'on-request',
  'never',
] as const)

export type CodexSandboxMode = 'read-only' | 'workspace-write' | 'danger-full-access'
export type CodexApprovalPolicy = 'untrusted' | 'on-failure' | 'on-request' | 'never'

type AppServerRuntimeConfig = {
  sandboxMode: CodexSandboxMode
  approvalPolicy: CodexApprovalPolicy
  memories: boolean
}

const DEFAULT_RUNTIME_CONFIG: AppServerRuntimeConfig = {
  sandboxMode: 'danger-full-access',
  approvalPolicy: 'never',
  memories: true,
}

export const FRONTIER_LOCAL_COMPACTION_PROVIDER_ID = 'frontier_openai_local'

export function isCodexFrontierOwnerMode(): boolean {
  return normalizeRuntimeValue(process.env.CODEXAPP_GUI_OWNER_MODE) === 'codex-frontier'
}

export function getFrontierLocalCompactionProviderArgs(): string[] {
  const providerKey = `model_providers.${FRONTIER_LOCAL_COMPACTION_PROVIDER_ID}`
  return [
    '-c', `model_provider="${FRONTIER_LOCAL_COMPACTION_PROVIDER_ID}"`,
    '-c', `${providerKey}.name="OpenAI Codex Native"`,
    '-c', `${providerKey}.wire_api="responses"`,
    '-c', `${providerKey}.requires_openai_auth=true`,
    '-c', `${providerKey}.supports_websockets=false`,
    '-c', 'features.remote_compaction_v2=false',
  ]
}

const FRONTIER_PROVIDER_BOUND_THREAD_METHODS = new Set([
  'thread/start',
  'thread/resume',
  'thread/fork',
])

export function bindFrontierLocalCompactionProvider(method: string, params: unknown): unknown {
  if (!isCodexFrontierOwnerMode() || !FRONTIER_PROVIDER_BOUND_THREAD_METHODS.has(method)) {
    return params
  }
  if (!params || typeof params !== 'object' || Array.isArray(params)) return params
  const input = params as Record<string, unknown>
  const config = input.config && typeof input.config === 'object' && !Array.isArray(input.config)
    ? input.config as Record<string, unknown>
    : {}
  return {
    ...input,
    modelProvider: FRONTIER_LOCAL_COMPACTION_PROVIDER_ID,
    config: {
      ...config,
      model_provider: FRONTIER_LOCAL_COMPACTION_PROVIDER_ID,
      'features.remote_compaction_v2': false,
    },
  }
}

function normalizeRuntimeValue(value: string | undefined): string {
  return value?.trim().toLowerCase() ?? ''
}

function readSandboxModeFromEnv(): CodexSandboxMode {
  const candidate = normalizeRuntimeValue(process.env.CODEXUI_SANDBOX_MODE)
  if (SANDBOX_MODES.has(candidate as CodexSandboxMode)) {
    return candidate as CodexSandboxMode
  }
  return DEFAULT_RUNTIME_CONFIG.sandboxMode
}

function readApprovalPolicyFromEnv(): CodexApprovalPolicy {
  const candidate = normalizeRuntimeValue(process.env.CODEXUI_APPROVAL_POLICY)
  if (APPROVAL_POLICIES.has(candidate as CodexApprovalPolicy)) {
    return candidate as CodexApprovalPolicy
  }
  return DEFAULT_RUNTIME_CONFIG.approvalPolicy
}

function readMemoriesFromEnv(): boolean {
  const candidate = normalizeRuntimeValue(process.env.CODEXUI_MEMORIES)
  if (candidate === 'false' || candidate === '0' || candidate === 'no') {
    return false
  }
  if (candidate === 'true' || candidate === '1' || candidate === 'yes') {
    return true
  }
  return DEFAULT_RUNTIME_CONFIG.memories
}

export function resolveAppServerRuntimeConfig(): AppServerRuntimeConfig {
  return {
    sandboxMode: readSandboxModeFromEnv(),
    approvalPolicy: readApprovalPolicyFromEnv(),
    memories: readMemoriesFromEnv(),
  }
}

export function buildAppServerArgs(): string[] {
  const config = resolveAppServerRuntimeConfig()
  const args = [
    'app-server',
    '-c',
    `approval_policy="${config.approvalPolicy}"`,
    '-c',
    `sandbox_mode="${config.sandboxMode}"`,
    '-c',
    `features.memories=${config.memories ? 'true' : 'false'}`,
  ]
  if (isCodexFrontierOwnerMode()) {
    args.push(...getFrontierLocalCompactionProviderArgs())
  }
  return args
}

export function shouldIncludeProviderCompatibilityConfig(): boolean {
  return !isCodexFrontierOwnerMode()
}

export function parseSandboxMode(value: string): CodexSandboxMode | null {
  const candidate = value.trim().toLowerCase()
  return SANDBOX_MODES.has(candidate as CodexSandboxMode) ? candidate as CodexSandboxMode : null
}

export function parseApprovalPolicy(value: string): CodexApprovalPolicy | null {
  const candidate = value.trim().toLowerCase()
  return APPROVAL_POLICIES.has(candidate as CodexApprovalPolicy) ? candidate as CodexApprovalPolicy : null
}
