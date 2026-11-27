# Sample output

The first section describes the `2.1.321` v3 adaptation. The original script
output below it is preserved as `2.1.258` history. v2/v3 are local adaptation
revisions, not official CLI versions.

## 2.1.321 v3: human input only

2026-11-27: a real CLI connected to an isolated loopback mock, with no online
model call. One live process and SID handled two human inputs. The mock returned
three consecutive Read calls during the first input, then finished; the second
human input produced the fifth request.

| New notes in each request | Human 1 | Read result 1 | Read result 2 | Read result 3 | Human 2 |
|---|---|---|---|---|---|
| v2 kept | 1 | 1 | 1 | 1 | 1 |
| v3 kept | 1 | 0 | 0 | 0 | 1 |
| v3 transient | 1 | 0 | 0 | 0 | 1 |

To repeat this timing check, write note A before the first input and note B
before the second. Use unique tags that appear only in the reminder file; keep
them out of human input, tool output and mock replies. Capture the five outgoing
request bodies as `request-1.json` through `request-5.json`. Confirm the actual
delivery path from those bodies. A custom base URL can select transient; the
original `probe.py` does not select kept for you. If you cannot exercise a path,
report it as untested rather than infer it from the other one.

### Kept: old text in the body is expected

This is an **invented minimal illustration**, not a captured conversation.
It shows the `messages` field of request 2, after the first Read result:

```json
{
  "messages": [
    {"role": "user", "content": "Read the local fixture three times, then reply briefly."},
    {
      "role": "system",
      "content": "This is the user-configured local test reminder: LOCAL_NOTE_A. No action is needed.",
      "clear_at": "next_user_message"
    },
    {
      "role": "assistant",
      "content": [{"type": "tool_use", "id": "toolu_example_1", "name": "Read", "input": {"file_path": "fixture.txt"}}]
    },
    {
      "role": "user",
      "content": [{"type": "tool_result", "tool_use_id": "toolu_example_1", "content": "Local read fixture."}]
    }
  ]
}
```

The original system note remains at index 1, unchanged. The later user carrying
`tool_result` clears it. There is **no new note after that user**. Request 3 and
request 4 preserve the old note too. After the third Read completes, request 5
keeps all that history and ends with this suffix:

```json
[
  {"role": "assistant", "content": "The three reads are complete."},
  {"role": "user", "content": "Second local test input: reply briefly."},
  {
    "role": "system",
    "content": "This is the user-configured local test reminder: LOCAL_NOTE_B. No action is needed.",
    "clear_at": "next_user_message"
  }
]
```

