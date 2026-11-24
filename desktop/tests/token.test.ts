// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { generateToken } from '../src/main/token'

describe('generateToken（spec §6.1）', () => {
  it('返回 64 个十六进制字符（32 字节随机）', () => {
    expect(generateToken()).toMatch(/^[0-9a-f]{64}$/)
  })

  it('两次调用不重复（随机性）', () => {
    expect(generateToken()).not.toBe(generateToken())
  })
})
