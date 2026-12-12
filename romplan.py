"""Rencana dan pelaksanaan flash ROM fastboot (port dari RomFlasher.kt)."""

import os
import re
from dataclasses import dataclass, field

import sparse
from i18n import tr
from fbusb import FbError, read_max_download
from romscript import Erase, EraseIfRawOrExt4, Flash, Oem, Reboot, SetActive, describe, human, parse_script
from verify import keys_for


@dataclass
class DeviceInfo:
    product: str
    serial: str
    max_download: int
    anti: int
    crc: bool


@dataclass
class RomPlan:
    script: str
    rom: str
    steps: list
    errors: list
    device: DeviceInfo
    notes: list = field(default_factory=list)
    # Partisi langkah "hanya jika CRC" yang tidak dikirim karena pemotongan file tidak cocok dengan daftar CRC
    crc_dilewati: list = field(default_factory=list)
    # Blok CRC untuk layar: (kode status "W" atau "P", teks). Hanya tampil di layar, tidak ditulis ke log.
    crc_blok: list = field(default_factory=list)


def _to_int(s):
    try:
        return int(s.strip())
    except (AttributeError, ValueError):
        return 0


def read_device(fb):
    product = (fb.getvar("product") or "").strip()
    serial = (fb.getvar("serialno") or "").strip()
    max_dl = read_max_download(fb)
    anti = _to_int(fb.getvar("anti"))
    crc = (fb.getvar("crc") or "").strip() == "1"
    return DeviceInfo(product, serial, max_dl, anti, crc)


def _read_sparse_counts(src):
    """images/sparsecrclist.txt: nama partisi dan jumlah bagian sparse yang diharapkan."""
    out = {}
    text = src.read_text("images/sparsecrclist.txt")
    if text is None:
        return out
    for line in text.splitlines():
        tok = line.split()
        if len(tok) < 2:
            continue
        try:
            out[tok[0]] = int(tok[1])
        except ValueError:
            continue
    return out


def _read_crc_names(src):
    """images/crclist.txt: nama partisi yang dicek bootloader sebagai satu file utuh."""
    out = set()
    text = src.read_text("images/crclist.txt")
    if text is None:
        return out
    for line in text.splitlines():
        tok = line.split()
        if len(tok) >= 2 and tok[1].lower().startswith("0x"):
            out.add(tok[0])
    return out


def _crc_mismatches(src, steps, dev):
    """Membandingkan jumlah bagian yang akan dikirim (dengan batas perangkat) dengan daftar CRC paket."""
    sparse_counts = _read_sparse_counts(src)
    plain = _read_crc_names(src)
    out = []
    planned = {}
    reported = set()
    for s in steps:
        if not isinstance(s, Flash) or s.only_if_crc:
            continue
        if not src.exists(s.file):
            continue
        want = None
        listed = False
        for k in keys_for([s.part]):
            if want is None:
                want = sparse_counts.get(k)
            if k in plain:
                listed = True
        if want is None and not listed:
            continue
        size = src.size(s.file)
        # Partisi di daftar file utuh yang muat dalam satu kiriman tidak perlu dihitung
        if want is None and size <= dev.max_download:
            continue
        expected = want if want is not None else 1
        if s.file not in planned:
            try:
                m = sparse.scan(src.full(s.file))
                if not m.is_sparse and size <= dev.max_download:
                    planned[s.file] = 1
                else:
                    planned[s.file] = len(sparse.plan_parts(m, dev.max_download))
            except Exception:
                planned[s.file] = -1
        count = planned[s.file]
        if count != expected and s.file not in reported:
            reported.add(s.file)
            mine = tr("tidak bisa dihitung") if count < 0 else tr("{n} bagian", n=count)
            out.append((s.file.rsplit("/", 1)[-1], expected, mine))
    return out


