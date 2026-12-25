import { useCallback } from 'react'
import { useAgroVisionAuth } from './clerk'

type Score = { class_id: number; crop: string; condition: string; score: number }
export type Prediction = { top_k: Score[] }

export class RequestError extends Error {
  constructor(message: string, readonly status: number, readonly requestId?: string) {
    super(message)
  }
}

export function useApiFetch() {
  const { getToken } = useAgroVisionAuth()
  return useCallback(async (path: string, options?: RequestInit) => {
    const token = await getToken()
    if (!token) throw new RequestError('Sign in to continue.', 401)
    const headers = new Headers(options?.headers)
    headers.set('Authorization', 'Bearer ' + token)
    return send(path, { ...options, headers, credentials: 'omit' })
  }, [getToken])
}

async function send(path: string, options: RequestInit) {
  let response: Response
  try {
    response = await fetch('/api/v1' + path, options)
  } catch {
    throw new RequestError('AgroVision could not be reached. Check your connection and try again.', 0)
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new RequestError(data?.message ?? (response.status === 429 ? 'Too many requests. Try again shortly.' : 'The service is temporarily unavailable.'),
      response.status, data?.request_id)
  }
  return response
}

export function useApi() {
  const fetchApi = useApiFetch()
  return async function request<T>(path: string, options?: RequestInit): Promise<T> {
    const response = await fetchApi(path, options)
    if (response.status === 204) return undefined as T
    return response.json().catch(() => {
      throw new RequestError('The service returned an unreadable response.', response.status)
    })
  }
}

