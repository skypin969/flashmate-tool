#!/usr/bin/env python3
"""FLASHMATE-TOOL untuk Termux: menu flash.

Jalankan tanpa argumen untuk membuka menu. Bagian yang bicara ke hp dijalankan
ulang lewat termux-usb (argumen --worker), supaya Termux mendapat izin USB.
"""

import json
import os
import re
import shlex
import subprocess
import sys

import fbusb
import romplan
import verify
from fbusb import FbError
from romscript import FileRomSource, human, list_scripts

SELF = os.path.abspath(__file__)
SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".config", "flashmate-tool", "pengaturan.json")
TARGET_FILE = os.path.join(os.path.dirname(SETTINGS_FILE), "target.json")

# Nama pasar dari codename, sama seperti di Flashmate. Codename yang belum ada di sini tampil apa adanya.
NAMA_PERANGKAT = {"spinel": "Redmi Note 15 4G", "malachite": "Poco X7 5G"}


def mode_uji_aktif():
    """Mode uji seperti di Flashmate: nonaktif (flash sungguhan) jika belum pernah diatur."""
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return bool(json.load(f).get("mode_uji", False))
    except (OSError, ValueError, AttributeError):
        return False


def simpan_mode_uji(on):
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump({"mode_uji": bool(on)}, f)


def ask(prompt):
    return input(prompt).strip()


def list_usb_devices():
    try:
        out = subprocess.run(["termux-usb", "-l"], capture_output=True, text=True).stdout
    except FileNotFoundError as e:
        raise FbError("termux-usb tidak ditemukan. Pasang Termux:API dan paket termux-api (lihat README).") from e
    return list(dict.fromkeys(re.findall(r"/dev/bus/usb/[0-9/]+", out)))


def pick_device():
    devices = list_usb_devices()
    if not devices:
        print("Hp belum terbaca lewat USB.")
        print("Pastikan hp dalam mode fastboot, kabel OTG terpasang rapat, dan kabelnya bisa mengirim data.")
        return None
    if len(devices) == 1:
        return devices[0]
    for i, d in enumerate(devices, 1):
        print(f"{i}. {d}")
    pilih = ask("Pilih nomor perangkat: ")
    if pilih.isdigit() and 1 <= int(pilih) <= len(devices):
        return devices[int(pilih) - 1]
    print("Pilihan tidak valid.")
    return None


def run_worker(args):
    """Menjalankan flashmate.py --worker dengan izin USB dari termux-usb."""
    try:
        dev = pick_device()
    except FbError as e:
        print(f"GAGAL: {e}")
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
    path = ask("Folder paket ROM hasil ekstrak (contoh /sdcard/Download/ROM): ").strip("'\" ")
    path = os.path.expanduser(path)
    if not os.path.isdir(path):
        print("Folder tidak ditemukan.")
        return
    src = FileRomSource(path)
    scripts = list_scripts(src)
    if not scripts:
        print("Tidak ada script flash (flash_all.sh) di folder ini. Pastikan paket sudah diekstrak.")
        return
    print(f"Script dipilih otomatis: {scripts[0]}")
    print("Memeriksa file (CRC dan vbmeta). Ini bisa lama untuk file besar.")
    try:
        result = verify.verify_rom(src, scripts[0], log=lambda m: print("\n" + m), progress=show_progress)
    except OSError as e:
        print(f"\nGAGAL memeriksa file: {e}")
        return
    print()
    state.folder = src.root
    state.script = scripts[0]
    state.blocked = result.blocked
    if result.blocked:
        print("FLASH DIBLOKIR: ada file korup atau hilang.")
    else:
        print("Pemeriksaan selesai. Folder siap dipakai.")


def simpan_target(dev):
    """Dipanggil worker setelah hp terbaca: codename dan serial disimpan supaya menu bisa menampilkannya."""
    try:
        os.makedirs(os.path.dirname(TARGET_FILE), exist_ok=True)
        with open(TARGET_FILE, "w", encoding="utf-8") as f:
            json.dump({"product": dev.product, "serial": dev.serial}, f)
    except OSError as e:
        print(f"Catatan: hasil cek tidak bisa disimpan untuk menu ({e}).")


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


def menu_pengaturan():
    """Pengaturan MODE UJI, seperti layar MODE UJI di Flashmate. Pilihan disimpan dan dipakai saat JALANKAN."""
    print("\n=== PENGATURAN: MODE UJI ===")
    print(f"Sekarang: {'AKTIF' if mode_uji_aktif() else 'NONAKTIF'}")
    print("1. AKTIF: hanya memeriksa dan menulis langkah di log. Tidak ada data yang dikirim ke hp target.")
    print("2. NONAKTIF: flash sungguhan, semua data akan dikirim ke hp target.")
    print("0. Kembali")
    print("Pilih mode, sebelum menjalankan.")
    pilih = ask("Pilih: ")
    if pilih not in ("1", "2"):
        return
    try:
        simpan_mode_uji(pilih == "1")
    except OSError as e:
        print(f"GAGAL menyimpan pengaturan: {e}")
        return
    print("Mode uji: AKTIF" if pilih == "1" else "Mode uji: NONAKTIF")


