import { test as bunTest, expect } from 'bun:test'
// Only tests that take no engine argument run here: `test(name, () => …)`. Tests written as
// `test(name, async ($, on) => …)` need Claude Code's own test harness and are skipped.
export function test(name, fn) {
  if (fn.length === 0) bunTest(name, fn)
  else bunTest.skip(name, () => {})
}
export { expect }
