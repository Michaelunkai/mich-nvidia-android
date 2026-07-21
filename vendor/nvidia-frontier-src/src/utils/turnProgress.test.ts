import { describe, expect, it } from 'vitest'
import { formatLiveDuration, formatSignalAge, parsePseudoToolRequest } from './turnProgress'

describe('live progress formatting', () => {
  it('formats elapsed time continuously without pretending to know a percentage', () => {
    expect(formatLiveDuration(16_000, 0)).toBe('0:16')
    expect(formatLiveDuration(3_723_000, 0)).toBe('1:02:03')
  })

  it('describes the age of the latest real activity signal', () => {
    expect(formatSignalAge(10_500, 10_000)).toBe('Live now')
    expect(formatSignalAge(42_000, 10_000)).toBe('Updated 32s ago')
    expect(formatSignalAge(140_000, 10_000)).toBe('Updated 2m ago')
  })
})

describe('legacy pseudo tool markup', () => {
  it('extracts a malformed plain-text tool request while preserving the assistant preface', () => {
    expect(parsePseudoToolRequest([
      'I will inspect the gateway.',
      '<tool_call>',
      'TOOL',
      'skill',
      '{"name":"windows-autonomy-gateway","action":"info"}',
    ].join('\n'))).toEqual({
      prefixText: 'I will inspect the gateway.',
      toolName: 'skill',
      payload: '{"name":"windows-autonomy-gateway","action":"info"}',
    })
  })

  it('does not reinterpret examples inside fenced code or inline prose', () => {
    expect(parsePseudoToolRequest('```\n<tool_call>\nTOOL\nskill\n{}\n```')).toBe(null)
    expect(parsePseudoToolRequest('The token <tool_call> is legacy syntax.')).toBe(null)
  })
})
