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
HOME = os.path.expanduser("~")
TARGET_FILE = os.path.join(HOME, ".config", "flashmate-tool", "target.json")
# Tanda rencana flash yang error. Dibuat worker, dihapus sebelum setiap JALANKAN.
RENCANA_GAGAL_FILE = os.path.join(HOME, ".config", "flashmate-tool", "rencana-gagal")
# Penyimpanan bersama HP, dibuat oleh termux-setup-storage (sama seperti SKYTOOL)
STORAGE_HP = os.path.join(HOME, "storage", "shared")
# Folder ROM dikenali dari isinya: harus ada folder images dan script flash_all.sh
SCRIPT_ROM = "flash_all.sh"

# Nama pasar dari codename, sama seperti di Flashmate. Codename yang belum ada di sini tampil apa adanya.
NAMA_PERANGKAT = {"spinel": "Redmi Note 15 4G", "malachite": "Poco X7 5G"}


def ask(prompt):
    return input(prompt).strip()


# Lebar maksimal tampilan 52 kolom. Semua layar memakai lebar_menu(): ikut jumlah kolom Termux.
# Warna ANSI hanya dipakai jika keluaran berupa terminal.
LEBAR = 52


def lebar_menu():
    """Lebar menu utama: jumlah kolom yang tampil di Termux, paling besar LEBAR (52).
    Dibaca ulang tiap menu digambar, jadi ikut berubah saat huruf dicubit."""
    kolom = shutil.get_terminal_size(fallback=(LEBAR, 24)).columns
    return max(30, min(LEBAR, kolom))


ORANYE = "1;38;5;208"
ABU = "90"
TEBAL = "1"


def warna(teks, kode):
    if not sys.stdout.isatty():
        return teks
    return f"\033[{kode}m{teks}\033[0m"


def tampilkan_judul_menu_utama():
    """Judul menu utama seperti mockup V1: FLASHMATE di kiri, TOOL di kanan, garis oranye."""
    kiri, kanan = "FLASHMATE", "TOOL"
    print(warna(kiri, ORANYE) + " " * (lebar_menu() - len(kiri) - len(kanan)) + warna(kanan, TEBAL))
    print(warna("━" * lebar_menu(), ORANYE))
    print()


def tampilkan_baris_menu_utama(nomor, teks):
    """Satu baris menu: nomor oranye, teks tebal, panah di kolom terakhir."""
    spasi = " " * (lebar_menu() - len(nomor) - 2 - len(teks) - 1)
    print(warna(nomor, ORANYE) + "  " + warna(teks, TEBAL) + spasi + warna("", ABU))


def bersihkan_layar():
    """Mengosongkan layar sebelum menu digambar ulang, supaya yang tampil hanya menu."""
    if sys.stdout.isatty():
        sys.stdout.write("\033[H\033[2J\033[3J")
        sys.stdout.flush()


def jeda():
    """Menahan hasil aksi di layar sampai Enter ditekan, sebelum menu digambar ulang."""
    ask(tr("\nTekan Enter untuk kembali ke menu..."))


def garis_abu():
    print(warna("─" * lebar_menu(), ABU))


def garis_oranye():
    print(warna("━" * lebar_menu(), ORANYE))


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
        self.plan_blocked = False
        self.target = None


def show_progress(name, done, size):
    pct = int(done * 100 / size) if size else 100
    print(f"\r  {name}: {pct}%", end="", flush=True)


def jalur_tampil(jalur):
    """Jalur di layar: /storage/emulated/0/... tampil sebagai /sdcard/..., seperti di mockup."""
    awalan = "/storage/emulated/0/"
    if jalur.startswith(awalan):
        return "/sdcard/" + jalur[len(awalan):]
    return jalur


def adalah_folder_rom(jalur):
    """Folder ROM: ada folder images dan script flash_all.sh di dalamnya."""
    return os.path.isfile(os.path.join(jalur, SCRIPT_ROM)) and os.path.isdir(os.path.join(jalur, "images"))


def cari_folder_rom():
    """Daftar folder ROM di penyimpanan HP, dicari seperti SKYTOOL: seluruh penyimpanan dibaca,
    folder Android dilewati, dan symlink tidak diikuti. None jika penyimpanan belum bisa dibaca."""
    if not os.path.isdir(STORAGE_HP):
        return None
    akar = os.path.realpath(STORAGE_HP)
    hasil = []
    for dirpath, dirnames, _ in os.walk(akar):
        dirnames[:] = [d for d in dirnames if d != "Android"]
        if adalah_folder_rom(dirpath):
            hasil.append(dirpath)
    return sorted(hasil)


