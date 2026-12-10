#!/usr/bin/env python3
"""FLASHMATE-TOOL untuk Termux: menu flash.

Jalankan tanpa argumen untuk membuka menu. Bagian yang bicara ke hp dijalankan
ulang lewat termux-usb (argumen --worker), supaya Termux mendapat izin USB.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys

from i18n import tr
import fbusb
import romplan
import verify
from fbusb import FbError
from romscript import FileRomSource, human, list_scripts

SELF = os.path.abspath(__file__)
TARGET_FILE = os.path.join(os.path.expanduser("~"), ".config", "flashmate-tool", "target.json")

# Nama pasar dari codename, sama seperti di Flashmate. Codename yang belum ada di sini tampil apa adanya.
NAMA_PERANGKAT = {"spinel": "Redmi Note 15 4G", "malachite": "Poco X7 5G"}


def ask(prompt):
    return input(prompt).strip()


# Tampilan menu mengikuti mockup: lebar 52 kolom. Warna ANSI hanya dipakai jika keluaran berupa terminal.
LEBAR = 52


def lebar_menu():
    """Lebar menu utama: jumlah kolom yang tampil di Termux, paling besar LEBAR (52).
    Dibaca ulang tiap menu digambar, jadi ikut berubah saat huruf dicubit."""
    kolom = shutil.get_terminal_size(fallback=(LEBAR, 24)).columns
    return max(30, min(LEBAR, kolom))
ORANYE = "1;38;5;208"
BIRU = "96"
ABU = "90"
TEBAL = "1"


def warna(teks, kode):
    if not sys.stdout.isatty():
        return teks
    return f"\033[{kode}m{teks}\033[0m"


def tampilkan_judul(teks):
    print()
    print(warna(teks, ORANYE))
    print(warna("─" * LEBAR, ABU))


def tampilkan_pilihan(nomor, teks, catatan=""):
    awal = warna(f"{nomor}.", BIRU) + " " * (3 - len(nomor) - 1)
    print(awal + teks + (f" {warna(catatan, ABU)}" if catatan else ""))


def tampilkan_judul_menu_utama():
    """Judul menu utama seperti mockup V1: FLASHMATE di kiri, TOOL di kanan, garis oranye."""
    kiri, kanan = "FLASHMATE", "TOOL"
    print(warna(kiri, ORANYE) + " " * (lebar_menu() - len(kiri) - len(kanan)) + warna(kanan, TEBAL))
    print(warna("━" * lebar_menu(), ORANYE))
    print()


def tampilkan_baris_menu_utama(nomor, teks):
    """Satu baris menu: nomor oranye, teks tebal, panah di kolom terakhir."""
    spasi = " " * (lebar_menu() - len(nomor) - 2 - len(teks) - 1)
    print(warna(nomor, ORANYE) + "  " + warna(teks, TEBAL) + spasi + warna("\uf054", ABU))


def bersihkan_layar():
    """Mengosongkan layar sebelum menu digambar ulang, supaya yang tampil hanya menu."""
    if sys.stdout.isatty():
        sys.stdout.write("\033[H\033[2J\033[3J")
        sys.stdout.flush()


def jeda():
    """Menahan hasil aksi di layar sampai Enter ditekan, sebelum menu digambar ulang."""
    ask(tr("\nTekan Enter untuk kembali ke menu..."))


def tampilkan_kartu(baris):
    """Kartu dengan tepi, lebar 52 kolom. baris = daftar pasangan (label, nilai)."""
    dalam = LEBAR - 2
    print(warna("┌" + "─" * dalam + "┐", ABU))
    for label, nilai in baris:
        kiri = f" {tr(label):<16}"
        batas = dalam - len(kiri)
        if len(nilai) > batas:
            nilai = "…" + nilai[-(batas - 1):]
        spasi = " " * (batas - len(nilai))
        print(warna("│", ABU) + warna(kiri, ABU) + warna(nilai, TEBAL) + spasi + warna("│", ABU))
    print(warna("└" + "─" * dalam + "┘", ABU))


def list_usb_devices():
    try:
        out = subprocess.run(["termux-usb", "-l"], capture_output=True, text=True).stdout
    except FileNotFoundError as e:
        raise FbError(tr("termux-usb tidak ditemukan. Pasang Termux:API dan paket termux-api (lihat README).")) from e
    return list(dict.fromkeys(re.findall(r"/dev/bus/usb/[0-9/]+", out)))


def pick_device():
    devices = list_usb_devices()
    if not devices:
        print(tr("Hp belum terbaca lewat USB."))
        print(tr("Pastikan hp dalam mode fastboot, kabel OTG terpasang rapat, dan kabelnya bisa mengirim data."))
        return None
    if len(devices) == 1:
        return devices[0]
    for i, d in enumerate(devices, 1):
        print(f"{i}. {d}")
    pilih = ask(tr("Pilih nomor perangkat: "))
    if pilih.isdigit() and 1 <= int(pilih) <= len(devices):
        return devices[int(pilih) - 1]
    print(tr("Pilihan tidak valid."))
    return None


def run_worker(args):
    """Menjalankan flashmate.py --worker dengan izin USB dari termux-usb."""
    try:
        dev = pick_device()
    except FbError as e:
        print(tr("GAGAL: {e}", e=e))
        return
    if dev is None:
        return
    cmd = " ".join([f"python3 {shlex.quote(SELF)} --worker"] + [shlex.quote(a) for a in args])
    subprocess.run(["termux-usb", "-r", "-E", "-e", cmd, dev])


class RomState:
    def __init__(self):
        self.folder = None
        self.script = None
        self.blocked = False
        self.target = None


def show_progress(name, done, size):
    pct = int(done * 100 / size) if size else 100
    print(f"\r  {name}: {pct}%", end="", flush=True)


def pilih_folder(state):
    path = ask(tr("Folder paket ROM hasil ekstrak (contoh /sdcard/Download/ROM): ")).strip("'\" ")
    path = os.path.expanduser(path)
    if not os.path.isdir(path):
        print(tr("Folder tidak ditemukan."))
        return
    src = FileRomSource(path)
    scripts = list_scripts(src)
    if not scripts:
        print(tr("Tidak ada script flash (flash_all.sh) di folder ini. Pastikan paket sudah diekstrak."))
        return
    print(tr("Script dipilih otomatis: {nama}", nama=scripts[0]))
    print(tr("Memeriksa file (CRC dan vbmeta). Ini bisa lama untuk file besar."))
    try:
        result = verify.verify_rom(src, scripts[0], log=lambda m: print("\n" + m), progress=show_progress)
    except OSError as e:
        print("\n" + tr("GAGAL memeriksa file: {e}", e=e))
        return
    print()
    state.folder = src.root
    state.script = scripts[0]
    state.blocked = result.blocked
    if result.blocked:
        print(tr("FLASH DIBLOKIR: ada file korup atau hilang."))
    else:
        print(tr("Pemeriksaan selesai. Folder siap dipakai."))


def simpan_target(dev):
    """Dipanggil worker setelah hp terbaca: codename dan serial disimpan supaya menu bisa menampilkannya."""
    try:
        os.makedirs(os.path.dirname(TARGET_FILE), exist_ok=True)
        with open(TARGET_FILE, "w", encoding="utf-8") as f:
            json.dump({"product": dev.product, "serial": dev.serial}, f)
    except OSError as e:
        print(tr("Catatan: hasil cek tidak bisa disimpan untuk menu ({e}).", e=e))


def baca_target():
    try:
        with open(TARGET_FILE, encoding="utf-8") as f:
            d = json.load(f)
        product = str(d.get("product", "")).strip()
    except (OSError, ValueError, AttributeError):
        return None
    if not product:
        return None
    return {"product": product, "serial": str(d.get("serial", "")).strip()}


def hapus_target():
    try:
        os.remove(TARGET_FILE)
    except OSError:
        pass


def cek_fastboot(state):
    """Cek hp dalam mode fastboot. Hasil dibaca dari file, jadi data lama tidak terbawa jika cek gagal."""
    hapus_target()
    run_worker(["rom-info"])
    state.target = baca_target()


def jalankan_rom(state):
    """JALANKAN: flash sungguhan, hanya setelah pengguna mengetik FLASH."""
    if not state.folder:
        print(tr("Pilih folder ROM dulu (menu 1)."))
        return
    if state.blocked:
        print(tr("Flash tidak bisa dijalankan karena ada file korup atau hilang. Pilih folder ROM lagi."))
        return
    print(tr("Flash bisa menghapus data, jadi cadangkan dulu, sebelum melakukan flashing rom. "
             "Selama flashing rom berjalan, hp yang menjalankan Termux tidak boleh mati layarnya, ditutup, "
             "atau ditekan tombolnya."))
    if ask(tr("Ketik FLASH untuk flash sungguhan (ketik lain untuk batal): ")) == "FLASH":
        run_worker(["rom-run", state.folder])
    else:
        print(tr("Flash dibatalkan."))


def menu_fastboot_rom():
    state = RomState()
    # Begitu menu ini dibuka, hp langsung dicek dalam mode fastboot
    bersihkan_layar()
    cek_fastboot(state)
    jeda()
    while True:
        bersihkan_layar()
        tampilkan_judul("FLASH FASTBOOT ROM")
        baris = []
        if state.target:
            kode = state.target["product"]
            baris.append(("Nama perangkat", NAMA_PERANGKAT.get(kode, kode)))
            baris.append(("Codename", kode))
        else:
            baris.append(("Nama perangkat", tr("belum dicek")))
        if state.folder:
            baris.append(("Folder", state.folder))
            baris.append(("Status", tr("DIBLOKIR: file korup/hilang") if state.blocked else tr("siap")))
        tampilkan_kartu(baris)
        print()
        tampilkan_pilihan("1", tr("Pilih folder ROM"))
        print(" " * 3 + warna(tr("file diperiksa otomatis"), ABU))
        tampilkan_pilihan("2", tr("Cek hp dalam mode fastboot"))
        tampilkan_pilihan("3", tr("Jalankan"))
        print()
        tampilkan_pilihan("0", tr("Kembali"))
        print(warna("─" * LEBAR, ABU))
        pilih = ask(tr("Pilih: "))
        if pilih == "1":
            pilih_folder(state)
            jeda()
        elif pilih == "2":
            cek_fastboot(state)
            jeda()
        elif pilih == "3":
            jalankan_rom(state)
            jeda()
        elif pilih == "0":
            return
        else:
            print(tr("Pilihan tidak ada."))
            jeda()


MENU_UTAMA = [
    ("1", "FLASH FASTBOOT ROM"),
    ("2", "FLASH FILE IMG"),
    ("3", "ADB SIDELOAD"),
    ("4", "KIRIM FILE"),
    ("0", "Keluar"),
]


def main_menu():
    while True:
        bersihkan_layar()
        tampilkan_judul_menu_utama()
        for i, (nomor, teks) in enumerate(MENU_UTAMA):
            if i:
                print(warna("─" * lebar_menu(), ABU))
            tampilkan_baris_menu_utama(nomor, tr(teks))
        print(warna("━" * lebar_menu(), ORANYE))
        print()
        pilih = ask(tr("Pilih: "))
        if pilih == "1":
            menu_fastboot_rom()
        elif pilih == "0":
            return
        elif pilih in ("2", "3", "4"):
            print(tr("Menu ini belum dibuat."))
            jeda()
        else:
            print(tr("Pilihan tidak ada."))
            jeda()


def worker_main(args):
    """Dijalankan di dalam termux-usb: membuka perangkat lalu mengerjakan satu perintah."""
    try:
        fb = fbusb.open_fastboot()
    except FbError as e:
        print(tr("GAGAL: {e}", e=e))
        return 1
    try:
        if args[:1] == ["rom-info"]:
            dev = romplan.read_device(fb)
            simpan_target(dev)
            print(tr("Codename: {kode}", kode=dev.product or "-"))
            print(tr("Serial: {serial}", serial=dev.serial or "-"))
            print(tr("Batas kiriman hp: {batas}", batas=human(dev.max_download)))
            print(tr("Antirollback perangkat: {anti}", anti=dev.anti))
            print(tr("Status CRC: {status}", status=tr("aktif") if dev.crc else tr("tidak aktif")))
            return 0
        if args[:1] == ["rom-run"] and len(args) == 2:
            folder = args[1]
            src = FileRomSource(folder)
            scripts = list_scripts(src)
            if not scripts:
                print(tr("Script flash (flash_all.sh) tidak ditemukan."))
                return 1
            dev = romplan.read_device(fb)
            plan = romplan.build_plan(src, scripts[0], dev, folder)
            print(romplan.describe_plan(plan, src))
            if plan.errors:
                print(tr("Rencana tidak dijalankan karena ada error di atas."))
                return 1
            romplan.run_plan(fb, src, plan, log=print)
            return 0
        print(tr("Perintah worker tidak dikenal."))
        return 2
    except FbError as e:
        print(tr("GAGAL: {e}", e=e))
        return 1
    finally:
        fb.close()


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "--worker":
            sys.exit(worker_main(sys.argv[2:]))
        main_menu()
    except (KeyboardInterrupt, EOFError):
        print("\n" + tr("Keluar."))
