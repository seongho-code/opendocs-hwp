"""Compound File Binary (MS-CFB) reader and writer, standard library only.

HWP 5.0 documents are compound files ("OLE2 structured storage"). Python
has no writer in the standard library and olefile can only overwrite streams
in place with the same length, so this module implements both directions
from the published MS-CFB specification.

Writing always produces a version 3 file (512-byte sectors, 64-byte mini
sectors, mini stream cutoff 4096), the layout 한글 itself uses. Directory
siblings form a balanced binary search tree ordered by the MS-CFB name rule
(shorter names first, then case-insensitive code points). Every node is
black, which MS-CFB §2.6.4 explicitly allows.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MAXREGSECT = 0xFFFFFFFA
DIFSECT = 0xFFFFFFFC
FATSECT = 0xFFFFFFFD
ENDOFCHAIN = 0xFFFFFFFE
FREESECT = 0xFFFFFFFF
NOSTREAM = 0xFFFFFFFF

SECTOR = 512
MINI_SECTOR = 64
MINI_CUTOFF = 4096
DIR_ENTRY = 128

TYPE_EMPTY, TYPE_STORAGE, TYPE_STREAM, TYPE_ROOT = 0, 1, 2, 5


class CfbError(ValueError):
    pass


@dataclass
class Entry:
    """A storage (folder) or stream (file) in a compound file."""

    name: str
    is_storage: bool = False
    data: bytes = b""
    children: dict[str, "Entry"] = field(default_factory=dict)
    clsid: bytes = b"\x00" * 16
    state_bits: int = 0
    created: int = 0  # FILETIME, kept as the raw 64-bit value
    modified: int = 0

    def __repr__(self) -> str:
        kind = "storage" if self.is_storage else f"stream {len(self.data)} B"
        return f"<Entry {self.name!r} {kind}>"


def name_key(name: str) -> tuple[int, str]:
    """MS-CFB §2.6.4 ordering: by UTF-16 length, then by upper-cased code points."""
    return (len(name.encode("utf-16-le")), name.upper())


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


class _Reader:
    def __init__(self, data: bytes) -> None:
        if len(data) < 512 or data[:8] != SIGNATURE:
            raise CfbError("not a compound file (bad signature)")
        self.data = data
        (major, byte_order, sector_shift, mini_shift) = struct.unpack_from("<HHHH", data, 0x1A)
        if byte_order != 0xFFFE:
            raise CfbError("unsupported byte order")
        if major not in (3, 4):
            raise CfbError(f"unsupported compound file version {major}")
        if sector_shift not in (9, 12) or mini_shift != 6:  # MS-CFB 2.2; anything else would ask for huge sectors
            raise CfbError("unsupported sector size")
        self.sector_size = 1 << sector_shift
        self.mini_size = 1 << mini_shift
        # what the sector chains of all streams together may hand out (a file whose entries share sectors would
        # otherwise multiply its size)
        self.budget = 2 * len(data) + (1 << 20)
        (_, n_fat, first_dir, _, self.cutoff, first_minifat, n_minifat, first_difat, n_difat) = struct.unpack_from(
            "<IIIIIIIII", data, 0x28
        )
        self.major = major
        difat = list(struct.unpack_from("<109I", data, 0x4C))
        sector = first_difat
        per_sector = self.sector_size // 4
        seen = 0
        max_difat = min(n_difat, len(data) // self.sector_size)  # the header's count is not to be trusted
        while sector not in (ENDOFCHAIN, FREESECT) and seen < max_difat + 1:
            values = struct.unpack_from(f"<{per_sector}I", self._sector(sector))
            difat.extend(values[:-1])
            sector = values[-1]
            seen += 1
        fat_sectors = [s for s in difat if s <= MAXREGSECT][:n_fat]
        if len(fat_sectors) > len(data) // self.sector_size + 1:
            raise CfbError("more FAT sectors than the file holds")
        self.fat: list[int] = []
        for s in fat_sectors:
            self.fat.extend(struct.unpack_from(f"<{per_sector}I", self._sector(s)))
        self.dir_bytes = self._chain_bytes(first_dir)
        minifat_bytes = self._chain_bytes(first_minifat) if n_minifat else b""
        self.minifat = list(struct.unpack(f"<{len(minifat_bytes) // 4}I", minifat_bytes))

    def _sector(self, index: int) -> bytes:
        start = (index + 1) * self.sector_size
        chunk = self.data[start : start + self.sector_size]
        if len(chunk) < self.sector_size:
            chunk = chunk + b"\x00" * (self.sector_size - len(chunk))  # tolerate a short last sector
        return chunk

    def _chain(self, start: int, table: list[int]) -> list[int]:
        chain = []
        sector = start
        while sector <= MAXREGSECT:
            if sector >= len(table) or len(chain) > len(table):
                raise CfbError("broken sector chain")
            chain.append(sector)
            sector = table[sector]
        return chain

    def _spend(self, n: int) -> None:
        self.budget -= n
        if self.budget < 0:
            raise CfbError("the streams are larger than the file")

    def _chain_bytes(self, start: int) -> bytes:
        chain = self._chain(start, self.fat)
        self._spend(len(chain) * self.sector_size)
        return b"".join(self._sector(s) for s in chain)

    def read(self) -> Entry:
        raw = self.dir_bytes
        count = len(raw) // DIR_ENTRY
        entries = []
        for i in range(count):
            e = raw[i * DIR_ENTRY : (i + 1) * DIR_ENTRY]
            name_len = struct.unpack_from("<H", e, 0x40)[0]
            name = e[: max(0, name_len - 2)].decode("utf-16-le", "replace")
            kind, _color = e[0x42], e[0x43]
            left, right, child = struct.unpack_from("<III", e, 0x44)
            clsid = e[0x50:0x60]
            state, created, modified, start = struct.unpack_from("<IQQI", e, 0x60)
            size = struct.unpack_from("<Q", e, 0x78)[0]
            if self.major == 3:
                size &= 0xFFFFFFFF  # the high half is undefined in version 3 files
            entries.append((name, kind, left, right, child, clsid, state, created, modified, start, size))
        if not entries or entries[0][1] != TYPE_ROOT:
            raise CfbError("missing root entry")

        root_info = entries[0]
        mini_stream = self._chain_bytes(root_info[9]) if root_info[10] else b""

        def stream_data(start: int, size: int) -> bytes:
            if size == 0:
                return b""
            if size < self.cutoff:
                chain = self._chain(start, self.minifat)
                self._spend(len(chain) * self.mini_size)
                chunks = [mini_stream[s * self.mini_size : (s + 1) * self.mini_size] for s in chain]
                return b"".join(chunks)[:size]
            return self._chain_bytes(start)[:size]

        built: set[int] = set()

        def build(index: int, depth: int = 0) -> Entry:
            if index in built:  # a directory that points back into itself would be walked over and over
                raise CfbError("a directory entry is used twice")
            built.add(index)
            name, kind, _l, _r, child, clsid, state, created, modified, start, size = entries[index]
            entry = Entry(name, kind in (TYPE_STORAGE, TYPE_ROOT), clsid=clsid, state_bits=state,
                          created=created, modified=modified)
            if kind == TYPE_STREAM:
                entry.data = stream_data(start, size)
            elif child != NOSTREAM:
                if depth > 64:
                    raise CfbError("directory nesting too deep")
                for sibling in siblings(child):
                    sub = build(sibling, depth + 1)
                    entry.children[sub.name] = sub
            return entry

        def siblings(top: int) -> list[int]:
            out, stack, seen = [], [top], set()
            while stack:
                i = stack.pop()
                if i == NOSTREAM or i in seen or i >= len(entries):
                    continue
                seen.add(i)
                out.append(i)
                stack.extend((entries[i][2], entries[i][3]))
            return sorted(out, key=lambda i: name_key(entries[i][0]))

        return build(0)


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


class _Writer:
    def __init__(self, root: Entry) -> None:
        self.root = root

    def write(self) -> bytes:
        # 1. Flatten the directory: root first, then breadth-first.
        flat: list[Entry] = [self.root]
        parent_children: dict[int, list[int]] = {}
        queue = [0]
        while queue:
            index = queue.pop(0)
            entry = flat[index]
            if entry.is_storage:
                ids = []
                for child in sorted(entry.children.values(), key=lambda c: name_key(c.name)):
                    flat.append(child)
                    ids.append(len(flat) - 1)
                    queue.append(len(flat) - 1)
                parent_children[index] = ids
        left = [NOSTREAM] * len(flat)
        right = [NOSTREAM] * len(flat)
        child_of = [NOSTREAM] * len(flat)
        for parent, ids in parent_children.items():
            child_of[parent] = _balanced(ids, left, right)

        # 2. Place stream data: small streams in the mini stream, others in sectors.
        mini_stream = bytearray()
        minifat: list[int] = []
        starts = [ENDOFCHAIN] * len(flat)
        big: list[tuple[int, bytes]] = []
        for i, entry in enumerate(flat):
            if entry.is_storage or not entry.data:
                continue
            if len(entry.data) < MINI_CUTOFF:
                first = len(minifat)
                n = -(-len(entry.data) // MINI_SECTOR)
                minifat.extend(range(first + 1, first + n))
                minifat.append(ENDOFCHAIN)
                mini_stream += entry.data + b"\x00" * (n * MINI_SECTOR - len(entry.data))
                starts[i] = first
            else:
                big.append((i, entry.data))

        def sectors(nbytes: int) -> int:
            return -(-nbytes // SECTOR)

        n_dir = sectors(len(flat) * DIR_ENTRY)
        n_minifat = sectors(len(minifat) * 4)
        n_ministream = sectors(len(mini_stream))
        n_big = sum(sectors(len(d)) for _, d in big)
        data_sectors = n_dir + n_minifat + n_ministream + n_big
        # FAT and DIFAT sectors also need FAT entries: iterate to a fixed point.
        n_fat = n_difat = 0
        while True:
            total = data_sectors + n_fat + n_difat
            need_fat = -(-total // (SECTOR // 4))
            need_difat = 0 if need_fat <= 109 else -(-(need_fat - 109) // (SECTOR // 4 - 1))
            if (need_fat, need_difat) == (n_fat, n_difat):
                break
            n_fat, n_difat = need_fat, need_difat

        fat = [FREESECT] * (n_fat * (SECTOR // 4))
        cursor = 0
        fat_ids = list(range(cursor, cursor + n_fat))
        for s in fat_ids:
            fat[s] = FATSECT
        cursor += n_fat
        difat_ids = list(range(cursor, cursor + n_difat))
        for s in difat_ids:
            fat[s] = DIFSECT
        cursor += n_difat

        def chain(n: int) -> int:
            nonlocal cursor
            if n == 0:
                return ENDOFCHAIN
            first = cursor
            for s in range(first, first + n - 1):
                fat[s] = s + 1
            fat[first + n - 1] = ENDOFCHAIN
            cursor += n
            return first

        dir_start = chain(n_dir)
        minifat_start = chain(n_minifat)
        ministream_start = chain(n_ministream)
        for i, d in big:
            starts[i] = chain(sectors(len(d)))

        # 3. Directory entries.
        dir_bytes = bytearray()
        for i, entry in enumerate(flat):
            if i == 0:
                kind, start, size = TYPE_ROOT, (ministream_start if mini_stream else ENDOFCHAIN), len(mini_stream)
            elif entry.is_storage:
                kind, start, size = TYPE_STORAGE, 0, 0
            else:
                kind, start, size = TYPE_STREAM, starts[i], len(entry.data)
            name = entry.name.encode("utf-16-le")
            if len(name) > 62:
                raise CfbError(f"entry name too long: {entry.name!r}")
            dir_bytes += name + b"\x00" * (64 - len(name))
            dir_bytes += struct.pack("<HBB", len(name) + 2, kind, 1)  # 1 = black
            dir_bytes += struct.pack("<III", left[i], right[i], child_of[i])
            dir_bytes += entry.clsid[:16].ljust(16, b"\x00")
            dir_bytes += struct.pack("<IQQIQ", entry.state_bits, entry.created, entry.modified, start, size)
        empty = b"\x00" * 64 + struct.pack("<HBB", 0, TYPE_EMPTY, 0) + struct.pack("<III", NOSTREAM, NOSTREAM, NOSTREAM)
        empty += b"\x00" * (DIR_ENTRY - len(empty))
        while len(dir_bytes) % SECTOR:
            dir_bytes += empty

        # 4. Assemble.
        def pad(chunk: bytes | bytearray) -> bytes:
            return bytes(chunk) + b"\x00" * (-len(chunk) % SECTOR)

        body = bytearray()
        body += b"".join(struct.pack(f"<{SECTOR // 4}I", *fat[k : k + SECTOR // 4]) for k in range(0, len(fat), SECTOR // 4))
        difat_entries = fat_ids[109:]
        per = SECTOR // 4 - 1
        for k, sector_id in enumerate(difat_ids):
            values = difat_entries[k * per : (k + 1) * per]
            values += [FREESECT] * (per - len(values))
            nxt = difat_ids[k + 1] if k + 1 < len(difat_ids) else ENDOFCHAIN
            body += struct.pack(f"<{per + 1}I", *values, nxt)
        body += dir_bytes
        minifat_bytes = struct.pack(f"<{len(minifat)}I", *minifat)
        minifat_bytes += struct.pack("<I", FREESECT) * ((-len(minifat_bytes) % SECTOR) // 4)
        body += minifat_bytes
        body += pad(mini_stream)
        for _, d in big:
            body += pad(d)

        header = bytearray(SECTOR)
        header[0:8] = SIGNATURE
        struct.pack_into("<HHHHH", header, 0x18, 0x003E, 3, 0xFFFE, 9, 6)
        struct.pack_into(
            "<IIIIIIIII", header, 0x28,
            0, n_fat, dir_start, 0, MINI_CUTOFF,
            minifat_start if minifat else ENDOFCHAIN, n_minifat,
            difat_ids[0] if difat_ids else ENDOFCHAIN, n_difat,
        )
        head = fat_ids[:109] + [FREESECT] * (109 - min(109, len(fat_ids)))
        struct.pack_into("<109I", header, 0x4C, *head)
        return bytes(header) + bytes(body)


def _balanced(ids: list[int], left: list[int], right: list[int]) -> int:
    """Link ``ids`` (already sorted) as a balanced BST; return the root id."""
    if not ids:
        return NOSTREAM
    mid = len(ids) // 2
    node = ids[mid]
    left[node] = _balanced(ids[:mid], left, right)
    right[node] = _balanced(ids[mid + 1 :], left, right)
    return node


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


class CompoundFile:
    """An in-memory compound file: a tree of storages and streams."""

    def __init__(self, root: Entry | None = None) -> None:
        self.root = root or Entry("Root Entry", is_storage=True)

    @classmethod
    def open(cls, data: bytes) -> "CompoundFile":
        return cls(_Reader(bytes(data)).read())

    def to_bytes(self) -> bytes:
        return _Writer(self.root).write()

    # paths use "/" between storages: "BodyText/Section0"
    def _walk(self, path: str, create: bool = False) -> tuple[Entry, str]:
        parts = [p for p in path.split("/") if p]
        if not parts:
            raise KeyError(path)
        node = self.root
        for part in parts[:-1]:
            nxt = node.children.get(part)
            if nxt is None:
                if not create:
                    raise KeyError(path)
                nxt = node.children[part] = Entry(part, is_storage=True)
            if not nxt.is_storage:
                raise KeyError(f"{part} is a stream, not a storage")
            node = nxt
        return node, parts[-1]

    def __contains__(self, path: str) -> bool:
        try:
            parent, name = self._walk(path)
        except KeyError:
            return False
        return name in parent.children

    def entry(self, path: str) -> Entry:
        parent, name = self._walk(path)
        return parent.children[name]

    def read(self, path: str) -> bytes:
        entry = self.entry(path)
        if entry.is_storage:
            raise KeyError(f"{path} is a storage")
        return entry.data

    def write(self, path: str, data: bytes) -> None:
        parent, name = self._walk(path, create=True)
        existing = parent.children.get(name)
        if existing is not None:
            if existing.is_storage:
                raise KeyError(f"{path} is a storage")
            existing.data = bytes(data)
        else:
            parent.children[name] = Entry(name, data=bytes(data))

    def delete(self, path: str) -> None:
        parent, name = self._walk(path)
        del parent.children[name]

    def streams(self) -> list[str]:
        """All stream paths, depth-first in directory order."""
        out: list[str] = []

        def visit(entry: Entry, prefix: str) -> None:
            for child in sorted(entry.children.values(), key=lambda c: name_key(c.name)):
                path = f"{prefix}{child.name}"
                if child.is_storage:
                    visit(child, path + "/")
                else:
                    out.append(path)

        visit(self.root, "")
        return out
