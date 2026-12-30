/** Writes the recipes that a visitor puts together. The server reads and checks them like any other. */

export type Combine = 'vote' | 'agree'

const nameOf = (model: string) =>
  model
    .replace(/^.*\//, '')
    .replace(/\W+/g, '_')
    .replace(/^(?=\d)/, 'm')

export function writeRecipe(models: string[], combine: Combine, needed: number, instruction: string): string {
  const quoted = instruction.replace(/\\/g, '\\\\').replace(/'/g, "\\'")
  const steps = models.map((model) => `${nameOf(model)}:/${model}($input)!'${quoted}'`)
  if (models.length === 1) return `(${steps[0]})!'$${nameOf(models[0]!)}'`
  const result = combine === 'vote' ? '/scorewitness/vote' : `/scorewitness/agree?needed=${needed}`
  return `(${steps.join(', ')})!${result}`
}