def build_plan(src, script, dev, rom, port=False):
    """Membuat rencana. Jika errors tidak kosong, rencana tidak boleh dijalankan.
    port=True (FLASH ROM PORT): tanpa pemeriksaan antirollback, file, dan CRC. Pengecekan codename tetap,
    karena itu bagian dari script flash itu sendiri."""
    text = src.read_text(script)
    if text is None:
        return RomPlan(script, rom, [], [tr("Script {script} tidak ditemukan", script=script)], dev)
    parsed = parse_script(text)
    errors = [tr("Baris script tidak dikenali: {line}", line=line) for line in parsed.errors]

    pattern = parsed.product_regex
    if pattern is None:
        errors.append(tr("Script tidak punya pengecekan codename, flash diblokir"))
    elif not dev.product:
        errors.append(tr("Codename perangkat tidak terbaca, flash diblokir"))
    else:
        try:
            cocok = re.fullmatch(pattern, f"product: {dev.product}") is not None
        except re.error:
            cocok = False
        if not cocok:
            errors.append(tr("Codename tidak cocok: paket untuk '{pattern}', perangkat '{product}'", pattern=pattern, product=dev.product))

    if not port:
        cur_anti = _to_int(src.read_text("images/anti_version.txt"))
        if dev.anti > cur_anti:
            errors.append(tr("Antirollback perangkat ({anti}) lebih tinggi dari paket ({cur}), flash diblokir", anti=dev.anti, cur=cur_anti))

    steps = []
    for s in parsed.steps:
        if isinstance(s, Flash):
            if s.only_if_crc and not dev.crc:
                continue
            if not port and not src.exists(s.file):
                errors.append(tr("File {file} untuk {part} tidak ada di paket", file=s.file, part=s.part))
        steps.append(s)

    # Daftar CRC paket hanya dikirim jika pemotongan file di perangkat ini cocok dengan daftar itu
    notes = []
    final = steps
    dilewati = []
    crc_blok = []
    if not port and dev.crc and not errors and any(isinstance(s, Flash) and s.only_if_crc for s in steps):
        bad = _crc_mismatches(src, steps, dev)
        if not bad:
            notes.append(
                tr("Pemotongan file cocok dengan daftar pemeriksa CRC paket (batas perangkat {batas}). "
                   "Daftar dikirim, bootloader ikut memeriksa.", batas=human(dev.max_download))
            )
        else:
            final = [s for s in steps if not (isinstance(s, Flash) and s.only_if_crc)]
            dilewati = [s.part for s in steps if isinstance(s, Flash) and s.only_if_crc]
            crc_blok.append(("W", tr("CRC TIDAK DIKIRIM: {daftar}", daftar=", ".join(dilewati))))
            crc_blok.append(("P", tr("Sebab: jumlah bagian tidak cocok dengan daftar")))
            # Baris tabel: 'K label<TAB>nilai'. Layar menampilkannya rata kanan seperti bagian info.
            crc_blok.append(("K", tr("CRC pada batas perangkat") + "\t" + human(dev.max_download)))
            crc_blok.append(("K", tr("Berkas") + "\t" + tr("(bagian) daftar · hp")))
            for nama, expected, mine in bad:
                crc_blok.append(("K", nama + "\t" + f"{expected} · {mine}"))
            crc_blok.append(("P", tr("Flash tetap jalan. Bootloader tidak cek tiap bagian saat flash.")))
    return RomPlan(script, rom, final, errors, dev, notes, crc_dilewati=dilewati, crc_blok=crc_blok)


def describe_plan(p, src):
    lines = [
        tr("Paket: {rom}", rom=p.rom),
        tr("Skrip: {script}", script=p.script),
        tr("Perangkat: {product} (serial {serial})", product=p.device.product, serial=p.device.serial),
    ]
    if p.errors:
        lines += ["", tr("TIDAK BISA DIJALANKAN:")] + [f"- {e}" for e in p.errors]
    if p.notes or p.crc_blok:
        lines += ["", tr("CATATAN:")] + p.notes + [t.replace("\t", "  ") for _, t in p.crc_blok]
    lines += ["", tr("Langkah ({n}):", n=len(p.steps))]
    total = 0
    for i, s in enumerate(p.steps, 1):
        text = f"{i}. {describe(s)}"
        if isinstance(s, Flash):
            sz = src.size(s.file)
            total += sz
            text += f" ({human(sz)})"
        lines.append(text)
    lines += ["", tr("Total file yang dikirim: {total}", total=human(total))]
    return "\n".join(lines)