def jalankan_rom(state):
    """JALANKAN seperti di Flashmate: mode uji memakai konfirmasi biasa, flash sungguhan memakai FLASH."""
    if not state.folder:
        print("Pilih folder ROM dulu (menu 1).")
        return
    if state.blocked:
        print("Flash tidak bisa dijalankan karena ada file korup atau hilang. Pilih folder ROM lagi.")
        return
    if mode_uji_aktif():
        if ask("Mode uji: tidak ada data yang dikirim ke perangkat. Lanjutkan? Ketik YA (ketik lain untuk batal): ") == "YA":
            run_worker(["rom-run", state.folder, "uji"])
        else:
            print("Mode uji dibatalkan.")
        return
    print("Flash bisa menghapus data, jadi cadangkan dulu, sebelum melakukan flashing rom. "
          "Selama flashing rom berjalan, hp yang menjalankan Termux tidak boleh mati layarnya, ditutup, "
          "atau ditekan tombolnya.")
    if ask("Ketik FLASH untuk flash sungguhan (ketik lain untuk batal): ") == "FLASH":
        run_worker(["rom-run", state.folder, "flash"])
    else:
        print("Flash dibatalkan.")


def menu_fastboot_rom():
    state = RomState()
    # Begitu menu ini dibuka, hp langsung dicek dalam mode fastboot
    cek_fastboot(state)
    while True:
        print("\n=== FLASH FASTBOOT ROM ===")
        if state.target:
            print(f"Nama perangkat: {NAMA_PERANGKAT.get(state.target['product'], state.target['product'])}")
            print(f"Codename: {state.target['product']}")
        else:
            print("Target belum dicek")
        if state.folder:
            print(f"Folder : {state.folder}")
            print("Status : DIBLOKIR (ada file korup atau hilang)" if state.blocked else "Status : siap")
        print("1. Pilih folder ROM (file diperiksa otomatis)")
        print("2. Cek hp dalam mode fastboot")
        print("3. Pengaturan")
        print("4. Jalankan")
        print("0. Kembali")
        pilih = ask("Pilih: ")
        if pilih == "1":
            pilih_folder(state)
        elif pilih == "2":
            cek_fastboot(state)
        elif pilih == "3":
            menu_pengaturan()
        elif pilih == "4":
            jalankan_rom(state)
        elif pilih == "0":
            return
        else:
            print("Pilihan tidak ada.")


def main_menu():
    while True:
        print("\n=== FLASHMATE-TOOL ===")
        print("1. FLASH FASTBOOT ROM")
        print("2. FLASH FILE IMG (belum dibuat)")
        print("3. ADB SIDELOAD (belum dibuat)")
        print("4. KIRIM FILE (belum dibuat)")
        print("0. Keluar")
        pilih = ask("Pilih: ")
        if pilih == "1":
            menu_fastboot_rom()
        elif pilih == "0":
            return
        elif pilih in ("2", "3", "4"):
            print("Menu ini belum dibuat.")
        else:
            print("Pilihan tidak ada.")


def worker_main(args):
    """Dijalankan di dalam termux-usb: membuka perangkat lalu mengerjakan satu perintah."""
    try:
        fb = fbusb.open_fastboot()
    except FbError as e:
        print(f"GAGAL: {e}")
        return 1
    try:
        if args[:1] == ["rom-info"]:
            dev = romplan.read_device(fb)
            simpan_target(dev)
            print(f"Codename: {dev.product or '-'}")
            print(f"Serial: {dev.serial or '-'}")
            print(f"Batas kiriman hp: {human(dev.max_download)}")
            print(f"Antirollback perangkat: {dev.anti}")
            print(f"Status CRC: {'aktif' if dev.crc else 'tidak aktif'}")
            return 0
        if args[:1] == ["rom-run"] and len(args) == 3 and args[2] in ("uji", "flash"):
            folder, mode = args[1], args[2]
            src = FileRomSource(folder)
            scripts = list_scripts(src)
            if not scripts:
                print("Script flash (flash_all.sh) tidak ditemukan.")
                return 1
            dev = romplan.read_device(fb)
            plan = romplan.build_plan(src, scripts[0], dev, folder)
            print(romplan.describe_plan(plan, src))
            if plan.errors:
                print("Rencana tidak dijalankan karena ada error di atas.")
                return 1
            romplan.run_plan(fb, src, plan, dry=(mode == "uji"), log=print)
            return 0
        print("Perintah worker tidak dikenal.")
        return 2
    except FbError as e:
        print(f"GAGAL: {e}")
        return 1
    finally:
        fb.close()


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "--worker":
            sys.exit(worker_main(sys.argv[2:]))
        main_menu()
    except (KeyboardInterrupt, EOFError):
        print("\nKeluar.")
