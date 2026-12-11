"""Pemeriksaan file paket ROM sebelum flash (port dari RomVerifier.kt).

Pembanding diambil dari paket itu sendiri: images/crclist.txt, images/sparsecrclist.txt,
images/Checksum.ini, dan sidik jari partisi di vbmeta.img.
File hanya disebut korup jika hitungannya memang bisa dibandingkan.
"""

import hashlib
import os
import re
import zlib

from i18n import tr
from romscript import Flash, parse_script

try:
    import numpy as _np
except ImportError:  # numpy belum terpasang: pakai cara lama, hasilnya tetap sama
    _np = None

OK = "OK"
CORRUPT = "CORRUPT"
UNKNOWN = "UNKNOWN"
MISSING = "MISSING"

CHUNK_RAW = 0xCAC1
CHUNK_FILL = 0xCAC2
CHUNK_SKIP = 0xCAC3
CHUNK_CRC = 0xCAC4
SPARSE_MAGIC_BYTES = b"\x3a\xff\x26\xed"


class FileCheck:
    def __init__(self, file, verdict, note):
        self.file = file
        self.verdict = verdict
        self.note = note


class RomCheckResult:
    def __init__(self, items, has_lists):
        self.items = items
        self.has_lists = has_lists

    def of(self, verdict):
        return [c for c in self.items if c.verdict == verdict]

    @property
    def blocked(self):
        """Ada file korup atau hilang: flash tidak boleh dijalankan."""
        return any(c.verdict in (CORRUPT, MISSING) for c in self.items)


class _Measure:
    def __init__(self, file):
        self.file = file
        self.missing = False
        self.struct_error = None
        self.crc_exp = None
        self.crc_got = None
        self.parts_exp = None
        self.parts_got = None
        self.parts_unknown = False
        self.sum_exp = None
        self.sum_got = None
        self.avb_exp = None
        self.avb_ok = None


class _AvbHash:
    def __init__(self, size, salt, digest):
        self.size = size
        self.salt = salt
        self.digest = digest


class _SparseError(Exception):
    pass


def _hexof(s):
    try:
        return int(s.strip(), 16)
    except (ValueError, AttributeError):
        return None


def _u16(b, o):
    return int.from_bytes(b[o:o + 2], "little")


def _u32(b, o):
    return int.from_bytes(b[o:o + 4], "little")


def _be32(b, o):
    return int.from_bytes(b[o:o + 4], "big")


def _be64(b, o):
    return int.from_bytes(b[o:o + 8], "big")


def _read_crc_list(text):
    """crclist.txt: tiap baris 'nama_partisi 0xCRC32'."""
    out = {}
    if text is None:
        return out
    for line in text.splitlines():
        tok = line.split()
        if len(tok) != 2:
            continue
        v = _hexof(tok[1])
        if v is not None:
            out[tok[0]] = v
    return out


def _read_sparse_list(text):
    """sparsecrclist.txt: tiap baris 'nama_partisi jumlah_bagian 0xCRC 0xCRC ...'."""
    out = {}
    if text is None:
        return out
    for line in text.splitlines():
        tok = line.split()
        if len(tok) < 3:
            continue
        try:
            count = int(tok[1])
        except ValueError:
            continue
        crcs = [_hexof(t) for t in tok[2:]]
        if len(crcs) != count or any(c is None for c in crcs):
            continue
        out[tok[0]] = crcs
    return out


def _read_checksum_ini(text):
    """Checksum.ini (paket MediaTek): bagian [CheckSum], tiap baris 'nama=0xHHHH'."""
    out = {}
    if text is None:
        return out
    in_section = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            in_section = line.lower() == "[checksum]"
            continue
        if not in_section:
            continue
        eq = line.find("=")
        if eq <= 0:
            continue
        v = _hexof(line[eq + 1:])
        if v is None:
            continue
        out[line[:eq].strip()] = v & 0xFFFF
    return out


