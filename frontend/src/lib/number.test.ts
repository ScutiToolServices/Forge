import { expect, test } from 'vitest'
import { numberError } from './number'

test('numbers the server takes', () => {
  for (const [text, whole] of [['1', true], [' 10 ', true], ['0.5', false], ['10', false]] as const) expect(numberError(text, 0.1, 10, whole), text).toBe('')
  for (const [text, whole] of [['', true], ['0', true], ['11', true], ['1.5', true], ['1e1', false], ['-1', false], ['0.05', false]] as const) expect(numberError(text, 0.1, 10, whole), text).not.toBe('')
})
