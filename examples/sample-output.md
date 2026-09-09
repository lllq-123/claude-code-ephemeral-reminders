# Sample output

Real output from the two scripts in this directory, against Claude Code
`2.1.258`. Numbers are specific to that build; the shapes are what matter.

---

## `read_module_graph.py`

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

## `probe.py`

Marker counts per outgoing request body. All runs used a loopback mock, a fake
API key and an isolated config directory -- no real model was called.

### The three runs that matter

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

### Content changing inside one live process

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

### One user turn, three tool cycles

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

### Guards still work

```
[disabled]     slot set to "false"          request 1  all zero
[fork-array]   fork-boilerplate shaped input request 1  all zero
```
