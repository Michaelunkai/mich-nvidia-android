import type { IncomingMessage, ServerResponse } from 'node:http'
import { handleUnifiedResponsesProxyRequest } from './unifiedResponsesProxy.js'

function joinEndpoint(baseUrl: string, path: string): string {
  return `${baseUrl.replace(/\/+$/u, '')}${path}`
}

export function handleCustomEndpointProxyRequest(
  req: IncomingMessage,
  res: ServerResponse,
  options: {
    baseUrl: string
    bearerToken: string
    wireApi: 'responses' | 'chat'
  },
): void {
  handleUnifiedResponsesProxyRequest(req, res, {
    bearerToken: options.bearerToken,
    wireApi: options.wireApi,
    responsesEndpoint: joinEndpoint(options.baseUrl, '/responses'),
    chatCompletionsEndpoint: joinEndpoint(options.baseUrl, '/chat/completions'),
    missingKeyMessage: 'Missing custom endpoint API key',
    allowToolFallbackToResponses: false,
  })
}

export async function handleCustomEndpointModelsRequest(
  res: ServerResponse,
  options: {
    baseUrl: string
    bearerToken: string
  },
): Promise<void> {
  try {
    if (!options.baseUrl) {
      res.writeHead(503, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify({ error: 'Missing custom endpoint base URL' }))
      return
    }
    const headers: Record<string, string> = { Accept: 'application/json' }
    if (options.bearerToken) headers.Authorization = `Bearer ${options.bearerToken}`
    const response = await fetch(joinEndpoint(options.baseUrl, '/models'), {
      headers,
      signal: AbortSignal.timeout(15_000),
    })
    const body = Buffer.from(await response.arrayBuffer())
    res.writeHead(response.status, {
      'Content-Type': response.headers.get('content-type') || 'application/json',
      'Content-Length': String(body.length),
      'Cache-Control': 'private, max-age=60',
    })
    res.end(body)
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Unknown error'
    res.writeHead(502, { 'Content-Type': 'application/json' })
    res.end(JSON.stringify({ error: `Custom endpoint model catalog error: ${message}` }))
  }
}