def _read_max_download(text):
    """Batas bagian sparse dari flash_gen_crc_list.py jika ada di paket. Tanpa nilai cadangan:
    kalau paket tidak menyatakannya, hasilnya None dan pembanding CRC per bagian tidak dipakai."""
    if text is None:
        return None
    m = re.search(r"MAX_DOWNLOAD_SIZE\s*=\s*([0-9][0-9*\s]*)", text)
    if not m:
        return None
    v = 1
    for part in m.group(1).split("*"):
        part = part.strip()
        if not part.isdigit():
            return None
        v *= int(part)
    return v if v >= 1024 * 1024 else None


def _read_avb_hashes(vb):
    """Sidik jari partisi (hash descriptor SHA-256) dari isi vbmeta.img."""
    out = {}
    if vb is None or len(vb) < 256 or vb[:4] != b"AVB0":
        return out
    auth = _be64(vb, 12)
    desc_off = _be64(vb, 96)
    desc_size = _be64(vb, 104)
    p = 256 + auth + desc_off
    end = p + desc_size
    if end > len(vb):
        return out
    while p + 16 <= end:
        tag = _be64(vb, p)
        n = _be64(vb, p + 8)
        body = p + 16
        if body + n > end:
            break
        if tag == 2 and n >= 116:
            size = _be64(vb, body)
            alg_end = body + 8
            while alg_end < body + 40 and vb[alg_end] != 0:
                alg_end += 1
            alg = vb[body + 8:alg_end].decode("ascii", "replace")
            name_len = _be32(vb, body + 40)
            salt_len = _be32(vb, body + 44)
            dig_len = _be32(vb, body + 48)
            q = body + 116
            if alg == "sha256" and q + name_len + salt_len + dig_len <= body + n:
                name = vb[q:q + name_len].decode("utf-8", "replace")
                salt = vb[q + name_len:q + name_len + salt_len]
                dig = vb[q + name_len + salt_len:q + name_len + salt_len + dig_len]
                out[name] = _AvbHash(size, salt, dig)
        p = body + n
    return out


def _slot_base(p):
    if p.endswith("_ab"):
        return p[:-3]
    if p.endswith("_a") or p.endswith("_b"):
        return p[:-2]
    return p


def keys_for(parts):
    """Nama yang dicoba di daftar untuk tiap partisi.
    Partisi berslot (_a atau _b) hanya mencoba slotnya sendiri, nama tanpa slot, dan _ab (dipakai bersama),
    jadi boot_a tidak pernah memakai CRC milik boot_b. _ab bisa memakai _a atau _b (contoh: modem_a dan modem_ab).
    Partisi tanpa akhiran mencoba namanya, lalu _a, _b, _ab."""
    keys = []
    for p in parts:
        base = _slot_base(p)
        if p.endswith("_ab"):
            kandidat = (p, base, base + "_a", base + "_b")
        elif p.endswith("_a") or p.endswith("_b"):
            kandidat = (p, base, base + "_ab")
        else:
            kandidat = (p, base + "_a", base + "_b", base + "_ab")
        for k in kandidat:
            if k not in keys:
                keys.append(k)
    return keys


def _jumlah_byte(b):
    """Jumlah semua nilai byte dalam potongan data. numpy jauh lebih cepat dari sum() bawaan Python."""
    if _np is not None:
        return int(_np.frombuffer(b, dtype=_np.uint8).sum(dtype=_np.uint64))
    return sum(b)


