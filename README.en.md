# claude-code-ephemeral-reminders

Claude Code has a class of temporary reminder delivered with outgoing requests. This document covers what it is, how to turn it off, and how to feed it dynamic content from a file. **The latest 2.1.321 v3 adaptation sends only on the first request after human input, without adding another note on tool continuations.** The temporary-copy path (transient) and the history-preserving path (kept) store things differently; “never written to history” does not describe both.

Along the way it answers a more general question: **the plaintext JavaScript is right there in your Bun-compiled binary, you replaced some bytes with the same number of bytes, and nothing changed.** Here is why, and what to do about it.

[中文](README.md)

The original investigation used Claude Code `2.1.258`. Except for the versioned updates at the top, the body preserves that build's mechanism, offsets and measurements. Its “one copy per request” result does not describe 2.1.321 v3. This repository does not distribute Claude Code executables.

## 2.1.321 v3: send only on the first request after human input

The November 27, 2026 update targets the **secondary slot configured with `file:`**. Each human input can read the current file and send a note on its first request. Tool-result continuations neither read the file nor add a note. The next human input reads it again. Fixed-text secondary and batching reminders retain their existing conditions.

“Human input” here is a classification of CLI message structure:

| Last non-attachment message | Can the file slot trigger? |
|---|---|
| Ordinary `user`, with text or user attachments such as images | Yes |
| A `user` containing any `tool_result` block, even mixed with text | No; inspect every content block, not just the first |
| Internal metadata (`isMeta`), task delivery (`taskDelivery` is defined), or a compaction summary (`isCompactSummary`) | No |
| A non-`user` message or fork bootstrap message | No |

The shared entry gate still accepts ordinary users and preserves the fork guard. **The file slot has the additional filters above**, shared by transient and kept delivery. Widening the entry gate alone, or changing just one delivery path, is insufficient. Being eligible does not guarantee a note: v3 suppresses missing, blank, non-regular, over-32-KiB or unreadable files.

### Five requests, only two new notes

A real 2.1.321 CLI connected to an isolated local mock service ran this sequence: first human input → three separate Read-result continuations → second human input. These are **new notes per request**. v2/v3 name revisions of this adaptation, not official Claude Code versions.

| Adaptation and actual delivery path | Human 1 | Read result 1 | Read result 2 | Read result 3 | Human 2 |
|---|---|---|---|---|---|
| v2, kept (previous behavior) | 1 | 1 | 1 | 1 | 1 |
| v3, kept | 1 | 0 | 0 | 0 | 1 |
| v3, transient | 1 | 0 | 0 | 0 | 1 |

**This test establishes CLI request construction; it called no online model.** It is separate from the November 22 subscription-path and model-response tests preserved below.

