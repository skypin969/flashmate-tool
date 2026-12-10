"""Script flash ROM dan model langkahnya (port dari bagian parsing RomFlasher.kt)."""

import os
import re
from dataclasses import dataclass, field

from i18n import tr

ROM_SCRIPTS = ["flash_all.sh", "flash_all_except_data_storage.sh", "flash_all_except_storage.sh"]
CHECK_FAIL = "if [ $? -ne 0 ]"


class FileRomSource:
    """Paket ROM dari folder biasa. Path relatif, contoh 'images/boot.img'."""

    def __init__(self, root):
        self.root = os.path.abspath(root)

    def full(self, path):
        return os.path.join(self.root, path)

    def exists(self, path):
        return os.path.isfile(self.full(path))

    def size(self, path):
        return os.path.getsize(self.full(path)) if self.exists(path) else 0

    def open(self, path):
        return open(self.full(path), "rb")

    def read_text(self, path):
        if not self.exists(path):
            return None
        with open(self.full(path), encoding="utf-8", errors="replace") as f:
            return f.read()


def list_scripts(src):
    return [s for s in ROM_SCRIPTS if src.exists(s)]


@dataclass
class Erase:
    part: str
    checked: bool


@dataclass
class EraseIfRawOrExt4:
    """Hapus hanya jika tipe partisi termasuk [types] (raw atau ext4)."""
    part: str
    types: set = field(default_factory=set)


@dataclass
class Flash:
    part: str
    file: str
    checked: bool
    only_if_crc: bool


@dataclass
class SetActive:
    slot: str


@dataclass
class Oem:
    cmd: str


@dataclass
class Reboot:
    checked: bool


def describe(step):
    if isinstance(step, Erase):
        return tr("Hapus partisi {part}", part=step.part)
    if isinstance(step, EraseIfRawOrExt4):
        return tr("Hapus partisi {part} (hanya jika tipenya {tipe})", part=step.part, tipe=tr(" atau ").join(sorted(step.types)))
    if isinstance(step, Flash):
        text = tr("Tulis {part} dari {file}", part=step.part, file=step.file)
        return text + tr(" (hanya jika CRC aktif)") if step.only_if_crc else text
    if isinstance(step, SetActive):
        return tr("Pilih slot aktif {slot}", slot=step.slot)
    if isinstance(step, Oem):
        return tr("Perintah oem {cmd}", cmd=step.cmd)
    if isinstance(step, Reboot):
        return tr("Reboot perangkat")
    return str(step)


@dataclass
class ParsedScript:
    product_regex: object
    steps: list
    errors: list


_PART_RE = re.compile(r"partition-type:([A-Za-z0-9_.-]+)")
_TYPE_RE = re.compile(r'grep[^"]*"\^?partition-type:[A-Za-z0-9_.-]+: *([A-Za-z0-9]+)"')
_PRODUCT_RE = re.compile(r'grep(?: -E)? "([^"]*)"')
_IMG_RE = re.compile(r"images/([^\s`\"';]+)")


def parse_script(text):
    """Membaca flash_all.sh dan mengubahnya menjadi daftar langkah."""
    lines = [line.strip() for line in text.splitlines()]
    product_regex = None
    steps = []
    errors = []
    part_type_steps = {}
    skip_block = False
    crc_block = False

    for idx, line in enumerate(lines):
        if not line or line.startswith("#"):
            continue
        if line == "fi":
            skip_block = False
            crc_block = False
            continue
        # Pengecekan tipe partisi dibaca juga di dalam blok yang dilewati
        if line.startswith("fastboot") and "getvar partition-type:" in line:
            m = _PART_RE.search(line)
            part = m.group(1) if m else None
            t = _TYPE_RE.search(line)
            typ = t.group(1) if t else None
            if part:
                step = part_type_steps.get(part)
                if step is None:
                    step = EraseIfRawOrExt4(part, set())
                    part_type_steps[part] = step
                    steps.append(step)
                if typ:
                    step.types.add(typ)
                else:
                    step.types.update(["raw", "ext4"])
            skip_block = True
            continue
        if skip_block or not line.startswith("fastboot"):
            continue

        if "getvar product" in line:
            m = _PRODUCT_RE.search(line)
            product_regex = m.group(1) if m else None
        elif "getvar crc" in line:
            crc_block = True
        elif "getvar" in line:
            pass
        else:
            nxt = next((x for x in lines[idx + 1:] if x and not x.startswith("#")), None)
            checked = nxt is not None and nxt.startswith(CHECK_FAIL)
            body = line[len("fastboot"):].replace("$*", "").split("||")[0].strip().rstrip(";").strip()
            tok = re.split(r"\s+", body)
            cmd = tok[0]
            if cmd == "flash":
                m = _IMG_RE.search(body)
                if len(tok) >= 2 and m:
                    steps.append(Flash(tok[1], "images/" + m.group(1), checked, crc_block))
                else:
                    errors.append(line)
            elif cmd == "erase":
                if len(tok) >= 2:
                    steps.append(Erase(tok[1], checked))
                else:
                    errors.append(line)
            elif cmd == "set_active":
                if len(tok) >= 2:
                    steps.append(SetActive(tok[1]))
                else:
                    errors.append(line)
            elif cmd == "oem":
                steps.append(Oem(body[len("oem"):].strip()))
            elif cmd == "reboot":
                steps.append(Reboot(checked))
            else:
                errors.append(line)
    return ParsedScript(product_regex, steps, errors)


def human(b):
    if b >= 1 << 30:
        return f"{b / 1073741824:.2f} GB"
    if b >= 1 << 20:
        return f"{b / 1048576:.1f} MB"
    if b >= 1 << 10:
        return f"{b / 1024:.1f} KB"
    return f"{b} B"