Note B is new; note A is still in its original position earlier in the array.
Do not delete, rewrite or move A to make a raw text count look like zero.
The scope rule is documented in the [official API reference](https://platform.claude.com/docs/en/build-with-claude/mid-conversation-system-messages#turn-scoped-system-messages).

For this controlled kept fixture, run this **read-only** check in the directory
containing the five captured bodies. It counts only matching scoped notes after
the final API user message, then checks that the first note stayed unchanged:

```python
import json
from pathlib import Path

def is_test_note(message):
    return (
        message.get("role") == "system"
        and message.get("clear_at") == "next_user_message"
        and "LOCAL_NOTE_" in json.dumps(message.get("content"))
    )

bodies = [json.loads(Path(f"request-{n}.json").read_text()) for n in range(1, 6)]
counts = []
for body in bodies:
    messages = body["messages"]
    last_user = max(i for i, m in enumerate(messages) if m["role"] == "user")
    counts.append(sum(is_test_note(m) for m in messages[last_user + 1:]))

first = bodies[0]["messages"]
note_index = next(i for i, m in enumerate(first) if is_test_note(m))
assert all(body["messages"][note_index] == first[note_index] for body in bodies)
print(counts)
assert counts == [1, 0, 0, 0, 1], counts
```

Also inspect newly appended local `secondary_reminder_sent` records: the kept
v3 run adds two overall, not five. A raw whole-history search with this A/B
fixture would find 1, 1, 1, 1, 2 tags, because it includes the cleared A note.

### Transient: count the temporary payload

Transient does not preserve the injected payload in later request history.
With the same non-echoed A/B fixture, the outgoing bodies should contain A only
in request 1 and B only in request 5; requests 2–4 contain neither. The kept-only
`role: "system"` counter above is not a transient detector. Check the temporary
`<system-reminder>` payload instead, as in the original probe's marker count.

For either path, verify that the last user message in requests 2–4 actually
contains a `tool_result`, and that requests 1 and 5 follow ordinary human input.
Extra retries or compaction mean the run is no longer this five-request fixture;
inspect those events separately. These checks establish request timing. A mock
does not prove model compliance or measure production token/cache usage.

---

## 2.1.258 historical output

Real output from the two scripts in this directory, against Claude Code
`2.1.258`. Numbers are specific to that build; the shapes are what matter.

### `read_module_graph.py`

```
$ python3 read_module_graph.py ~/.local/share/claude/versions/2.1.258

section_offset           87289856
section_size             128124122
graph_start              87289864
directory_start          215311385
record_stride            52
module_count             1802
modules_with_bytecode    1623

  idx   bytecode len   source len  name
    0          1,880        1,161  /$bunfs/root/chunk-y7x1gsy0.js
    1          2,088        1,050  /$bunfs/root/chunk-mrh5xd2h.js
    2          5,264        2,675  /$bunfs/root/chunk-5367rnad.js
    3            616        1,138  /$bunfs/root/chunk-ffjjtxep.js
    4          1,912        2,492  /$bunfs/root/chunk-4re4df4f.js
    ...
```

**1623 of 1802 modules carry bytecode.** If you pick a function at random and
patch its plaintext source, you have roughly a 90% chance of editing something
that never runs. This is the whole reason the script exists.

The module this project targets:

```
$ python3 read_module_graph.py ~/.local/share/claude/versions/2.1.258 --index 263

  idx   bytecode len   source len  name
  263     15,694,600    5,493,162  /$bunfs/root/chunk-vw215j9f.js
```

`bytecode len` is 15.7 MB, not zero. That is the answer to "is my source patch
going to work" -- and it is the only answer you should trust. Marker distance
is not a test.

It refuses files it does not understand rather than guessing:

```
$ python3 read_module_graph.py /bin/ls
cannot read this binary: no '.bun' section: this is not a Bun standalone executable
$ echo $?
2
```

---

### `probe.py`

Marker counts per outgoing request body. All runs used a loopback mock, a fake
API key and an isolated config directory -- no real model was called.

#### The three runs that matter

```
[original]          plain chat, two turns
   request 1  EPHEM_ALPHA=0
   request 2  EPHEM_ALPHA=0

[original-tool]     one tool call
   request 1  EPHEM_ALPHA=0
   request 2  EPHEM_ALPHA=1      <- fires only after a tool result

[gate-only-run]     gate widened, module directory untouched
   request 1  EPHEM_ALPHA=0
   request 2  EPHEM_ALPHA=0      <- the patch is in the file and does nothing

[gate-source-run]   gate widened + bytecode reference cleared
   request 1  EPHEM_ALPHA=1
   request 2  EPHEM_ALPHA=1      <- plain chat now carries it
```

`gate-only-run` versus `gate-source-run` is the entire finding. Same gate edit,
same binary, same probe. The only difference is 16 zeroed bytes in the module
directory.

#### Content changing inside one live process

File cycled A → B → deleted → whitespace-only → C, five requests, one process:

```
[final-file-lifecycle]
   request 1  ALPHA=1  BETA=0  GAMMA=0
   request 2  ALPHA=0  BETA=1  GAMMA=0
   request 3  ALPHA=0  BETA=0  GAMMA=0     <- file deleted, nothing sent
   request 4  ALPHA=0  BETA=0  GAMMA=0     <- whitespace only, nothing sent
   request 5  ALPHA=0  BETA=0  GAMMA=1     <- UTF-8 content, fine
```

A stale value is never resent. A missing or blank file suppresses the reminder
instead of falling back to the previous one.

#### One user turn, three tool cycles

```
[multi-tool]        five requests from two user inputs
   request 1  ALPHA=1
   request 2  ALPHA=1
   request 3  ALPHA=1
   request 4  ALPHA=1     <- four requests from the first input
   request 5  BETA=1      <- second input, file had been changed
```

**The unit is one model request, not one thing you typed.** Four requests, four
copies. They do not accumulate within a request -- there is at most one new
reminder in any single body -- but you pay for it once per request.

#### Guards still work

```
[disabled]     slot set to "false"          request 1  all zero
[fork-array]   fork-boilerplate shaped input request 1  all zero
```