Kept delivery resends the first note verbatim in its original position as `role: "system"` with `clear_at: "next_user_message"`. Although a tool result was not typed by a person, it is a later `role: "user"` in the API and clears the old note; v3 adds no replacement after it. **Finding the old text in a later request proves neither a new note nor continued model visibility.** Leave that history intact. [Official turn-scoped system message rules](https://platform.claude.com/docs/en/build-with-claude/mid-conversation-system-messages#turn-scoped-system-messages)

To reproduce, keep one CLI process and SID alive. Have the mock return three Read calls in succession and then finish the first input; send the second human input afterwards. Establish whether each run actually exercises kept or transient: one custom-`ANTHROPIC_BASE_URL` run does not establish both. Inspect the final user message and any new note following it in each outgoing request, then compare newly appended local `secondary_reminder_sent` records. Kept should add only two records overall, preserving the first note's text and history position. See the [2.1.321 examples](examples/sample-output.md#21321-v3-human-input-only) for request shapes and counting.

## 2.1.321 follow-up: where did the reminder go in ordinary chat?

**The following preserves the November 22, 2026 v1/v2 history.**

Tested on November 22, 2026, using Fable 5.2 through a first-party Claude Code subscription. **Widening the trigger from tool results to ordinary user messages is only half the change.** A local mock with a custom `ANTHROPIC_BASE_URL` exercised the temporary-copy path (transient). The subscription requests took a different path (kept), where the CLI renders a stored record into an official turn-scoped system message. Test each path separately.

| Case on the same client | Outgoing request | Could the model use the note? |
|---|---|---|
| Original tutorial edits, ordinary chat | JSONL contained the text and `clearAt`. The beta header was present, but the note was missing from the message array. Enabling and disabling the local attachment allowlist gave the same result. | It returned the order number from the user message and reported the random menu label on the note as missing. |
| Same edits, after an actual read-only tool call | The tool result was followed by a `role: "system"` message containing the note and `clear_at: "next_user_message"`. | It returned the random label. On the next user turn it could not recover a second random pickup code that the reply had never disclosed. |
| Fix ordering for newly created notes, then resume the old test conversation | The new note followed its user message and was resent unchanged in the same position on the next turn. Previously missing notes stayed out of the request. | Ordinary chat passed the same current-turn and next-turn checks. |

**The failure was in message ordering.** The modified generator accepted ordinary user input. The request builder still sorted attachments around tool results, moving the new record ahead of its owning user message. Processing that user message then cleared the pending reminder. The tested fix versioned newly created scoped secondary records locally. During sorting, only tagged records were placed after their owning ordinary user message. Tool results, other attachments and untagged records from previous sessions kept their original ordering.

With the Messages API, append e.g. `{"role":"system","content":"Answer this turn in one sentence.","clear_at":"next_user_message"}` after the user message and send the `mid-conversation-system-clear-at-2026-08-21` beta header. Resend that message verbatim in its original history position. The server stops rendering it once a later user message exists. A tool result counts as a user message too. For a visibility test, put two random values in the note, ask for the first on the current turn, and ask for the second on the next turn so the answer cannot be copied from the previous reply. [Official turn-scoped system message documentation](https://platform.claude.com/docs/en/build-with-claude/mid-conversation-system-messages#turn-scoped-system-messages)

---

## Contents

- [2.1.321 v3: human input only](#21321-v3-send-only-on-the-first-request-after-human-input)
- [2.1.321 v1/v2: ordinary-chat ordering fix](#21321-follow-up-where-did-the-reminder-go-in-ordinary-chat)
- [The short version](#the-short-version)
- [What this mechanism is](#what-this-mechanism-is)
- [Turning it off without touching the binary](#turning-it-off-without-touching-the-binary)
- [Risks and boundaries](#risks-and-boundaries)
- [The first trap: right location, no effect](#the-first-trap-right-location-no-effect)
- [Bun's module graph: why the source edit does nothing](#buns-module-graph-why-the-source-edit-does-nothing)
- [The three edits](#the-three-edits)
- [How to verify: capture the request body](#how-to-verify-capture-the-request-body)
- [Measured results](#measured-results)
- [Limits and known issues](#limits-and-known-issues)
- [How this investigation went](#how-this-investigation-went)

---

## The short version

If you take one thing away, take this:

> A Bun standalone executable can carry **both** a module's source text and its precompiled bytecode.
> The runtime uses the bytecode. The plaintext JavaScript you found in the file is real, is correct,
> and **does not run**. Editing it produces no error, no crash, and no effect.
>
> The fix is not to edit bytecode instructions. It is to **zero out that module's bytecode reference
> in the module directory**, so the loader cannot find bytecode and falls back to parsing the source
> in the same record. **Sixteen bytes, all zero.**

On the build we examined, **1623 of 1802 modules carry bytecode**. Picking a function at random and patching its source has roughly a 90% chance of editing text that never executes. That is the default case, not an edge case.

The rest of this document is how we got there, and one concrete thing to do with it.

---

## What this mechanism is

**This section describes the 2.1.258 transient path.** Before each API call, Claude Code decides whether to **temporarily** add a reminder to the request. The way it does this is unusual:

1. Look at the last non-attachment message in the real history. Is it a **user message containing a `tool_result`**? If not, do nothing.
2. If it is, **copy the entire history**, splice an attachment in after that message, and call the API with the **copy**. The model receives text wrapped in `<system-reminder>`.
3. The real history (memory and disk) only gets an accounting entry appended, which renders as empty.
4. The copy is discarded. Next turn, copy the real history again and splice again.

This is not the same thing as hook injection. A hook's `additionalContext` becomes a real attachment that **stays in the history** and rides along on every subsequent turn. What this mechanism produces **has never been in the real history** — it exists only inside that one request.

### Two usable slots

| Attachment type | Environment variable | Default text |
|---|---|---|
| `batching_reminder` | `CLAUDE_CODE_TOASTY_THIMBLE` | yes (specific models only) |
| `secondary_reminder` | `CLAUDE_CODE_GENTLE_PARASOL` | **none** |

The second slot has no default text at all, so in a stock install it **never appears**. That is not a bug, it is the design — and it is also why it is the cleanest one to repurpose.

Resolution order is env → client data → per-model default text.

### The distinction people get wrong: the record is not the payload

| | Name | Where | In the model's context? |
|---|---|---|---|
| Record | `*_reminder_**sent**` | **written to JSONL, with the original text** | **No** (the renderer returns empty) |
| Payload | `*_reminder` | only in that one request copy | **Yes** |

**"I can grep this sentence out of the JSONL" does not prove "it is in anyone's context."** Do not use `*_sent` entries to compute context cost or to decide whether a model is hallucinating.

In the 2.1.258 temporary-copy path tested here, a `*_sent` entry corresponds to a splice. For later versions, check the outgoing request on the target connection, as in the 2.1.321 comparison above.

### Three limitations in the stock behaviour

1. **It only fires after a tool result.** Plain chat — where the last message is ordinary user text — never triggers it.
2. **The content is fixed at process start.** The value is read from the environment; changing the environment afterwards does nothing.
3. **It is latched per session.** The first resolved value for a given session and model is the only one that will ever be used.

To use this as a per-turn refreshable channel, all three have to go. The edits below address #1 and #2/#3.

---

## Turning it off without touching the binary

If all you want is for it to **stop appearing**, you do not need to modify anything. Set three environment variables to the string `false`:

```bash
CLAUDE_CODE_TOASTY_THIMBLE=false
CLAUDE_CODE_GENTLE_PARASOL=false
CLAUDE_CODE_SILENT_TURN_REMINDER=false
```

(The third one travels a different code path and is not part of the splice mechanism described here, but you usually want it off at the same time.)

⚠️ **The value must be the string `false`.** An empty string or whitespace is treated as "not set" and falls back to the default text — which means it is not off. We got caught by this twice.

These are official environment variables. No file is modified. **If clean context is all you wanted, you can stop reading here.**

### Turning it off does not save your prompt cache

There is an intuition that disabling injections reduces cache invalidation. In the original 2.1.258 investigation, we ran a same-starting-point A/B (identical prompt, six identical tool calls, alternating on and off):

| | Off | On |
|---|---|---|
| Uncached `input_tokens` per turn | 2 | 38 – 70 (the reminder itself, depending on length) |
| `cache_read` progression | previous read + previous create | **identical, nothing dropped** |
| `cache_creation` | new assistant + tool_result only | identical |

The reminder is spliced in **after** the cache breakpoint. It costs its own few dozen tokens and does not touch the prefix.

**So "disable it to save cache" is not true. Disable it to reduce noise.** The flip side matters too: if you repurpose the slot, you pay a few dozen tokens per request but you **do not** invalidate your cached prefix.

---

## Risks and boundaries

**Everything below this point involves modifying the Claude Code executable. Read this section first.**

Section 3 of Anthropic's [Consumer Terms](https://www.anthropic.com/legal/consumer-terms) lists prohibited actions, including:

> "To decompile, reverse engineer, disassemble, or otherwise reduce our Services to human-readable form, except when these restrictions are prohibited by applicable law."

**Our reading** is that this targets *reducing* the Services to human-readable form, and this binary's JavaScript is already plaintext — there is no reducing involved. Nothing here decompiles or disassembles anything; it is reading a structure, comparing bytes, and replacing them with the same number of bytes.

**But that is our reading, not legal advice.** Terms change; the text above is what was published as of September 2026. The link is right there — read it and decide for yourself.

### Technically, where these edits stand

- **No signature checks, no authentication logic**
- **No billing, no usage limits bypassed**
- **No model changes, no tools removed**
- **No bytecode instructions modified** — only one *reference* to bytecode is cleared
- ⚠️ **But it does change what gets sent to the server**

That last point needs saying plainly. Our other repository ([strip-injections](https://github.com/lllq-123/claude-code-strip-injections)) can honestly claim it does not alter anything sent to the server, because those edits disable local splicing. **This repository cannot make that claim**: its entire purpose is to make each request carry one additional `<system-reminder>` that you wrote.

The content is your own text, going into your own session. But the request body does change, and you should know that.

### Non-negotiables in practice

- **Keep a backup.** `cp -p` with a timestamp before you touch anything.
- **Same length, always.** Changing the file size breaks ELF segment offsets and every absolute reference inside; the binary simply will not start.
- **Edit a copy, then swap atomically.** Linux refuses writes to a running executable (`ETXTBSY`), and you may have dozens of processes holding it open.
- **Compare the original bytes before writing.** Equal length only guarantees the size is unchanged; comparing the original bytes is what guarantees you are writing at the right **place**.
- **Every upgrade, downgrade or reinstall invalidates all of it.** Minified names and offsets change with every version.
- **If you do not understand it, do not touch it.**

### Searching a 200 MB file safely

Three rules, each learned the hard way:

1. **Never read the whole thing into memory.** No `readFileSync`, no `open().read()`, no `cat`.
2. **Check that your `grep` is the one you think it is.** Some environments alias `grep` to a different implementation that behaves badly on large streams from stdin. Use `command grep` or `/usr/bin/grep`.
3. **`| head -N` is not protection.** It truncates output; it does not stop the upstream process from having already consumed the memory.

The recommended approach is chunked streaming in Python — a 4 MB chunk plus overlap scans 200 MB in well under a second. Full code and more detail are in [strip-injections](https://github.com/lllq-123/claude-code-strip-injections#how-to-search-this-file-safely); no need to repeat it here.

---

## The first trap: right location, no effect

This section is the reason this repository exists.

The entry point of the splice logic (minified to `SBn` in this build) contains a gate:

```js
let y=p>=0?e[p]:void 0;if(!yBn(y)||htt(y))return o;
```

`yBn` is the "last message must be a user message containing a tool_result" test:

```js
function yBn(e){
  return e?.type==="user"
    && Array.isArray(e.message.content)
    && e.message.content.some((n)=>n.type==="tool_result")
}
```

In plain chat the last message is ordinary user text, the test fails, the function returns immediately, and nothing is spliced.

**That reasoning is entirely correct.** So we widened the gate to "any user message will do", replaced the bytes at equal length, and ran a multi-turn plain-chat session —

**Zero reminders. Identical to stock.**

### Two pieces of evidence that sent us the wrong way

**One: we used the wrong bytecode test.**

The file contains `// @bun @bytecode` markers. The reasoning at the time was: "the next marker after our target function is 1.68 million bytes away, far beyond the 'a few hundred bytes means same module' heuristic, so this region is not bytecode and the source edit should be live."

**That does not follow.** Those are **module header** markers — the next one you encounter is the *beginning of a different module*. The distance carries no information about the module you are currently in.

**Two: we ran a destructive experiment that proved nothing.**

To test whether the source was live, we corrupted the target function into a syntax error (`function bBn(e,n,r}{`). The binary started and responded normally, and we concluded "broken code still runs, so this code is not executing."

**The experiment was invalid.** It was run on plain chat — and plain chat **returns at the earlier gate** and never reaches that function. It did not crash because it was never called.

To make that experiment meaningful you have to corrupt something **that is guaranteed to execute on the path you are testing**, and run a scenario that actually reaches it.

One wrong heuristic and one invalid experiment, pointing in opposite directions. That is how you lose an afternoon.

**The lesson: when "I edited the right place" and "nothing changed" are both true, suspect the execution path before you suspect your location.**

---

## Bun's module graph: why the source edit does nothing

Claude Code is a [Bun](https://bun.sh) standalone executable. Bun packs every JS module into a custom ELF section with a directory table. The structure is defined in Bun's [`StandaloneModuleGraph`](https://github.com/oven-sh/bun/blob/main/src/standalone_graph/StandaloneModuleGraph.rs) (`CompiledModuleGraphFile` / `Offsets`).

The key fact is stated plainly in the [Bun documentation](https://bun.com/docs/bundler/bytecode):

> **A single executable can contain both source code and precompiled bytecode.**

When bytecode is present the loader uses it, and the source is retained for other purposes (stack traces, `Function.prototype.toString`, and so on). **Editing the source edits a copy that will not be executed.**

### Reading the table

```
ELF section ".bun"  ->  section start
graph start = section start + 8      # the first 8 bytes are a length header
each module record is a fixed size (52 bytes in this build)
```

Each record holds several `(offset, length)` pairs pointing at that module's **source**, **bytecode**, and **module_info**.

⚠️ **The offsets stored in a record are relative to the graph start, not absolute file offsets.**

```
absolute file offset = graph start + stored relative offset
```

Get this wrong and the bytes you pack will not match what is in the file — at which point your "compare the original bytes" check will stop you, which is exactly what it is for.

The target module in this build:

| Field | Value |
|---|---|
| `.bun` section start | 87,289,856 |
| **graph start** | **87,289,864** |
| module index | 263 |
| module name | `/$bunfs/root/chunk-vw215j9f.js` |
| record address | 215,325,061 |
| record stride | 52 |
| source | offset 181,114,226, length 5,493,162 |
| **bytecode** | offset 111,960,064, length **15,694,600** |
| module_info | offset 127,654,664, length 41,038 |

`bytecode_length` is 15.7 MB — **not zero. That is the correct test.** Whether a module uses bytecode is answered by its record, not by marker distance.

`examples/read_module_graph.py` is a read-only parser that prints this table and writes nothing. It locates the directory by structural self-validation — find a `/$bunfs/` name string, search for a record that points at it, and accept only if a chain of consecutive records all resolve to valid names — so the stride and module count are **probed rather than hardcoded**. When it cannot understand a file it exits with an error instead of printing confident garbage:

```
$ python3 read_module_graph.py /bin/ls
cannot read this binary: no '.bun' section: this is not a Bun standalone executable
```

On 2.1.258 it reports **1802 modules, 1623 of them carrying bytecode.**

### The fix: zero sixteen bytes

Within a record, `bytecode_offset / bytecode_length / module_info_offset / module_info_length` are four consecutive little-endian u32s (at `record + 24` in this build, 16 bytes total). **Write all of them as zero** and the loader finds no bytecode, falling back to parsing the source in the same record.

```python
# 16 bytes at record + 24
old = struct.pack('<4I',
                  bytecode_offset  - GRAPH_START,   # relative
                  bytecode_length,
                  module_info_offset - GRAPH_START,
                  module_info_length)
new = bytes(16)
```

With that done, the equal-length gate edit from earlier **takes effect immediately** and plain chat starts carrying the reminder.

Three things to be clear about:

- **Not one byte of bytecode was modified.** All 15.7 MB of it is still sitting in the file; nothing references it any more. The file size is unchanged.
- **The cost is that the entire module** (5.49 MB of source in this build) **now goes through the parser.** Startup cost for that module goes up. We did not measure this separately.
- **This is a module-level switch, not a function-level one.** You are turning off bytecode for a whole module to change one function.

---

## The three edits

The first two are the functional change. The third is what makes them run.

### 1. Widen the gate (51-byte region, 43 bytes changed)

```js
// original (51 bytes)
let y=p>=0?e[p]:void 0;if(!yBn(y)||htt(y))return o;

// new (47 bytes + 4 spaces of padding)
let y=e[p];if(y?.type!="user"||htt(y))return o;
```

`e[p]` yields `undefined` when `p` is -1 and `y?.type` short-circuits safely, so dropping the ternary is sound — and it frees exactly the space the new test needs.

**`htt(y)` is preserved.** That is the fork-boilerplate guard; removing it causes spurious injection in fork scenarios.

### 2. Make the content changeable (397-byte region, 329 bytes changed)

The original function (`bBn` here) resolves the configuration once, stores it in a latch, and from then on returns that first value for the rest of the session. That is where "fixed at process start" comes from.

The new semantics: **the latch still holds the configuration, but if the configured text starts with `file:`, treat the rest as a path and re-read it before every return.**

```js
let t = y.text;
try {
  return t.startsWith("file:")
    ? ONn(t.slice(5).replaceAll("{sid}", n.id), "utf8").trim() || null
    : t;
} catch { return null }
```

Points worth noting:

- `ONn` is an **fs binding that already exists inside that module**. In an equal-length patch you cannot `require('fs')` — too long, and it may not be in scope. **Reusing an import the module already has is the key technique**; look for one nearby before you plan the edit.
- `{sid}` is replaced with the conversation id, so each session can have its own file.
- `.trim() || null` — an empty or whitespace-only file **suppresses the reminder** rather than sending an empty string.
- The `try/catch` absorbs a missing file, a permissions error, a decoding failure: **any exception returns null (no injection) and nothing is thrown at the caller.**
- The existing model gate, null-means-stop behaviour and fork guard are all preserved.
- **We removed one diagnostic event call from the original function to fit in the same number of bytes.** That is a real, deliberate loss of functionality, not a free lunch.

Literal mode (text that does not start with `file:`) behaves exactly as stock: latched on first use. That property can be checked in plain Node without running the CLI at all — extract the function, stub its three helpers, and assert that a changed source value is *not* reflected while a null source *does* stop it.

### 3. Zero the sixteen bytes in the module directory

Covered above. **Without this step, edits 1 and 2 do nothing at all.**

### Totals

| Region | Address | Span | Bytes actually changed |
|---|---|---|---|
| gate | 184,923,841 | 51 | 43 |
| resolver | 184,922,787 | 397 | 329 |
| module directory | 215,325,085 | 16 | 12 |
| | | **464** | **384** |

File size before and after: 215,473,560. Not one byte different.

**Again: these offsets belong to 2.1.258 only.** A different version requires re-parsing the module table and re-locating the functions by structural anchors — function body signatures, string literals, object property names. Those are stable across versions; minified names are not.

### What using it looks like

```bash
CLAUDE_CODE_GENTLE_PARASOL='file:/absolute/path/reminders/{sid}.txt'
```

With this 2.1.258 adaptation, whatever you write into that file is what the next request carries. No process restart needed. The 2.1.321 v3 file slot instead waits for the next human input to read it again; tool continuations do not read it.

Write to it **atomically** (temp file → `fsync` → `os.replace`), or you risk reading a half-written file. You should also impose your own size limit: this patch performs no length check and will read whatever you put there.

---

## How to verify: capture the request body

In the strip-injections write-up we said the only workable observation point is to ask the session what it saw. **That is not the only one, and it is not the best one.**

The better approach: **run an HTTP server on loopback, point `ANTHROPIC_BASE_URL` at it, and read the request bodies yourself.**

```python
env = {
  'ANTHROPIC_BASE_URL': f'http://127.0.0.1:{port}',
  'ANTHROPIC_API_KEY': 'local-fixture-key',
  'CLAUDE_CONFIG_DIR': str(isolated_dir),
  ...
}
cmd = [binary, '-p', '--safe-mode', '--bare',
       '--setting-sources', '', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}',
       '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
       '--session-id', sid]
```

What each part buys you:

- `ANTHROPIC_BASE_URL` on loopback with a fake key → **no real model is called and nothing is billed**
- `--safe-mode --bare --setting-sources ''` → none of your settings, hooks or skills load; you are testing the binary rather than your configuration
- `CLAUDE_CONFIG_DIR` in a temp directory → your real session history stays clean
- `--input-format stream-json` → one live process can take several turns, which is required to test whether content can change mid-session
- The mock only needs to return a minimal SSE response; return a `tool_use` block when you want to exercise the tool path

Then count your marker in each captured body. [examples/probe.py](examples/probe.py) is the complete original 2.1.258 transient experiment. Its whole-history marker counts are not a verdict for 2.1.321 kept: old notes are resent in place, so count new notes as described above. The script also provides no kept-path selector; record any path you cannot exercise in your environment as untested.

**Why this beats asking the model:** the model may have seen it and not mentioned it (a false negative), or been influenced by something else. The request body is the fact.

### Write your marker as a sentence

Text you put in the slot should be a **self-explanatory complete sentence**. A bare token (`ZZPROBE-7f3a`) has no source and belongs to no file the model read, so the model is right to treat it as a prompt injection — we have watched one stop and ask the user whether to continue.

`This is the user-configured local test reminder: EPHEM_ALPHA. No action is needed.` runs clean.

---

## Measured results

**These are results for the original 2.1.258 adaptation.** All runs used a loopback mock, a fake key and an isolated config directory. **No real model was called.** See the five-request table at the top for 2.1.321 v3 timing.

| Scenario | Reminders per request |
|---|---|
| Stock, plain chat, two turns | 0, 0 |
| Stock, one tool call | request 1: 0, request 2: 1 |
| **Gate widened only** (directory untouched) | plain chat **0, 0** ← the trap |
| **Gate widened + bytecode reference cleared** | plain chat **1, 1** |
| Fork boilerplate input | 0 (guard still works) |
| Slot set to `false` | 0 |

Content lifecycle in a single live process — file cycled A → B → deleted → whitespace-only → C:

```
request 1: [A=1, B=0, C=0]
request 2: [A=0, B=1, C=0]
request 3: [A=0, B=0, C=0]   <- file deleted, nothing sent
request 4: [A=0, B=0, C=0]   <- whitespace only, nothing sent
request 5: [A=0, B=0, C=1]   <- UTF-8 content, fine
```

**A stale value is never resent.** Three accounting entries were written (for the three requests that actually carried something), and the payload itself **did not appear in the JSONL** — which is the direct evidence for "it does not enter the history".

One user input followed by three tool cycles: **four model requests, each carrying one copy**; the next input, with the file changed, carried only the new one.

### In 2.1.258, the unit is one model request

Not one thing you typed, and not one tool. The request triggered by your input and the continuation request after each tool result **each carry one copy**. Parallel tools that return together and trigger a single continuation produce a single copy.

It does **not** accumulate — at most one new reminder in any single body — but you pay its tokens once per request.

This historical result does not apply to the 2.1.321 v3 file slot: the same human input and three tool continuations now add **1, 0, 0, 0** notes.

---

## Limits and known issues

**This is not a security boundary.** The injected text is a prompt, not an enforced constraint. Do not use it for access control.

**"Ephemeral" means it leaves subsequent model context, not that it is erased from disk.** Accounting entries are still written to JSONL with the original text. In 2.1.258 transient delivery, they render as empty. In 2.1.321 kept delivery, they reconstruct a scoped system message that clears when a later user message appears. If your threat model requires nothing on local disk, this is not that.

**The performance impact of module-level fallback was not measured.** A 5.49 MB module moving from bytecode to source parsing costs startup time; we did not quantify it. Later, on 2.1.280, we applied the same fallback to a different module (the one holding the system prompt, about 4.0 MB of source) and measured it: time from launch to the first request went up by about 0.2 s (0.37 → 0.58 s); `--version` was unaffected. This repository's module is still not measured on its own, but that gives the order of magnitude. Method and numbers: [claude-code-strip-injections](https://github.com/lllq-123/claude-code-strip-injections/blob/main/README.en.md).

**Every version change invalidates all of this.** The minified names (`SBn`, `bBn`, `yBn`, `htt`, `ONn`) and every offset belong to 2.1.258 and are included only to make the explanation concrete. Locate things by structural anchors instead.

**The module index changes too.** Do not copy 263 — find it with `read_module_graph.py`.

**A diagnostic event was removed.** To fit the same byte count, one diagnostic call inside the resolver is gone. If you depend on that data, this approach is not for you.

**There is no size limit.** The patch reads whatever file you point it at, at whatever size. Add your own cap for anything beyond experimentation.

**Refusal continuation takes a different path.** Retries that use partial-response continuation do not go through the splice logic described here and behave as stock.

---

## How this investigation went

Worth recording: **the contents of this repository were produced by two AI agents in sequence**, each stuck in a different place.

The first pass (Claude) mapped the whole splice mechanism, both env slots, and the exact gate that decides whether plain chat triggers — all correct. Then the edit **did nothing**, and it talked itself out of the right explanation using a bogus distance heuristic ("the next bytecode marker is far away, so this is not bytecode") plus an invalid destructive experiment (corrupting code on a path that scenario never reached). Two pieces of evidence pointing opposite directions, and a dead end.

The second pass (Codex) did not keep guessing about bytecode. It went and read Bun's module table in the ELF — and one table answered the question outright: `bytecode_length` = 15,694,600, not zero. Clear the reference, fall back to source, working on the first try.

The difference was not cleverness. One was **inferring from a heuristic**; the other **read the authoritative data structure**. When your inference and your observations disagree, go find the structure that answers the question directly.

---

## Related

Related projects from the same author:

- [codex-ephemeral-context](https://github.com/lllq-123/codex-ephemeral-context) — **ephemeral context for Codex app-server**: a per-turn developer tail that stays out of subsequent history, with pinned source patches and an offline probe; a separate implementation from this project
- [claude-code-strip-injections](https://github.com/lllq-123/claude-code-strip-injections) — disabling unwanted context injections, and the general method for equal-length byte patches
- [claude-code-turn-anchor](https://github.com/lllq-123/claude-code-turn-anchor) — a periodic anchor **without touching the binary** (hook + append-only). If the edits here are too heavy for you, start there
- [claude-code-cache-keepalive](https://github.com/lllq-123/claude-code-cache-keepalive) — stable prefixes and TTL keepalive for the prompt cache

## License

MIT
