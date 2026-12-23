type Score = { class_id: number; crop: string; condition: string; score: number }
export type Prediction = { top_k: Score[] }

export class RequestError extends Error {
  constructor(message: string, readonly status: number, readonly requestId?: string) {
    super(message)
  }
}

export async function request<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch('/api/v1' + path, options)
  } catch {
    throw new RequestError('AgroVision could not be reached. Check your connection and try again.', 0)
  }
  if (response.status === 204) return undefined as T
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    throw new RequestError(data?.message ?? (response.status === 429 ? 'Too many requests. Try again shortly.' : 'The service is temporarily unavailable.'),
      response.status, data?.request_id)
  }
  if (data === null) throw new RequestError('The service returned an unreadable response.', response.status)
  return data as T
}