def _guarded(checked, label, log, block):
    log(label)
    try:
        block()
        log("   OK")
    except FbError as e:
        if checked:
            raise FbError(tr("{label} GAGAL: {e}", label=label, e=e)) from e
        log(tr("   Gagal, dilewati (script asli juga tidak mengecek langkah ini): {e}", e=e))


def flash_image(fb, path, part, max_dl, log, kemajuan=None):
    """Kirim satu gambar ke partisi [part]. File biasa yang muat dikirim apa adanya, selain itu dipecah sparse."""
    size = os.path.getsize(path)
    if size <= 0:
        raise FbError(tr("Ukuran file untuk {part} tidak terbaca", part=part))
    try:
        m = sparse.scan(path)
        if not m.is_sparse and size <= max_dl:
            parts = None
        else:
            parts = sparse.plan_parts(m, max_dl)
    except OSError as e:
        raise FbError(str(e)) from e

    if parts is None:
        log(tr("   1 bagian, dikirim apa adanya ({size})", size=human(size)))
        with open(path, "rb") as f:
            fb.download(size, f)
        fb.flash(part)
        if kemajuan:
            kemajuan(size)
        return

    log(tr("   {n} bagian, batas tiap bagian {batas}", n=len(parts), batas=human(max_dl)))
    with open(path, "rb") as fh:
        terkirim = 0
        for i, p in enumerate(parts):
            log(tr("   Kirim bagian {i}/{n} ({size})", i=i + 1, n=len(parts), size=human(p.size)))
            fb.download(p.size, sparse.PartReader(p, fh))
            fb.flash(part)
            terkirim += p.size
            if kemajuan:
                kemajuan(terkirim)


def run_plan(fb, src, plan, log, progres=None):
    """Menjalankan rencana sampai selesai. Langkah yang dicek script berhenti proses jika gagal."""
    dev = plan.device
    total = len(plan.steps)
    # Progres dihitung dari ukuran byte gambar yang dikirim, supaya bar ikut bergerak selama gambar besar.
    total_byte = sum(src.size(s.file) for s in plan.steps if isinstance(s, Flash))
    selesai = 0

    def _lapor(n):
        if progres:
            progres(n, total_byte)

    _lapor(0)
    for idx, step in enumerate(plan.steps):
        tag = f"[{idx + 1}/{total}]"
        if isinstance(step, EraseIfRawOrExt4):
            t = fb.getvar(f"partition-type:{step.part}") or ""
            if t not in step.types:
                log(tr("{tag} Partisi {part} bertipe '{t}', tidak dihapus", tag=tag, part=step.part, t=t))
            else:
                _guarded(True, tr("{tag} {desc} (tipe {t})", tag=tag, desc=describe(step), t=t), log, lambda: fb.erase(step.part))
        elif isinstance(step, Erase):
            _guarded(step.checked, tr("{tag} {desc}", tag=tag, desc=describe(step)), log, lambda: fb.erase(step.part))
        elif isinstance(step, Flash):
            size = src.size(step.file)
            path = src.full(step.file)
            dasar = selesai
            _guarded(
                step.checked,
                tr("{tag} {desc} ({ukuran})", tag=tag, desc=describe(step), ukuran=human(size)),
                log,
                lambda: flash_image(fb, path, step.part, dev.max_download, log,
                                    kemajuan=lambda n: _lapor(dasar + min(n, size))),
            )
            selesai = dasar + size
            _lapor(selesai)
        elif isinstance(step, SetActive):
            # Gagal = berhenti sebelum oem dan reboot
            _guarded(True, tr("{tag} {desc}", tag=tag, desc=describe(step)), log, lambda: fb.set_active(step.slot))
        elif isinstance(step, Oem):
            _guarded(False, tr("{tag} {desc}", tag=tag, desc=describe(step)), log, lambda: fb.oem(step.cmd))
        elif isinstance(step, Reboot):
            _guarded(step.checked, tr("{tag} {desc}", tag=tag, desc=describe(step)), log, lambda: fb.reboot())
    log(tr("Semua langkah selesai."))
