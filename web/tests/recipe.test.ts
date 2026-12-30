import { expect, it } from 'vitest'
import { writeRecipe } from '../src/recipe'

it('writes one model, a vote and an early stop', () => {
  expect(writeRecipe(['ollama/llama3.2-3b'], 'vote', 2, "It's on.")).toBe(
    "(llama3_2_3b:/ollama/llama3.2-3b($input)!'It\\'s on.')!'$llama3_2_3b'",
  )
  expect(writeRecipe(['m/a', 'm/b'], 'vote', 2, 'P')).toBe(
    "(a:/m/a($input)!'P', b:/m/b($input)!'P')!/scorewitness/vote",
  )
  expect(writeRecipe(['m/a', 'm/b'], 'agree', 2, 'P')).toMatch(/!\/scorewitness\/agree\?needed=2$/)
})
