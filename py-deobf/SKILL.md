---
name: Python Deobfuscation
description: Analyze obfuscated Python and Lua/Luau artifacts with Python parsers, bytecode tools, symbolic execution, and safe static workflows.
---

# Python deobfuscation workflow

Use Python for structured parsing, data extraction, bytecode inspection, symbolic constraints, and repeatable analysis scripts. Use a small `.mjs` driver only when orchestration or Node-based input handling is useful.

## Triage

1. Preserve the input and record its size, encoding, file signature, and hash.
2. Inspect only bounded prefixes/suffixes and targeted strings first. Never dump a whole large artifact into the conversation.
3. Identify the language and layers: source obfuscation, packed/compressed data, bytecode, VM dispatch, or missing external prototypes/resources.
4. Search for network access, dynamic code loading, filesystem writes, credentials, and executor/runtime dependencies before considering execution.
5. Keep generated artifacts and scratch files in a task-specific temporary directory; leave the original untouched.

## Python artifacts

- Parse Python source with `ast`; transform syntax trees and regenerate with a formatter or `ast.unparse` where supported.
- Inspect bytecode with `dis` and version-matched tools. Do not import or execute an unknown target to inspect it.
- Treat `marshal` and pickle payloads as unsafe. Decode formats without deserializing them through executable object hooks.
- For encrypted/encoded constants, write a deterministic decoder that accepts bounded input, reports counts and lengths, and emits recovered constants to a separate file.
- Use `z3-solver` for small, explicit constraints. State assumptions and validate candidate solutions against independent checks.
- Use `capstone`, `unicorn`, or `angr` only when the artifact is native code and static analysis establishes a bounded entry point. Emulate in an isolated process with strict time and memory limits.

## Lua and Luau artifacts

For untyped Luau source, use `scripts/review.py` to make a numbered static listing and a JSON map. The helper uses Python 3, Node.js, Tree-sitter and the Luau compiler. The dependencies are installed beside the helper. To restore them, run `npm ci --ignore-scripts --no-audit --no-fund` in `scripts/`.

```sh
python3 ~/.config/opencode/skills/py-deobf/scripts/review.py masked.luau review
```

Use a new output prefix. The input should have credentials masked at every occurrence, including duplicate string literals. The tool writes `review.txt` and `review.json`. It infers local names, simplifies redundant parentheses, compiles both forms without executing them and compares the normalized syntax trees with lexical binding IDs. Check inferred names against the source before describing their roles. The map includes line numbers for `loadSection` calls and any unresolved callbacks explicitly identified in comments. The script currently supports inputs up to 3 MB.

- Prefer a Luau-aware parser/compiler for syntax checks; do not execute the artifact just to test whether it parses.
- Use Python libraries such as `luaparser` only for compatible Lua syntax. Luau extensions (`+=`, type annotations, if-expressions, Roblox syntax) require preprocessing that preserves line/offset mappings or a Luau parser.
- Recover string tables and arithmetic/XOR decoders by emulating only the decoder logic with bounded inputs. Do not run the full script in Node `vm` or Python `exec`.
- For VM-based obfuscation, locate the dispatch loop and opcode table, then trace a copy with side-effecting globals stubbed. Record bounded `{opcode, pc, operands, registers}` summaries; avoid logging secrets or full register contents by default.
- If a factory references absent prototypes, bytecode, or external files, search the provided artifact set and metadata for those exact dependencies. Do not invent callback bodies. Report what can and cannot be recovered from the available inputs.

## Dynamic-analysis boundary

Treat samples as untrusted. Do not execute them in the host runtime, `node:vm`, Python `exec`/`eval`, or Roblox. If dynamic tracing is essential, use a disposable isolated environment with networking disabled, read-only inputs, bounded resources, and stubbed filesystem, time, debug, HTTP, WebSocket, and executor APIs. Trace only the minimal decoder or VM dispatcher and stop if the trace does not reach meaningful target logic.

## Deliverables and checks

- Save a readable output separately and preserve source locations where practical.
- Keep secrets masked in reports and generated copies; do not print credential values while counting or searching for them.
- Validate output syntax with a parser/compiler in compile-only mode. Never claim runtime equivalence unless both sides were safely executed with equivalent stubs.
- Summarize recovered behavior, external dependencies, unresolved layers, and the exact checks performed.