def reset_folder(state):
    """Pilihan folder dihapus. Dipakai jika memilih folder gagal."""
    state.folder = None
    state.script = None
    state.blocked = False
    state.plan_blocked = False


def tampilkan_header_rom():
    kiri, kanan = "FLASHMATE", "FLASH FASTBOOT ROM"
    print(warna(kiri, ORANYE) + " " * (lebar_menu() - len(kiri) - len(kanan)) + warna(kanan, TEBAL))
    garis_oranye()


def tampilkan_info(label, nilai):
    """Satu baris info: label abu-abu di kiri, nilai tebal di kanan."""
    kiri = tr(label)
    batas = lebar_menu() - len(kiri) - 1
    if len(nilai) > batas:
        nilai = "…" + nilai[-(batas - 1):]
    print(warna(kiri, ABU) + " " * (lebar_menu() - len(kiri) - len(nilai)) + warna(nilai, TEBAL))


def tampilkan_item(nomor, teks, catatan=""):
    """Satu pilihan: nomor oranye, teks tebal, catatan abu-abu di bawahnya jika ada."""
    print(warna(nomor, ORANYE) + "  " + warna(teks, TEBAL))
    if catatan:
        batas = lebar_menu() - 3
        if len(catatan) > batas:
            catatan = "…" + catatan[-(batas - 1):]
        print("   " + warna(catatan, ABU))


def status_rom(state):
    if state.plan_blocked:
        return tr("DIBLOKIR: rencana error")
    if state.blocked:
        return tr("DIBLOKIR: file korup/hilang")
    return tr("siap")


def tampilkan_menu_rom(state):
    bersihkan_layar()
    tampilkan_header_rom()
    if state.target:
        kode = state.target["product"]
        tampilkan_info("Nama perangkat", NAMA_PERANGKAT.get(kode, kode))
        tampilkan_info("Codename", kode)
    else:
        tampilkan_info("Nama perangkat", tr("belum dicek"))
    if state.folder:
        tampilkan_info("Folder", jalur_tampil(state.folder))
        tampilkan_info("Status", status_rom(state))
    garis_abu()
    tampilkan_item("1", tr("Pilih folder ROM"), tr("file diperiksa otomatis"))
    garis_abu()
    tampilkan_item("2", tr("Cek hp dalam mode fastboot"))
    garis_abu()
    tampilkan_item("3", tr("Jalankan"))
    garis_abu()
    tampilkan_item("0", tr("Kembali"))
    garis_oranye()


def jeda_rom():
    """Hasil aksi tampil, lalu Enter untuk kembali ke menu. Gaya layar Pemasangan."""
    print(warna(tr("Tekan Enter untuk kembali ke menu..."), ABU))
    garis_oranye()
    ask("")


def pilih_folder(state):
    """Daftar folder ROM di penyimpanan HP. Nomor dipilih, lalu paket diperiksa."""
    kandidat = cari_folder_rom()
    bersihkan_layar()
    tampilkan_header_rom()
    if kandidat is None:
        garis_abu()
        print(tr("Akses penyimpanan HP belum ada. Jalankan ulang perintah awal, lalu izinkan akses penyimpanan."))
        return
    tampilkan_info("Dicari di", tr("penyimpanan HP"))
    tampilkan_info("Folder ROM", tr("{n} ditemukan", n=len(kandidat)))
    garis_abu()
    for i, jalur in enumerate(kandidat, 1):
        tampilkan_item(str(i), os.path.basename(jalur), jalur_tampil(jalur))
        garis_abu()
    tampilkan_item("0", tr("Kembali"))
    garis_oranye()
    if not kandidat:
        garis_abu()
        print(tr("Tidak ada folder ROM di penyimpanan HP. Folder ROM harus berisi folder images dan flash_all.sh. "
                 "Ekstrak paket ROM dulu, lalu pilih 1 lagi."))
        return
    pilih = ask(tr("Pilih: "))
    if pilih in ("", "0"):
        return
    garis_abu()
    if not pilih.isdigit() or not 1 <= int(pilih) <= len(kandidat):
        print(tr("Pilihan tidak ada."))
        return
    jalur = kandidat[int(pilih) - 1]
    if not adalah_folder_rom(jalur):
        reset_folder(state)
        print(tr("Folder tidak ditemukan. Pilihan folder sebelumnya dihapus. Pilih folder ROM lagi."))
        return
    periksa_folder(state, jalur)