class _Meter:
    """Membaca file sambil menghitung CRC32, jumlah byte, dan SHA-256 (bila diminta)."""

    def __init__(self, fh, want_crc, avb, want_sum, on_bytes):
        self.fh = fh
        self.want_crc = want_crc
        self.want_sum = want_sum
        self.crc = 0
        self.sum = 0
        self.sha = None
        self.sha_left = 0
        if avb is not None:
            self.sha = hashlib.sha256(avb.salt)
            self.sha_left = avb.size
        self.pending = 0
        self.on_bytes = on_bytes

    def _account(self, b):
        if self.want_crc:
            self.crc = zlib.crc32(b, self.crc)
        if self.sha is not None and self.sha_left > 0:
            k = min(len(b), self.sha_left)
            self.sha.update(b[:k])
            self.sha_left -= k
        if self.want_sum:
            self.sum += _jumlah_byte(b)
        self.pending += len(b)
        if self.pending >= 8 << 20:
            self.flush()

    def flush(self):
        if self.pending > 0 and self.on_bytes:
            self.on_bytes(self.pending)
        self.pending = 0

    def sha_digest(self):
        if self.sha is not None and self.sha_left == 0:
            return self.sha.digest()
        return None

    def read_up_to(self, n):
        chunks = []
        got = 0
        while got < n:
            b = self.fh.read(n - got)
            if not b:
                break
            chunks.append(b)
            got += len(b)
        data = b"".join(chunks)
        if data:
            self._account(data)
        return data

    def stream(self, n, each):
        """Baca tepat n byte; tiap potongan diberikan ke each. False jika file habis lebih dulu."""
        rem = n
        while rem > 0:
            b = self.fh.read(min(rem, 1 << 20))
            if not b:
                return False
            self._account(b)
            each(b)
            rem -= len(b)
        return True

    def drain(self):
        while True:
            b = self.fh.read(1 << 20)
            if not b:
                break
            self._account(b)
        self.flush()


