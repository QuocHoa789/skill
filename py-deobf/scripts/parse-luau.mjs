// Compile for diagnostics only. Never call the function returned by Luau.
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { Language, Parser } from 'web-tree-sitter'
import { LuauState } from 'luau-web'

const source = readFileSync(0, 'utf8')
const state = await LuauState.createAsync()
try {
  state.loadstring(source, 'review', true)
} catch (err) {
  console.error('Luau compile error', err.message.match(/:\d+:/)?.[0] ?? '')
  process.exitCode = 1
} finally {
  state.destroy()
}
if (process.exitCode) process.exit(process.exitCode)

await Parser.init()
const parser = new Parser()
const wasm = new URL('node_modules/tree-sitter-luau/tree-sitter-luau.wasm', import.meta.url)
parser.setLanguage(await Language.load(fileURLToPath(wasm)))
const tree = parser.parse(source)
if (tree.rootNode.hasError || tree.rootNode.endIndex !== source.length) {
  throw new Error('Incomplete Luau parse')
}

// Tree-sitter indices refer to UTF-16 code units, Python slices to code points.
const offset = new Uint32Array(source.length + 1)
let units = 0, points = 0
for (const char of source) {
  offset[units] = points++
  units += char.length
}
offset[units] = points
const cursor = tree.walk()
function visit() {
  const n = cursor.currentNode
  const children = []
  if (!['string', 'comment'].includes(n.type) && cursor.gotoFirstChild()) {
    do {
      if (cursor.currentNode.type !== 'comment') children.push(visit())
    } while (cursor.gotoNextSibling())
    cursor.gotoParent()
  }
  return [n.type, offset[n.startIndex], offset[n.endIndex], children]
}
process.stdout.write(JSON.stringify(visit()))
