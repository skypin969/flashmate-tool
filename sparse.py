"""Membaca dan memecah gambar sparse Android (port dari SparseImage.kt).

Gambar biasa (bukan sparse) dianggap satu chunk RAW, sama seperti di Flashmate.
"""
from i18n import tr

import os
import struct

SPARSE_MAGIC = 0xED26FF3A
CHUNK_RAW = 0xCAC1
CHUNK_FILL = 0xCAC2
CHUNK_DONT_CARE = 0xCAC3
CHUNK_CRC32 = 0xCAC4
FILE_HDR = 28
CHUNK_HDR = 12
RAW_BLK = 4096


class SrcChunk:
    def __init__(self, ctype, out_blk, blks, src_off, fill):
        self.type = ctype
        self.out_blk = out_blk
        self.blks = blks
        self.src_off = src_off
        self.fill = fill


class SparseMap:
    def __init__(self, blk, total_blks, chunks, is_sparse, raw_size):
        self.blk = blk
        self.total_blks = total_blks
        self.chunks = chunks
        self.is_sparse = is_sparse
        self.raw_size = raw_size


class SparsePart:
    """Satu bagian sparse. segs: ("b", bytes) atau ("r", offset_sumber, tersedia, panjang)."""

    def __init__(self, segs, size):
        self.segs = segs
        self.size = size


class _Item:
    def __init__(self, ctype, blks, off, avail, fill):
        self.type = ctype
        self.blks = blks
        self.off = off
        self.avail = avail
        self.fill = fill


def _le16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def _le32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def _raw_map(size):
    blks = (size + RAW_BLK - 1) // RAW_BLK
    chunks = [SrcChunk(CHUNK_RAW, 0, blks, 0, None)] if blks > 0 else []
    return SparseMap(RAW_BLK, blks, chunks, False, size)


def scan(path):
    """Membaca struktur gambar tanpa membaca isi datanya."""
    size = os.path.getsize(path)
    if size < FILE_HDR:
        return _raw_map(size)
    with open(path, "rb") as f:
        head = f.read(FILE_HDR)
        if _le32(head, 0) != SPARSE_MAGIC:
            return _raw_map(size)
        file_hdr = _le16(head, 8)
        chdr = _le16(head, 10)
        blk = _le32(head, 12)
        total = _le32(head, 16)
        nchunks = _le32(head, 20)
        if blk <= 0 or chdr < CHUNK_HDR or file_hdr < FILE_HDR:
            raise IOError(tr("Header sparse image rusak."))
        if file_hdr > FILE_HDR:
            f.seek(file_hdr - FILE_HDR, 1)
        chunks = []
        out = 0
        for _ in range(nchunks):
            ch = f.read(chdr)
            if len(ch) < chdr:
                raise IOError(tr("File habis saat membaca chunk sparse."))
            ctype = _le16(ch, 0)
            chunk_sz = _le32(ch, 4)
            data_len = _le32(ch, 8) - chdr
            if data_len < 0:
                raise IOError(tr("Ukuran chunk sparse tidak valid."))
            if ctype == CHUNK_RAW:
                chunks.append(SrcChunk(CHUNK_RAW, out, chunk_sz, f.tell(), None))
                f.seek(data_len, 1)
                out += chunk_sz
            elif ctype == CHUNK_FILL:
                if data_len < 4:
                    raise IOError(tr("Ukuran chunk FILL tidak valid."))
                fill = f.read(4)
                f.seek(data_len - 4, 1)
                chunks.append(SrcChunk(CHUNK_FILL, out, chunk_sz, 0, fill))
                out += chunk_sz
            elif ctype == CHUNK_DONT_CARE:
                f.seek(data_len, 1)
                out += chunk_sz
            elif ctype == CHUNK_CRC32:
                f.seek(data_len, 1)
            else:
                raise IOError(tr("Tipe chunk tidak dikenal: {ctype}", ctype=ctype))
            if f.tell() > size:
                raise IOError(tr("File habis saat melewati data."))
    return SparseMap(blk, max(total, out), chunks, True, size)