def _sparse_part_crcs(meter, head, max_dl):
    """CRC tiap bagian file sparse, dengan aturan pecah yang sama seperti flash_gen_crc_list.py."""
    major = _u16(head, 4)
    file_hdr = _u16(head, 8)
    chunk_hdr = _u16(head, 10)
    blk = _u32(head, 12)
    total_chunks = _u32(head, 20)
    if major != 1 or file_hdr != 28 or chunk_hdr != 12:
        raise _SparseError(tr("kepala file sparse tidak dikenali"))
    if blk <= 0 or blk % 4 != 0 or blk > 1024 * 1024:
        raise _SparseError(tr("ukuran blok sparse tidak wajar"))
    truncated = tr("file terpotong")

    mx = max_dl - 56
    backed = 28
    parts = [0]  # nilai CRC32 berjalan per bagian
    p = 0
    i = 0
    while i < total_chunks:
        i += 1
        hdr = meter.read_up_to(12)
        if len(hdr) < 12:
            raise _SparseError(truncated)
        ctype = _u16(hdr, 0)
        blocks = _u32(hdr, 4)
        rem = _u32(hdr, 8) - 12
        fill = None
        if ctype == CHUNK_RAW:
            if rem != blocks * blk:
                raise _SparseError(tr("isi chunk tidak sesuai ukurannya"))
        elif ctype in (CHUNK_FILL, CHUNK_CRC):
            if rem != 4:
                raise _SparseError(tr("chunk sparse tidak valid"))
            four = meter.read_up_to(4)
            if len(four) < 4:
                raise _SparseError(truncated)
            if ctype == CHUNK_FILL:
                fill = four * (blk // 4)
        elif ctype == CHUNK_SKIP:
            if rem != 0:
                raise _SparseError(tr("chunk sparse tidak valid"))
        else:
            raise _SparseError(tr("jenis chunk sparse tidak dikenal"))

        while True:
            real = backed - 16
            piece = rem
            more = False
            new_part = 0
            if real + rem <= mx:
                backed += rem + 12
            else:
                over = -1
                if real >= mx * 7 // 8:
                    if rem + 12 <= mx:
                        backed = rem + 52
                        new_part = 1
                    else:
                        over = 1
                        real = 0
                else:
                    over = 0
                if over >= 0:
                    piece = blk * ((mx - real) // blk)
                    if piece <= 0 or piece >= rem:
                        raise _SparseError(tr("pecahan sparse tidak bisa dihitung"))
                    more = True
                    if over == 1:
                        backed = piece + 12
                        new_part = 1
                    else:
                        backed = 40
                        new_part = 2
            if new_part == 1:
                parts.append(0)
                p += 1
            cur = p
            if ctype == CHUNK_RAW:
                def each(b, idx=cur):
                    parts[idx] = zlib.crc32(b, parts[idx])
                if not meter.stream(piece, each):
                    raise _SparseError(truncated)
            elif ctype == CHUNK_FILL and fill is not None:
                for _ in range(blocks):
                    parts[cur] = zlib.crc32(fill, parts[cur])
            if new_part == 2:
                parts.append(0)
                p += 1
            if len(parts) > 4096:
                raise _SparseError(tr("jumlah bagian sparse tidak wajar"))
            if not more:
                break
            rem -= piece
    return parts


def _measure_file(src, path, m, max_dl, on_bytes):
    if src.size(path) <= 0:
        m.struct_error = tr("ukuran file 0")
        return
    with src.open(path) as fh:
        meter = _Meter(fh, m.crc_exp is not None, m.avb_exp, m.sum_exp is not None, on_bytes)
        head = meter.read_up_to(28)
        sparse = len(head) == 28 and head[:4] == SPARSE_MAGIC_BYTES
        if sparse:
            if max_dl is None:
                m.parts_unknown = True
            else:
                try:
                    m.parts_got = _sparse_part_crcs(meter, head, max_dl)
                except _SparseError as e:
                    m.struct_error = str(e)
        meter.drain()
        if m.crc_exp is not None:
            m.crc_got = meter.crc
        if m.sum_exp is not None:
            m.sum_got = meter.sum & 0xFFFF
        # Sidik jari vbmeta berlaku untuk file biasa, bukan file sparse
        if m.avb_exp is not None and not sparse:
            got = meter.sha_digest()
            m.avb_ok = got is not None and got == m.avb_exp.digest


def _read_vbmeta(src, files):
    path = next(
        (p for p, parts in files.items() if any(_slot_base(x) == "vbmeta" for x in parts)),
        "images/vbmeta.img",
    )
    if not src.exists(path):
        return None
    size = src.size(path)
    if size <= 0 or size > 1024 * 1024:
        return None
    try:
        with src.open(path) as f:
            return f.read()
    except OSError:
        return None


def _judge(m, crc_trusted, sparse_trusted, sum_trusted, avb_trusted, has_lists):
    if m.missing:
        return FileCheck(m.file, MISSING, tr("file tidak ada di paket"))
    if m.struct_error is not None:
        return FileCheck(m.file, CORRUPT, m.struct_error)
    if m.crc_exp is not None and m.crc_got == m.crc_exp:
        return FileCheck(m.file, OK, tr("cocok"))
    e, g = m.parts_exp, m.parts_got
    comparable = e is not None and g is not None and len(e) == len(g)
    if comparable and e == g:
        return FileCheck(m.file, OK, tr("cocok"))
    if m.crc_exp is not None and crc_trusted:
        return FileCheck(m.file, CORRUPT, tr("isi tidak sama dengan crclist.txt"))
    if comparable and sparse_trusted:
        bad = [i for i in range(len(e)) if e[i] != g[i]]
        if len(e) == 1 or len(bad) * 2 <= len(e):
            shown = ", ".join(str(i + 1) for i in bad[:3])
            return FileCheck(m.file, CORRUPT, tr("bagian {shown} dari {n} tidak sama dengan sparsecrclist.txt", shown=shown, n=len(e)))
    if m.sum_exp is not None and m.sum_got == m.sum_exp:
        return FileCheck(m.file, OK, tr("cocok (Checksum.ini)"))
    if m.sum_exp is not None and sum_trusted:
        return FileCheck(m.file, CORRUPT, tr("isi tidak sama dengan Checksum.ini"))
    if m.avb_ok is True:
        return FileCheck(m.file, OK, tr("cocok (vbmeta)"))
    if m.avb_ok is False and avb_trusted:
        return FileCheck(m.file, CORRUPT, tr("isi tidak sama dengan vbmeta.img"))
    if m.parts_unknown and m.parts_exp is not None:
        return FileCheck(m.file, UNKNOWN, tr("batas pemotongan tidak ada di paket (flash_gen_crc_list.py), daftar sparse tidak bisa dibandingkan"))
    listed = any(x is not None for x in (m.crc_exp, m.parts_exp, m.sum_exp, m.avb_exp))
    if not has_lists:
        note = tr("paket ini tidak punya daftar pembanding")
    elif listed:
        note = tr("tidak bisa dibandingkan dengan daftar paket ini")
    else:
        note = tr("tidak ada di daftar pembanding")
    return FileCheck(m.file, UNKNOWN, note)


def verify_rom(src, script, log, kemajuan=None):
    """Memeriksa semua file yang dipakai [script] di paket [src].

    log menerima catatan file korup, hilang, atau tidak bisa dipastikan (file yang cocok tidak dicatat).
    kemajuan(nama, ke, total_file, selesai_byte, total_byte) dipanggil saat file mulai dan saat dibaca.
    """
    text = src.read_text(script)
    if text is None:
        return RomCheckResult([], False)
    files = {}
    for s in parse_script(text).steps:
        if isinstance(s, Flash) and not s.only_if_crc:
            files.setdefault(s.file, []).append(s.part)

    crc_list = _read_crc_list(src.read_text("images/crclist.txt"))
    sparse_list = _read_sparse_list(src.read_text("images/sparsecrclist.txt"))
    sum_list = _read_checksum_ini(src.read_text("images/Checksum.ini"))
    max_dl = _read_max_download(src.read_text("flash_gen_crc_list.py"))
    avb_list = _read_avb_hashes(_read_vbmeta(src, files))
    has_lists = bool(crc_list or sparse_list or sum_list or avb_list)

    total_file = len(files)
    total_byte = sum(src.size(p) for p in files if src.exists(p))
    selesai_byte = 0
    measures = []
    for ke, (path, part_names) in enumerate(files.items()):
        short = path.rsplit("/", 1)[-1]
        m = _Measure(short)
        measures.append(m)
        if kemajuan:
            kemajuan(short, ke, total_file, selesai_byte, total_byte)
        if not src.exists(path):
            m.missing = True
            continue
        keys = keys_for(part_names)
        m.crc_exp = next((crc_list[k] for k in keys if k in crc_list), None)
        m.parts_exp = next((sparse_list[k] for k in keys if k in sparse_list), None)
        m.sum_exp = next((sum_list[k] for k in keys if k in sum_list), None)
        m.avb_exp = next((avb_list[_slot_base(x)] for x in part_names if _slot_base(x) in avb_list), None)

        size = src.size(path)
        counter = [0]

        def on_bytes(n, name=short, ke_file=ke, awal=selesai_byte, c=counter):
            c[0] += n
            if kemajuan:
                kemajuan(name, ke_file, total_file, awal + c[0], total_byte)

        try:
            _measure_file(src, path, m, max_dl, on_bytes)
        except OSError as e:
            m.struct_error = tr("tidak bisa dibaca: {e}", e=e)
        selesai_byte += size

    # Satu cara hitung baru dipercaya jika cocok minimal sekali di paket ini
    crc_trusted = any(m.crc_exp is not None and m.crc_got == m.crc_exp for m in measures)
    sum_trusted = any(m.sum_exp is not None and m.sum_got == m.sum_exp for m in measures)
    avb_trusted = any(m.avb_ok is True for m in measures)
    sparse_trusted = any(
        m.parts_exp is not None and m.parts_got is not None
        and len(m.parts_exp) == len(m.parts_got)
        and any(a == b for a, b in zip(m.parts_exp, m.parts_got))
        for m in measures
    )

    items = [_judge(m, crc_trusted, sparse_trusted, sum_trusted, avb_trusted, has_lists) for m in measures]
    for c in items:
        if c.verdict == CORRUPT:
            log(tr("{file} KORUP: {note}", file=c.file, note=c.note))
        elif c.verdict == MISSING:
            log(tr("{file} HILANG", file=c.file))
        elif c.verdict == UNKNOWN:
            log(f"{c.file}: {c.note}")
    return RomCheckResult(items, has_lists)
