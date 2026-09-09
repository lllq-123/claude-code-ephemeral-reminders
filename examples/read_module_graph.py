#!/usr/bin/env python3
"""Read the Bun standalone module graph out of a Bun-compiled executable.

READ ONLY. This script opens the binary in 'rb' and never writes to it.

Why you want this: a Bun standalone executable can carry BOTH the source text
and the precompiled bytecode of the same module. When bytecode is present the
runtime uses it, and any edit you make to the plaintext JavaScript is silently
ignored -- no error, no crash, no effect. The only reliable way to know whether
a module is affected is to read its record in the module directory and look at
`bytecode_length`.

The `// @bun @bytecode` marker is a MODULE HEADER marker. The distance from
your function to the next marker tells you nothing about the module you are in.
Do not use it as a test.

Layout (verified against Claude Code 2.1.258; derived structurally, not from
a spec, so treat the field order as version-specific):

    ELF section ".bun"
        +0   u64   graph byte count
        +8         graph start  <-- all record offsets are relative to HERE
        ...        module payloads (source, bytecode, module_info, names)
        ...        module directory: N fixed-size records
        ...        trailer, ending with "---- Bun! ----\\n"

    record (52 bytes on 2.1.258):
        +0   u32  name_offset          +4   u32  name_length
        +8   u32  source_offset        +12  u32  source_length
        +16  u32  sourcemap_offset     +20  u32  sourcemap_length
        +24  u32  bytecode_offset      +28  u32  bytecode_length
        +32  u32  module_info_offset   +36  u32  module_info_length
        +40  u32  (aux offset)         +44  u32  (aux length)
        +48  u32  flags/loader

Record size and field order are NOT guaranteed across Bun versions. This script
finds the directory by structural self-validation -- it locates a "/$bunfs/"
name string, searches for a record pointing at it, then probes the stride by
requiring a chain of consecutive records that all resolve to valid names. It is
designed to fail with "cannot read this binary" rather than print confident
garbage.

Upstream reference:
https://github.com/oven-sh/bun/blob/main/src/standalone_graph/StandaloneModuleGraph.rs

Usage:
    python3 read_module_graph.py /path/to/binary
    python3 read_module_graph.py /path/to/binary --grep chunk-vw
    python3 read_module_graph.py /path/to/binary --index 263
    python3 read_module_graph.py /path/to/binary --with-bytecode
    python3 read_module_graph.py /path/to/binary --json
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from dataclasses import dataclass, asdict

NAME_PREFIX = b"/$bunfs/"
MAX_NAME = 512
MIN_STRIDE = 40          # we need fields up to module_info_length (+36..+39)
STRIDES = range(MIN_STRIDE, 129, 4)
CHAIN = 8                # consecutive valid records required to accept a stride
TAIL_SCAN = 8 << 20      # only the tail of the .bun section is searched
MAX_ANCHORS = 512        # give up after this many candidate name strings


class Unreadable(RuntimeError):
    """The file does not look like something this script can parse."""


@dataclass
class Module:
    index: int
    name: str
    source_offset: int
    source_length: int
    bytecode_offset: int
    bytecode_length: int
    module_info_offset: int
    module_info_length: int
    record: int

    @property
    def uses_bytecode(self) -> bool:
        return self.bytecode_length > 0


def find_bun_section(f) -> tuple[int, int]:
    """Return (offset, size) of the ELF section named '.bun'."""
    f.seek(0)
    ehdr = f.read(64)
    if ehdr[:4] != b"\x7fELF":
        raise Unreadable("not an ELF file (Mach-O / PE are not handled here)")
    if ehdr[4] != 2:
        raise Unreadable("only 64-bit ELF is handled here")
    (e_shoff,) = struct.unpack_from("<Q", ehdr, 0x28)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", ehdr, 0x3A)
    if not e_shoff or not e_shnum:
        raise Unreadable("no section headers; the binary may be stripped")

    f.seek(e_shoff)
    sh = f.read(e_shentsize * e_shnum)
    str_off, str_size = struct.unpack_from("<QQ", sh, e_shstrndx * e_shentsize + 0x18)
    f.seek(str_off)
    shstr = f.read(str_size)

    for i in range(e_shnum):
        base = i * e_shentsize
        (name_idx,) = struct.unpack_from("<I", sh, base)
        if shstr[name_idx:shstr.index(b"\0", name_idx)] == b".bun":
            off, size = struct.unpack_from("<QQ", sh, base + 0x18)
            return off, size
    raise Unreadable("no '.bun' section: this is not a Bun standalone executable")


class Graph:
    def __init__(self, f, sec_off: int, sec_size: int):
        self.f = f
        self.sec_off = sec_off
        self.sec_end = sec_off + sec_size
        self.graph = sec_off + 8
        f.seek(sec_off)
        (self.declared,) = struct.unpack("<Q", f.read(8))
        self._buf = b""
        self._base = 0

    # ---- name resolution -------------------------------------------------

    def _read(self, addr: int, size: int) -> bytes:
        """Read from the cached tail buffer when possible, else seek."""
        i = addr - self._base
        if 0 <= i and i + size <= len(self._buf):
            return self._buf[i:i + size]
        self.f.seek(addr)
        return self.f.read(size)

    def _name_of_record(self, rec: bytes) -> bytes | None:
        if len(rec) < 8:
            return None
        n_off, n_len = struct.unpack_from("<II", rec, 0)
        if not 0 < n_len <= MAX_NAME:
            return None
        addr = self.graph + n_off
        if not self.sec_off <= addr <= self.sec_end - n_len:
            return None
        name = self._read(addr, n_len)
        return name if name.startswith(NAME_PREFIX) else None

    def _record_at(self, addr: int, stride: int) -> bytes | None:
        if addr < self.sec_off or addr + stride > self.sec_end:
            return None
        rec = self._read(addr, stride)
        return rec if len(rec) == stride else None

    def _valid(self, addr: int, stride: int) -> bool:
        rec = self._record_at(addr, stride)
        return rec is not None and self._name_of_record(rec) is not None

    def _chain(self, addr: int, stride: int, n: int) -> bool:
        return all(self._valid(addr + k * stride, stride) for k in range(n))

    # ---- directory location ---------------------------------------------

    def locate_directory(self) -> tuple[int, int, int]:
        """Return (directory_start, record_stride, module_count).

        Strategy: find a '/$bunfs/' string in the tail, compute the graph-relative
        offset that a record would store to point at it, search for those 4 bytes,
        and accept the hit only if a chain of CHAIN consecutive records all resolve
        to valid names at some stride.

        We scan backwards from the end of the section. Module *payloads* contain
        thousands of `import"/$bunfs/root/chunk-....js"` statements that look like
        name strings but nothing points at them; the real name table sits next to
        the directory at the very end, so searching from the back hits it first.
        """
        span = min(TAIL_SCAN, self.sec_end - self.sec_off)
        self._base = self.sec_end - span
        self.f.seek(self._base)
        self._buf = self.f.read(span)
        buf, base = self._buf, self._base

        cursor = len(buf)
        for _ in range(MAX_ANCHORS):
            i = buf.rfind(NAME_PREFIX, 0, cursor)
            if i < 0:
                break
            cursor = i
            rel = (base + i) - self.graph
            if rel < 0 or rel > 0xFFFFFFFF:
                continue
            needle = struct.pack("<I", rel)

            probe = 0
            while True:
                j = buf.find(needle, probe)
                if j < 0:
                    break
                probe = j + 1
                for stride in STRIDES:
                    if self._chain(base + j, stride, CHAIN):
                        return self._expand(base + j, stride)

        raise Unreadable(
            f"no module directory found in the last {span} bytes of the .bun section"
        )

    def _expand(self, anchor: int, stride: int) -> tuple[int, int, int]:
        start = anchor
        while self._valid(start - stride, stride):
            start -= stride
        end = anchor
        while self._valid(end + stride, stride):
            end += stride
        return start, stride, (end - start) // stride + 1

    # ---- iteration -------------------------------------------------------

    def modules(self, start: int, stride: int, count: int):
        for i in range(count):
            addr = start + i * stride
            rec = self._record_at(addr, stride)
            if rec is None or self._name_of_record(rec) is None:
                continue
            v = struct.unpack_from("<10I", rec, 0)
            yield Module(
                index=i,
                name=self._name_of_record(rec).decode("utf-8", "replace"),
                source_offset=self.graph + v[2] if v[3] else 0,
                source_length=v[3],
                bytecode_offset=self.graph + v[6] if v[7] else 0,
                bytecode_length=v[7],
                module_info_offset=self.graph + v[8] if v[9] else 0,
                module_info_length=v[9],
                record=addr,
            )


def main() -> int:
    ap = argparse.ArgumentParser(description="Read a Bun standalone module graph (read only).")
    ap.add_argument("binary")
    ap.add_argument("--grep", help="only modules whose name contains this substring")
    ap.add_argument("--index", type=int, help="only this module index")
    ap.add_argument("--with-bytecode", action="store_true",
                    help="only modules that carry precompiled bytecode")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    with open(args.binary, "rb") as f:
        try:
            sec_off, sec_size = find_bun_section(f)
            g = Graph(f, sec_off, sec_size)
            start, stride, count = g.locate_directory()
        except Unreadable as exc:
            print(f"cannot read this binary: {exc}", file=sys.stderr)
            return 2
        mods = list(g.modules(start, stride, count))

    picked = mods
    if args.index is not None:
        picked = [m for m in picked if m.index == args.index]
    if args.grep:
        picked = [m for m in picked if args.grep in m.name]
    if args.with_bytecode:
        picked = [m for m in picked if m.uses_bytecode]

    header = {
        "section_offset": sec_off,
        "section_size": sec_size,
        "graph_start": sec_off + 8,
        "directory_start": start,
        "record_stride": stride,
        "module_count": count,
        "modules_with_bytecode": sum(m.uses_bytecode for m in mods),
    }

    if args.json:
        print(json.dumps({"graph": header, "modules": [asdict(m) for m in picked]}, indent=2))
        return 0

    for k, v in header.items():
        print(f"{k:24} {v}")
    print()
    if not picked:
        print("(no module matched)")
        return 0
    print(f"{'idx':>5}  {'bytecode len':>13}  {'source len':>11}  name")
    for m in picked:
        mark = f"{m.bytecode_length:>13,}" if m.uses_bytecode else f"{'-':>13}"
        print(f"{m.index:>5}  {mark}  {m.source_length:>11,}  {m.name}")
    print()
    print("A module with a non-zero bytecode length IGNORES edits to its plaintext")
    print("source. See the README for what to do about that.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