def periksa_folder(state, jalur):
    src = FileRomSource(jalur)
    scripts = list_scripts(src)
    if not scripts:
        reset_folder(state)
        print(tr("Tidak ada script flash (flash_all.sh) di folder ini. Pastikan paket sudah diekstrak."))
        return
    print(tr("Script dipilih otomatis: {nama}", nama=scripts[0]))
    print(tr("Memeriksa file (CRC dan vbmeta). Ini bisa lama untuk file besar."))
    try:
        result = verify.verify_rom(src, scripts[0], log=lambda m: print("\n" + m), progress=show_progress)
    except OSError as e:
        reset_folder(state)
        print("\n" + tr("GAGAL memeriksa file: {e}", e=e))
        return
    print()
    state.folder = jalur
    state.script = scripts[0]
    state.blocked = result.blocked
    state.plan_blocked = False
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


def tandai_rencana_gagal():
    """Dipanggil worker kalau rencana punya error. Menu lalu mematikan JALANKAN sampai folder dipilih lagi."""
    try:
        os.makedirs(os.path.dirname(RENCANA_GAGAL_FILE), exist_ok=True)
        with open(RENCANA_GAGAL_FILE, "w", encoding="utf-8"):
            pass
    except OSError:
        pass


def hapus_rencana_gagal():
    try:
        os.remove(RENCANA_GAGAL_FILE)
    except OSError:
        pass


def cek_fastboot(state):
    """Cek hp dalam mode fastboot. Hasil dibaca dari file, jadi data lama tidak terbawa jika cek gagal."""
    hapus_target()
    run_worker(["rom-info"])
    state.target = baca_target()


def sama_perangkat(dev, product, serial):
    """Hp yang dicek worker harus sama dengan hasil cek di menu (codename, dan serial jika ada)."""
    if (dev.product or "") != product:
        return False
    if serial and (dev.serial or "") != serial:
        return False
    return True


def jalankan_rom(state):
    """JALANKAN: flash sungguhan. Syarat: hp sudah dicek, rencana tidak error, folder dipilih, lalu y/n."""
    if not state.target:
        print(tr("HP belum dicek. Sambungkan HP dalam mode fastboot, lalu pilih 2 (cek hp)."))
        return
    if state.plan_blocked:
        print(tr("JALANKAN dimatikan sampai folder ROM dipilih lagi (menu 1)."))
        return
    if not state.folder:
        print(tr("Pilih folder ROM dulu (menu 1)."))
        return
    if state.blocked:
        print(tr("Flash tidak bisa dijalankan karena ada file korup atau hilang. Pilih folder ROM lagi."))
        return
    print(tr("Flash bisa menghapus data, jadi cadangkan dulu, sebelum melakukan flashing rom. "
             "Selama flashing rom berjalan, hp yang menjalankan Termux tidak boleh mati layarnya, ditutup, "
             "atau ditekan tombolnya."))
    if ask(tr("Lanjutkan flash? (y/n) [n]: ")).lower() not in ("y", "ya"):
        print(tr("Flash dibatalkan."))
        return
    hapus_rencana_gagal()
    run_worker(["rom-run", state.folder, state.target["product"], state.target["serial"]])
    if os.path.exists(RENCANA_GAGAL_FILE):
        state.plan_blocked = True


def menu_fastboot_rom():
    state = RomState()
    # Begitu menu ini dibuka, hp langsung dicek dalam mode fastboot
    bersihkan_layar()
    cek_fastboot(state)
    jeda_rom()
    while True:
        tampilkan_menu_rom(state)
        pilih = ask(tr("Pilih: "))
        if pilih == "0":
            return
        if pilih == "1":
            pilih_folder(state)
        elif pilih == "2":
            garis_abu()
            cek_fastboot(state)
        elif pilih == "3":
            garis_abu()
            jalankan_rom(state)
        else:
            garis_abu()
            print(tr("Pilihan tidak ada."))
        jeda_rom()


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
        if args[:1] == ["rom-run"] and len(args) == 4:
            folder, product, serial = args[1], args[2], args[3]
            src = FileRomSource(folder)
            scripts = list_scripts(src)
            if not scripts:
                print(tr("Script flash (flash_all.sh) tidak ditemukan."))
                return 1
            dev = romplan.read_device(fb)
            if not sama_perangkat(dev, product, serial):
                print(tr("Perangkat berbeda dari hasil cek. Flash diblokir. "
                         "Pilih 2 untuk cek hp lagi, lalu jalankan ulang."))
                return 1
            plan = romplan.build_plan(src, scripts[0], dev, folder)
            print(romplan.describe_plan(plan, src))
            if plan.errors:
                tandai_rencana_gagal()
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
