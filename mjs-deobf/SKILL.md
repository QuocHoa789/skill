---
name: mjs-deobf
description: Dynamic deobfuscation for Lua/Luau and Roblox scripts. Uses Node .mjs orchestration, Python analysis, and QuocHoa789/runtime envlog when applicable.
---

# Mission

Deobfuscate Lua/Luau and Roblox scripts with evidence from execution. Prefer a
readable, behavior-preserving result over a speculative static rewrite. Keep the
original input immutable and record every transformation and runtime assumption.

# Non-negotiable rules

1. Never put an entire sample in the model prompt or terminal output. For
   identification, inspect only metadata plus the first and last 50 lines.
2. A VM-based sample or a file over 5,000 lines requires a dynamic trace. Static
   analysis alone is not a successful result.
3. `.mjs` is the orchestrator: filesystem reads, process spawning, pass control,
   timeouts, and JSONL normalization. Use Python for z3/angr/unicorn/capstone,
   AST work, and data processing; do not port a solver into JavaScript.
4. Run untrusted samples in a rootless, read-only, network-disabled sandbox (or
   an equivalent isolated runtime), with a 30-second default timeout and a
   memory/process limit. Never use `node:vm` for the complete untrusted sample.
5. Never send real Roblox credentials, webhooks, executor state, personal files,
   or network requests into the sample. Use the fake environment unless a user
   explicitly asks for a controlled Roblox Studio/native run.
6. Do not claim a value or branch is resolved without trace, parser, or
   equivalence evidence. Preserve unresolved behavior with an `UNRESOLVED`
   annotation and explain it in the report.

# Input inventory

Before analysis, record:

- absolute input path, byte size, line count, SHA-256, and detected encoding;
- Lua versus Luau syntax (`+=`, `-=`, `::`, type annotations, compound table
  iteration, `buffer`, and Roblox datatypes);
- likely packer/VM family: Luraph, MoonSec, IronBrew, Prometheus, 23-cb, or
  an unknown custom dispatcher;
- signs of string/constant decoding, `loadstring`, buffer mutation, flattened
  control flow, integrity checks, and virtual dispatch.

Do not overwrite the source. Keep inventory and small head/tail excerpts in
`source_meta.json` and not in a giant console dump.

# Roblox envlog runtime

For Roblox/Luau samples, use:

`https://github.com/QuocHoa789/runtime.git`

The repository currently provides `luraphruntime.zip`, containing:

- `runtime/envlog.luau` — fake Roblox/executor environment and renderer;
- `runtime/roblox_api.luau` — API/enums data;
- `runtime/datatypes.luau` — offline datatype models;
- `runtime/unicode_data.luau` — Unicode data.

The archive is a runtime library, not a complete CLI. Build a small harness for
the installed Luau interpreter; do not assume `envlog.luau` can run by itself.
The harness must provide these globals before loading the runtime:

- `__SOURCE`: the protected source as a string;
- `__CONFIG`: runtime options;
- `__ROBLOX`: the API strings plus the datatype table from the archive;
- `__UNICODE`: the Unicode table from the archive;
- optional `__P2D` for recorded Path2D answers;
- optional `__CHUNKS` for previously instrumented `loadstring` layers.

Do not use `native=true` outside Roblox Studio. The offline fake environment is
the default. Keep the generated harness outside the source and save its config
in the pass directory.

## Recommended first pass

Start with a bounded, readable pass:

```lua
{
  max_stmts = 250000,
  max_block = 25000,
  max_waits = 50,
  max_depth = 24,
  time_budget = 30,
  fold = true,
  flat_env = false,
  trace = true,
  probe = true,
  dump_strings = true,
}
```

Use targeted follow-up passes instead of enabling every noisy option at once:

- `ptrace=true`: proxy/API calls and arguments;
- `oplog=N`: bounded operation ring;
- `inline_probe=true`: recent VM activity at an error/abort;
- `devirt=true`: proto capture and forced decoding;
- `spin=...`: watchdog for a dispatch loop that never yields;
- `getlog=true` or `debug_stack=true`: only when global/stack behavior is the
  question;
- `p2d_check=true` with recorded `__P2D`: only for Path2D replay validation.

## Parse runtime output

Keep raw output unchanged, then normalize it into JSONL. Handle these markers:

- `\0ENVLOG-BEGIN` / `\0ENVLOG-END` — result boundary;
- `\0TR` — recorded operation trace;
- `\0PROTOS` — captured proto metadata;
- `\0CHUNK` — hex-encoded dynamically loaded source;
- `\0ENVLOG-STRINGS` — collected strings;
- `\0TRIGGER` — anti-tamper trigger;
- `\0P2D` / `\0P2DMISS` — Path2D capture/replay state;
- `\0HOOKERR` — end-hook failure.

For every `\0CHUNK`:

1. decode the hex payload and save it under `chunks/`;
2. compute its runtime key and pass the instrumented version through
   `__CHUNKS` on the next run;
3. repeat until no new chunk appears, output hashes stabilize, or the layer
   budget is reached;
4. never silently discard an unloaded layer.

For `\0PROTOS`, retain raw metadata and analyze only live protos first. A short
trace is not proof that a large VM is simple: unpack outer layers before
stopping.

# Analysis tracks

## A. String/constant obfuscation

1. Parse with a Lua 5.1/5.3 parser only when the source is actually compatible.
2. For Luau, use a Luau parser/compiler or token-level preprocessing that keeps
   line mappings and type syntax intact.
3. Locate string tables and decoder operations (lookup, XOR, add/subtract,
   rotate, byte packing).
4. Emulate only a proven-pure decoder in a sandbox. Do not execute the complete
   untrusted sample in `node:vm`.
