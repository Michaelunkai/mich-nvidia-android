export type PseudoToolRequest = {
  prefixText: string
  toolName: string
  payload: string
}

export function formatLiveDuration(nowMs: number, startedAtMs: number): string {
  const elapsedMs = Number.isFinite(nowMs) && Number.isFinite(startedAtMs)
    ? Math.max(0, nowMs - startedAtMs)
    : 0
  const totalSeconds = Math.floor(elapsedMs / 1000)
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
  }
  return `${minutes}:${String(seconds).padStart(2, '0')}`
}

export function formatSignalAge(nowMs: number, updatedAtMs: number): string {
  const elapsedMs = Number.isFinite(nowMs) && Number.isFinite(updatedAtMs)
    ? Math.max(0, nowMs - updatedAtMs)
    : 0
  const seconds = Math.floor(elapsedMs / 1000)
  if (seconds < 2) return 'Live now'
  if (seconds < 60) return `Updated ${seconds}s ago`
  const minutes = Math.floor(seconds / 60)
  return `Updated ${minutes}m ago`
}

/**
 * Detects the legacy plain-text tool syntax emitted by non-Codex models.
 * Real Codex tool calls arrive as structured items and never pass through here.
 */
export function parsePseudoToolRequest(text: string): PseudoToolRequest | null {
  const normalized = text.replace(/\r\n/gu, '\n')
  const markerMatch = /(?:^|\n)<tool_call>\s*\n/iu.exec(normalized)
  if (!markerMatch || typeof markerMatch.index !== 'number') return null

  const beforeMarker = normalized.slice(0, markerMatch.index)
  const fenceCount = (beforeMarker.match(/```/gu) ?? []).length
  if (fenceCount % 2 === 1) return null

  const markerStart = markerMatch.index + (markerMatch[0].startsWith('\n') ? 1 : 0)
  const remainder = normalized.slice(markerStart + '<tool_call>'.length).trim()
  const lines = remainder.split('\n')
  if (lines[0]?.trim().toUpperCase() === 'TOOL') lines.shift()

  const toolName = lines.shift()?.trim() ?? ''
  const payload = lines.join('\n').trim().replace(/\n?<\/tool_call>\s*$/iu, '').trim()
  if (!/^[A-Za-z][A-Za-z0-9_.:-]{0,79}$/u.test(toolName)) return null
  if (!payload || (!payload.startsWith('{') && !payload.startsWith('['))) return null

  return {
    prefixText: normalized.slice(0, markerStart).trimEnd(),
    toolName,
    payload,
  }
}
