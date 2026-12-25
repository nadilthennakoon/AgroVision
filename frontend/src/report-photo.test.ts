import { describe, expect, it } from 'vitest'
import { photoError } from './Operations'

describe('report photo validation', () => {
  it('accepts a phone photo and a supported file with no browser-provided type', () => {
    expect(photoError(new File(['test'], 'leaf.jpg', { type: 'image/jpeg' }))).toBe('')
    expect(photoError(new File(['test'], 'leaf.webp'))).toBe('')
  })

  it('checks missing, unsupported, and oversized files before sending a report', () => {
    expect(photoError(undefined)).toContain('Choose a photo')
    expect(photoError(new File(['text'], 'leaf.txt', { type: 'text/plain' }))).toContain('JPEG')
    expect(photoError(new File([new Uint8Array(8 * 1024 * 1024 + 1)], 'leaf.png', { type: 'image/png' }))).toContain('8 MB')
  })
})