def plan_parts(m, max_dl):
    """Memecah gambar menjadi bagian sparse, masing-masing <= max_dl byte.

    Aturan libsparse (fastboot): chunk yang tidak muat hanya dipecah jika sisa ruang
    bagian lebih dari 1/8 max_dl. Jika tidak, bagian berakhir sebelum chunk itu.
    Tiap bagian memakai DONT_CARE untuk melewati area yang tidak ada di bagian itu.
    """
    blk = m.blk
    parts = []
    ci = 0
    consumed = 0
    chunks = m.chunks
    while ci < len(chunks):
        items = []
        budget = max_dl - FILE_HDR - CHUNK_HDR  # sisakan 12 byte untuk DONT_CARE penutup
        out = 0
        while ci < len(chunks):
            c = chunks[ci]
            start = c.out_blk + consumed
            gap_blks = start - out if start > out else 0
            gap_cost = CHUNK_HDR if gap_blks > 0 else 0
            remain = c.blks - consumed
            if c.type == CHUNK_FILL:
                if budget < gap_cost + CHUNK_HDR + 4:
                    break
                if gap_blks > 0:
                    items.append(_Item(CHUNK_DONT_CARE, gap_blks, 0, 0, None))
                    budget -= CHUNK_HDR
                    out = start
                items.append(_Item(CHUNK_FILL, remain, 0, 0, c.fill))
                budget -= CHUNK_HDR + 4
                out += remain
                ci += 1
                consumed = 0
            else:
                free = budget - gap_cost - CHUNK_HDR  # ruang untuk payload RAW
                max_n = free // blk
                if max_n <= 0:
                    break
                has_data = any(it.type != CHUNK_DONT_CARE for it in items)
                if remain > max_n and has_data and free <= max_dl // 8:
                    break
                if gap_blks > 0:
                    items.append(_Item(CHUNK_DONT_CARE, gap_blks, 0, 0, None))
                    budget -= CHUNK_HDR
                    out = start
                n = min(remain, max_n)
                off = c.src_off + consumed * blk
                avail = n * blk if m.is_sparse else max(0, min(n * blk, m.raw_size - off))
                items.append(_Item(CHUNK_RAW, n, off, avail, None))
                budget -= CHUNK_HDR + n * blk
                out += n
                consumed += n
                if consumed == c.blks:
                    ci += 1
                    consumed = 0
                else:
                    break
        if all(it.type == CHUNK_DONT_CARE for it in items):
            raise IOError(tr("max-download-size perangkat terlalu kecil untuk gambar ini."))
        if out < m.total_blks:
            items.append(_Item(CHUNK_DONT_CARE, m.total_blks - out, 0, 0, None))
        parts.append(_build_part(items, m.total_blks, blk))
    return parts


def _file_header(total, nchunks, blk):
    return struct.pack("<IHHHHIIII", SPARSE_MAGIC, 1, 0, FILE_HDR, CHUNK_HDR, blk, total, nchunks, 0)


def _chunk_header(ctype, blks, total):
    return struct.pack("<HHII", ctype, 0, blks, total)


def _build_part(items, total, blk):
    segs = [("b", _file_header(total, len(items), blk))]
    size = FILE_HDR
    for it in items:
        if it.type == CHUNK_RAW:
            payload = it.blks * blk
        elif it.type == CHUNK_FILL:
            payload = 4
        else:
            payload = 0
        segs.append(("b", _chunk_header(it.type, it.blks, CHUNK_HDR + payload)))
        size += CHUNK_HDR + payload
        if it.type == CHUNK_RAW:
            segs.append(("r", it.off, it.avail, it.blks * blk))
        elif it.type == CHUNK_FILL:
            segs.append(("b", it.fill))
    return SparsePart(segs, size)


class PartReader:
    """Pembaca keluaran satu bagian. Sumber dibaca dari file yang sudah dibuka."""

    def __init__(self, part, fh):
        self.segs = part.segs
        self.fh = fh
        self.si = 0
        self.sp = 0

    def read(self, n):
        out = bytearray()
        while len(out) < n and self.si < len(self.segs):
            seg = self.segs[self.si]
            seg_size = len(seg[1]) if seg[0] == "b" else seg[3]
            if self.sp >= seg_size:
                self.si += 1
                self.sp = 0
                continue
            want = min(n - len(out), seg_size - self.sp)
            if seg[0] == "b":
                out += seg[1][self.sp:self.sp + want]
            else:
                _, off, avail, _n = seg
                from_file = max(0, min(want, avail - self.sp))
                if from_file > 0:
                    self.fh.seek(off + self.sp)
                    out += self.fh.read(from_file)
                out += bytes(want - from_file)
            self.sp += want
        return bytes(out)