5. Write `constants.json`, replace only verified uses, and validate matching
   `function/do/if/repeat/for` terminators.

## B. VM/virtualized obfuscation

1. Establish controlled globals before tracing. Stub time/debug observations only
   when needed, and record each stub; do not blindly remove integrity checks.
2. Capture live `{opcode, pc, operands, registers, effects}` where the runtime
   exposes them. Store bounded `trace.jsonl`, not an unbounded log.
3. Group by opcode id and infer semantics from register/table effects such as
   `LOADK`, `MOVE`, arithmetic, comparison, call, return, and jump.
4. Use Python/z3 for constants and constraints. Do not attempt to explain every
   callback if only a small live subset is required.
5. If fewer than 20 live operations are observed in a file over 5,000 lines,
   treat it as a likely multi-layer or outer unpacking problem and continue with
   chunk/payload extraction.

The old-style dispatch hook is only a fallback and must be verified against the
actual source; never apply it blindly:

```js
const patched = src.replace(
  /(local\s+op\s*=\s*code\[pc\]\s*;?\s*pc\s*=\s*pc\s*\+\s*1)/,
  "$1;__TRACE(op,pc,R)"
);
```

# Anti-analysis and budgets

Use runtime suppression, controlled stubs, and watchdogs before changing the
sample. Record whether the run ended as `finished`, loop-truncated, budget-
aborted, anti-tamper-suppressed, compile error, or script error. A failed pass
must remain visible in the report. Never turn a timeout into a guessed result.

# Reconstruction

Use envlog's reconstructed text as the base for Roblox samples. Then perform
small, evidence-backed transformations:

- resolve proxy expressions only when the runtime observed their value;
- rename locals deterministically without changing scope or evaluation order;
- fold constants and remove dead code only after verification;
- preserve Roblox API names, datatype constructors, callbacks, and event order;
- keep `-- UNRESOLVED: ...` markers for unknown values or unexecuted branches.

For Luau, compile with a Luau-aware tool. Do not use regex-only rewrites for
nested blocks, functions, closures, or type syntax.

# Verification

1. Compile/parse both original and reconstructed sources with `luau-analyze`,
   Luau bytecode compilation, or the strongest available Luau checker.
2. Run both through the same fake environment, deterministic time/random stubs,
   inputs, and budgets.
3. Compare return values, emitted statements, API/property/index accesses,
   side effects, errors, and the order of observable calls.
4. For VM work, replay the captured trace against the reconstructed model and
   compare the live opcode/PC sequence where available.
5. If equivalence is partial, list the exact first divergence and its evidence.

# Required output

```text
OUTPUT_DIR/
├── original.sha256
├── source_meta.json
├── raw/envlog_pass_*.txt
├── traces/trace.jsonl
├── chunks/
├── constants.json
├── protos.json
├── final.deobf.luau
├── unresolved.json
└── report.md
```

`report.md` must state the detected obfuscator, runtime commit/archive hash,
every config/pass, loaded layers, live protos, anti-tamper behavior, unresolved
items, compile result, equivalence result, and the exact replay command.

# Stop conditions

- If the user only needs logic, stop at trace plus verified pseudocode.
- If a VM remains opaque after bounded dynamic extraction, stop at trace,
  extracted constants/chunks, and a clear unresolved report; do not invent a
  decompilation.
- If the runtime cannot be executed because no compatible Luau interpreter is
  available, report that blocker and provide the harness/config rather than
  silently falling back to standard Lua.

# A. String/Const (Luraph cũ, MoonSec)
1. luaparse (Lua 5.1/5.3). Luau (+=,::,type) → preprocess strip / luau --compile=bytecode / token-level.
2. Tìm string table (lookup + XOR/add).
3. Emulate decoder trong node:vm thuần → constants.json.
4. Replace inline, verify function/do/if/repeat ↔ end/until.

# B. VM-based (Luraph V15, IronBrew, 23-cb)
B0. Neutralize anti-analysis TRƯỚC trace: stub debug.*/os.time/os.clock/loadstring, hook pcall. Opcode=0 sau Ns → anti-debug.
B1. Trace: hook dispatch loop (while + table lookup), log {opcode,operands,regs} → trace.jsonl.
B2. Group theo opcode_id. Không giải 23 callback — thường 5-10 live.
B3. Suy semantics từ effect register (ADD/MOVE/LOADK/JUMP).
B4. Giải hằng số: Python + z3.

# Verification
1. Equivalence: bản gốc + deobf cùng stub globals, so sánh side-effect.
2. luac -p / luau-analyze pass.
3. Trace diff: replay trace.jsonl qua VM decompiled, opcode sequence khớp.

# Stop conditions
- Trace <20 opcode live + file >5k dòng → multi-layer, unpack ngoài trước.
- 2h không suy được semantics → VM table obf, dynamic dump.
- Chỉ cần hiểu logic → dừng ở trace + pseudo-code.

# Appendix: hook dispatch
```js
const patched = src.replace(/(local\s+op\s*=\s*code\[pc\]\s*;?\s*pc\s*=\s*pc\s*\+\s*1)/,"$1;__TRACE(op,pc,R)");
```
- Trace <20 opcode live + file >5k dòng → multi-layer, unpack ngoài trước.
- 2h không suy được semantics → VM table obf, dynamic dump.
- Chỉ cần hiểu logic → dừng ở trace + pseudo-code.

# Appendix
```js
const patched = src.replace(/(local\s+op\s*=\s*code\[pc\]\s*;?\s*pc\s*=\s*pc\s*\+\s*1)/,"$1;__TRACE(op,pc,R)");
```
