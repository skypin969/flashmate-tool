#!/usr/bin/env python3
"""FLASHMATE-TOOL untuk Termux: menu flash.

Jalankan tanpa argumen untuk membuka menu. Bagian yang bicara ke hp dijalankan
ulang lewat termux-usb (argumen --worker), supaya Termux mendapat izin USB.
"""

import atexit
import codecs
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import textwrap
import time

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
# Catatan langkah USB (termux-usb, worker, dan perintah fastboot). Disimpan di fbusb.USB_LOG.
USB_LOG = fbusb.USB_LOG
# Penyimpanan bersama HP, dibuat oleh termux-setup-storage (sama seperti SKYTOOL)
STORAGE_HP = os.path.join(HOME, "storage", "shared")
# Folder ROM dikenali dari isinya: harus ada folder images dan script flash_all.sh
SCRIPT_ROM = "flash_all.sh"

# Nama pasar dari codename, sama seperti di Flashmate. Codename yang belum ada di sini tampil apa adanya.
NAMA_PERANGKAT = {"spinel": "Redmi Note 15 4G", "malachite": "Poco X7 5G"}


def _pulihkan_kursor():
    """Kursor dimunculkan lagi saat program keluar, termasuk saat Ctrl+C di tengah pemeriksaan."""
    if sys.stdout.isatty():
        sys.stdout.write("\033[?25h")
        sys.stdout.flush()


atexit.register(_pulihkan_kursor)


def tampilkan_kursor():
    """Kursor tampil hanya di prompt yang menunggu pilihan (Pilih:, y/n)."""
    if sys.stdout.isatty():
        sys.stdout.write("\033[?25h")
        sys.stdout.flush()


def sembunyikan_kursor():
    """Kursor disembunyikan lagi setelah jawaban diketik, dan di semua layar selain prompt pilihan."""
    if sys.stdout.isatty():
        sys.stdout.write("\033[?25l")
        sys.stdout.flush()


def ask(prompt):
    """Prompt biasa (Enter). Kursor disembunyikan setelah jawaban diketik."""
    jawaban = input(prompt).strip()
    sembunyikan_kursor()
    return jawaban


def ask_dengan_garis(prompt):
    """Prompt dengan garis oranye di baris bawahnya (mockup 13 dan y/n). Kursor tampil selama menunggu jawaban.
    Jawaban diketik di baris prompt, tepat setelah prompt. Garis hanya tampil saat menunggu jawaban,
    lalu dihapus setelah Enter. Prompt harus muat satu baris, karena posisi kursor dihitung dari panjangnya."""
    if not sys.stdout.isatty():
        return ask(prompt)
    tampilkan_kursor()
    # Tulis prompt, lalu garis di baris bawahnya. Kursor naik satu baris dan pindah ke kolom setelah prompt,
    # supaya jawaban diketik di baris prompt. Memakai gerakan kursor biasa (naik dan geser), bukan ESC 7 / ESC 8.
    sys.stdout.write(prompt + "\n" + INDENT + warna("━" * lebar_teks(), ORANYE)
                     + "\x1b[1A\r\x1b[%dC" % len(prompt))
    sys.stdout.flush()
    jawaban = input().strip()
    sys.stdout.write("\x1b[K")  # kursor ada di baris garis setelah Enter: hapus garisnya
    sys.stdout.flush()
    sembunyikan_kursor()
    return jawaban


# Lebar tampilan tetap 52 kolom untuk semua layar. Semua layar memakai lebar_menu().
# Warna ANSI hanya dipakai jika keluaran berupa terminal.
LEBAR = 52


def lebar_menu():
    """Lebar tampilan: satu tampilan tetap 52 kolom. Kalau layar HP lebih sempit, tulisan diperkecil lewat cubit Termux."""
    return LEBAR


def lebar_teks():
    """Lebar untuk teks di kiri: lebar layar dikurangi INDENT. Garis tetap memakai lebar_menu()."""
    return lebar_menu() - len(INDENT)


ORANYE = "1;38;5;208"
ABU = "90"  # garis dan bar
ABU_TEKS = "38;5;130"  # tulisan abu-abu, sekarang oranye redup
BAR_KOSONG = "48;5;236"  # latar gelap untuk sisa bar progres
TEBAL = "1"
INDENT = " "  # teks dan nomor di sebelah kiri digeser 1 kolom


def warna(teks, kode):
    if not sys.stdout.isatty():
        return teks
    return f"\033[{kode}m{teks}\033[0m"


def tampilkan_judul_menu_utama():
    """Judul menu utama seperti mockup V1: FLASHMATE di kiri, TOOL di kanan, garis oranye."""
    kiri, kanan = "FLASHMATE", "TOOL"
    print(INDENT + warna(kiri, ORANYE) + " " * (lebar_teks() - len(kiri) - len(kanan)) + warna(kanan, TEBAL))
    garis_oranye()


def tampilkan_baris_menu_utama(nomor, teks):
    """Satu baris menu: nomor oranye, teks tebal, panah di kolom terakhir."""
    spasi = " " * (lebar_teks() - len(nomor) - 2 - len(teks) - 1)
    print(INDENT + warna(nomor, ORANYE) + "  " + warna(teks, TEBAL) + spasi + warna("", ABU))


def bersihkan_layar():
    """Mengosongkan layar sebelum menu digambar ulang, supaya yang tampil hanya menu."""
    if sys.stdout.isatty():
        sys.stdout.write("\033[H\033[2J\033[3J")
        sys.stdout.flush()


def jeda():
    """Menahan hasil aksi di layar sampai Enter ditekan, sebelum menu digambar ulang."""
    ask("\n" + INDENT + warna(tr("Tekan Enter untuk kembali ke menu..."), ABU_TEKS))


def garis_abu():
    print(INDENT + warna("─" * lebar_teks(), ABU))


def garis_oranye():
    print(INDENT + warna("━" * lebar_teks(), ORANYE))


def catat_usb(langkah, pesan):
    """Mencatat satu langkah ke usb.log (lihat fbusb.catat)."""
    fbusb.catat(langkah, pesan)


def list_usb_devices():
    catat_usb("-l", "mulai")
    try:
        hasil = subprocess.run(["termux-usb", "-l"], capture_output=True, text=True)
    except FileNotFoundError as e:
        catat_usb("-l", "termux-usb tidak ditemukan")
        raise FbError(tr("termux-usb tidak ditemukan. Pasang Termux:API dan paket termux-api (lihat README).")) from e
    daftar = list(dict.fromkeys(re.findall(r"/dev/bus/usb/[0-9/]+", hasil.stdout)))
    catat_usb("-l", f"selesai, kode {hasil.returncode}, perangkat: {len(daftar)}")
    return daftar


PESAN_BANYAK_USB = "Ada lebih dari satu perangkat USB terhubung. Cabut yang lain, sisakan hp, lalu pilih 2 lagi."
# Cek hp menunggu izin USB dari popup paling lama sekian detik. Lewat itu, menu kembali tanpa Termux ditutup.
CEK_USB_TIMEOUT = 30
PESAN_IZIN_USB = "GAGAL: izin USB belum diberikan."
HINT_IZIN_USB = "Pilih 2 (cek hp), lalu tekan Oke pada popup."
# Dipakai kalau termux-usb tidak melihat perangkat sama sekali. Di sini cabut-pasang kabel memang perlu.
HINT_HP_TIDAK_TERBACA = "Cabut dan pasang ulang kabel OTG, pastikan hp dalam mode fastboot, lalu pilih 2 (cek hp)."


def pesan_izin_usb():
    """Dua baris: penyebab dan langkah berikutnya. Dipakai kalau izin belum diberikan atau batas waktu habis."""
    return tr(PESAN_IZIN_USB) + "\n" + tr(HINT_IZIN_USB)


PESAN_HP_DIAM = "GAGAL: hp tidak menjawab perintah fastboot."
HINT_HP_DIAM = "Hp masih dalam mode fastboot, tetapi tidak membalas. Pilih 2 untuk coba lagi. Rincian langkah ada di usb.log."


def pesan_hp_diam():
    """Dua baris: hp tidak membalas, dan langkah berikutnya. Dipakai kalau worker sudah jalan tetapi hp diam."""
    return tr(PESAN_HP_DIAM) + "\n" + tr(HINT_HP_DIAM)


class PerangkatBanyak(Exception):
    """Lebih dari satu perangkat USB terhubung. Program tidak memilih sendiri, tetapi berhenti dengan pesan."""


def ada_banyak_usb():
    """True kalau lebih dari satu perangkat USB terhubung. Kalau termux-usb belum ada, dicek lagi oleh run_worker."""
    try:
        return len(list_usb_devices()) > 1
    except FbError:
        return False


def pick_device():
    devices = list_usb_devices()
    if not devices:
        cetak_bungkus(tr("Hp belum terbaca lewat USB."))
        cetak_bungkus(tr("Pastikan hp dalam mode fastboot, kabel OTG terpasang rapat, dan kabelnya bisa mengirim data."))
        return None
    if len(devices) > 1:
        raise PerangkatBanyak()
    return devices[0]


def run_worker(args, tangkap=False, batas=None):
    """Menjalankan flashmate.py --worker dengan izin USB dari termux-usb.
    tangkap=True (cek hp dari menu): keluaran worker tidak dicetak mentah, tetapi dikembalikan
    sebagai (berhasil, teks) supaya menu yang menampilkannya. Kalau ada lebih dari satu perangkat USB,
    tidak ada yang dipilih: program berhenti dengan pesan PESAN_BANYAK_USB.
    batas (detik): kalau izin USB tidak dijawab sampai batas itu, termux-usb dihentikan dan dikembalikan
    pesan izin USB. Tanpa batas, program menunggu selamanya kalau popup tidak pernah dijawab."""
    if tangkap and not list_usb_devices():
        return False, tr("Hp belum terbaca lewat USB.") + "\n" + tr(HINT_HP_TIDAK_TERBACA)
    try:
        dev = pick_device()
    except FbError as e:
        pesan = tr("GAGAL: {e}", e=e)
        if not tangkap:
            cetak_bungkus(pesan)
        return False, pesan
    except PerangkatBanyak:
        pesan = tr(PESAN_BANYAK_USB)
        if not tangkap:
            cetak_bungkus(pesan)
        return False, pesan
    if dev is None:
        return False, ""
    # -u: keluaran worker tidak ditahan di buffer, jadi tiap baris langsung sampai ke sini.
    cmd = " ".join([f"python3 -u {shlex.quote(SELF)} --worker"] + [shlex.quote(a) for a in args])
    if not tangkap:
        catat_usb("-r", f"mulai, {dev}")
        jalur = None
        if args[:1] == ["rom-run"]:
            # File log dibuat di sini, sebelum flash mulai. Layar membaca isi file ini selama flash berjalan.
            berkas, jalur = buka_file_log()
            if berkas is not None:
                berkas.close()
        if jalur is not None:
            _jalankan_dengan_file_log(cmd + " " + shlex.quote(jalur), dev, jalur)
            return True, ""
        # Tanpa file log: keluaran worker dibaca baris demi baris lalu dicetak, supaya teks tetap tampil.
        proses = subprocess.Popen(["termux-usb", "-r", "-E", "-e", cmd, dev],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for baris in proses.stdout:
            print(baris, end="", flush=True)
        kode = proses.wait()
        catat_usb("-r", f"selesai, kode {kode}")
        return True, ""
    catat_usb("-r", f"mulai, {dev}")
    posisi = fbusb.posisi_log()
    try:
        hasil = subprocess.run(["termux-usb", "-r", "-E", "-e", cmd, dev], capture_output=True, text=True,
                               timeout=batas)
    except subprocess.TimeoutExpired:
        catat_usb("-r", f"batas {batas} detik habis, dihentikan")
        # Kalau worker sempat mulai, izin sudah ada dan hp yang diam. Kalau tidak, berarti izin belum ada.
        if fbusb.worker_mulai_sejak(posisi):
            return False, pesan_hp_diam()
        return False, pesan_izin_usb()
    keluaran = (hasil.stdout + hasil.stderr).strip()
    catat_usb("-r", f"selesai, kode {hasil.returncode}" + ("" if keluaran else ", keluaran kosong"))
    if hasil.returncode != 0 and not fbusb.worker_mulai_sejak(posisi):
        # termux-usb menolak sebelum worker jalan (misalnya Batal di popup). Teksnya dari termux-usb hanya dicatat,
        # tidak ditampilkan, supaya layar memakai pesan izin USB yang sudah disetujui.
        if keluaran:
            catat_usb("-r", f"teks termux-usb: {keluaran}")
        return False, pesan_izin_usb()
    return hasil.returncode == 0, keluaran


def _tampil_file_sampai_selesai(jalur, proses):
    """Mencetak isi file log yang terus bertambah, sampai proses selesai. Baca terakhir dilakukan setelah proses
    selesai, supaya baris terakhir tidak tertinggal."""
    dekoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    posisi = 0
    while True:
        selesai = proses.poll() is not None
        try:
            with open(jalur, "rb") as f:
                f.seek(posisi)
                baru = f.read()
        except OSError:
            baru = b""
        if baru:
            posisi += len(baru)
            print(dekoder.decode(baru), end="", flush=True)
        if selesai:
            break
        time.sleep(0.2)
    sisa = dekoder.decode(b"", final=True)
    if sisa:
        print(sisa, end="", flush=True)


def _jalankan_dengan_file_log(cmd, dev, jalur):
    """Menjalankan worker yang menulis log ke file jalur, lalu menampilkan isi file itu selama flash berjalan.
    Layar membaca dari file, bukan dari keluaran termux-usb, jadi tampilan tidak bergantung pada termux-usb
    meneruskan teks worker. Keluaran termux-usb sendiri dibuang: yang berguna sudah ada di file log."""
    posisi_usb = fbusb.posisi_log()
    proses = subprocess.Popen(["termux-usb", "-r", "-E", "-e", cmd, dev],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    _tampil_file_sampai_selesai(jalur, proses)
    kode = proses.returncode
    # Keluaran lain (teks termux-usb, atau traceback kalau worker crash) tidak ditampilkan, tetapi dicatat di usb.log
    keluaran = (proses.stdout.read() + proses.stderr.read()).strip()
    catat_usb("-r", f"selesai, kode {kode}")
    if keluaran:
        catat_usb("-r", "keluaran lain: " + " | ".join(keluaran.splitlines()))
    if kode != 0 and not fbusb.worker_mulai_sejak(posisi_usb):
        # termux-usb menolak sebelum worker jalan (misalnya Batal di popup): pesan izin USB, sama seperti di cek hp.
        cetak_bungkus(pesan_izin_usb())
    try:
        kosong = os.path.getsize(jalur) == 0
    except OSError:
        kosong = False
    if kosong:
        # Worker tidak menulis apa pun, jadi file kosong tidak perlu disimpan.
        try:
            os.remove(jalur)
        except OSError:
            pass
        return
    print(tr("Log disimpan ke: {jalur}", jalur=jalur))


class RomState:
    def __init__(self):
        self.folder = None
        self.script = None
        self.blocked = False
        self.plan_blocked = False
        self.target = None
        self.pesan_cek = ""
        self.hint_cek = ""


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


def baris_header_rom():
    kiri, kanan = "FLASHMATE", "FLASH FASTBOOT ROM"
    return INDENT + warna(kiri, ORANYE) + " " * (lebar_teks() - len(kiri) - len(kanan)) + warna(kanan, TEBAL)


def tampilkan_header_rom():
    print(baris_header_rom())
    garis_oranye()


def tampilkan_info(label, nilai):
    """Satu baris info: label abu-abu di kiri, nilai tebal di kanan."""
    kiri = tr(label)
    lebar = lebar_teks()
    batas = lebar - len(kiri) - 1
    if len(nilai) > batas:
        nilai = "…" + nilai[-(batas - 1):]
    print(INDENT + warna(kiri, ABU_TEKS) + " " * (lebar - len(kiri) - len(nilai)) + warna(nilai, TEBAL))


def tampilkan_item(nomor, teks, catatan=""):
    """Satu pilihan: nomor oranye, teks tebal, catatan abu-abu di bawahnya jika ada."""
    print(INDENT + warna(nomor, ORANYE) + "  " + warna(teks, TEBAL))
    if catatan:
        # Keterangan sejajar dengan nomor, seperti di mockup (bukan menjorok ke teks pilihan)
        batas = lebar_teks() - len(nomor) - 2
        if len(catatan) > batas:
            catatan = "…" + catatan[-(batas - 1):]
        print(INDENT + " " * (len(nomor) + 2) + warna(catatan, ABU_TEKS))


def status_rom(state):
    if state.plan_blocked:
        return tr("DIBLOKIR: rencana error")
    if state.blocked:
        return tr("DIBLOKIR: file korup/hilang")
    return tr("siap")


def bisa_jalankan(state):
    """Jalankan muncul hanya setelah pemeriksaan folder selesai dan folder tidak diblokir."""
    return bool(state.folder) and not state.blocked and not state.plan_blocked


def tampilkan_menu_rom(state):
    bersihkan_layar()
    tampilkan_header_rom()
    if state.target:
        kode = state.target["product"]
        tampilkan_info("Nama perangkat", NAMA_PERANGKAT.get(kode, kode))
        tampilkan_info("Codename", kode)
        tampilkan_info("Serial", state.target["serial"] or "-")
        mx = state.target["max_download"]
        tampilkan_info("Batas kiriman hp", human(mx) if isinstance(mx, int) else "-")
        anti = state.target["anti"]
        tampilkan_info("Antirollback perangkat", str(anti) if anti is not None else "-")
        tampilkan_info("Status CRC", tr("aktif") if state.target["crc"] else tr("tidak aktif"))
    else:
        tampilkan_info("Nama perangkat", tr("belum dicek"))
        if state.pesan_cek:
            for baris in textwrap.wrap(state.pesan_cek, lebar_teks()) or [""]:
                print(INDENT + warna(baris, TEBAL))
            if state.hint_cek:
                hint = state.hint_cek
            elif state.pesan_cek == tr(PESAN_BANYAK_USB):
                hint = tr("Sisakan hp saja, lalu pilih 2 (cek hp).")
            else:
                hint = tr("Sambungkan hp, lalu pilih 2 (cek hp).")
            for baris in textwrap.wrap(hint, lebar_teks()):
                print(INDENT + warna(baris, ABU_TEKS))
    if state.folder:
        print(baris_info_potong("Folder", os.path.basename(state.folder.rstrip("/")) or state.folder))
        for baris in baris_status("Status", status_rom(state)):
            print(baris)
    garis_abu()
    tampilkan_item("1", tr("Pilih folder ROM"), tr("file diperiksa otomatis"))
    garis_abu()
    tampilkan_item("2", tr("Cek hp dalam mode fastboot"))
    if bisa_jalankan(state):
        garis_abu()
        tampilkan_item("3", tr("Jalankan"))
    garis_abu()
    tampilkan_item("0", tr("Kembali"))
    garis_oranye()


def jeda_rom():
    """Hasil aksi tampil, lalu Enter untuk kembali ke menu. Gaya layar Pemasangan."""
    print(INDENT + warna(tr("Tekan Enter untuk kembali ke menu..."), ABU_TEKS))
    garis_oranye()
    ask("")


def pilih_folder(state):
    """Daftar folder ROM di penyimpanan HP. Nomor dipilih, lalu paket diperiksa."""
    kandidat = cari_folder_rom()
    bersihkan_layar()
    tampilkan_header_rom()
    if kandidat is None:
        garis_abu()
        cetak_bungkus(tr("Akses penyimpanan HP belum ada. Jalankan ulang perintah awal, lalu izinkan akses penyimpanan."))
        return
    tampilkan_info("Dicari di", tr("penyimpanan HP"))
    tampilkan_info("Folder ROM", tr("{n} ditemukan", n=len(kandidat)))
    garis_abu()
    for i, jalur in enumerate(kandidat, 1):
        # Nama utuh jika muat. Bagian yang melewati lebar layar disembunyikan, tanpa baris lokasi.
        tampilkan_item(str(i), os.path.basename(jalur)[: lebar_teks() - 3])
        garis_abu()
    tampilkan_item("0", tr("Kembali"))
    garis_oranye()
    if not kandidat:
        garis_abu()
        cetak_bungkus(tr("Tidak ada folder ROM di penyimpanan HP. Folder ROM harus berisi folder images dan flash_all.sh. "
                 "Ekstrak paket ROM dulu, lalu pilih 1 lagi."))
        return
    pilih = ask_dengan_garis(INDENT + tr("Pilih: "))
    if pilih in ("", "0"):
        return
    garis_abu()
    if not pilih.isdigit() or not 1 <= int(pilih) <= len(kandidat):
        cetak_bungkus(tr("Pilihan tidak ada."))
        return
    jalur = kandidat[int(pilih) - 1]
    if not adalah_folder_rom(jalur):
        reset_folder(state)
        cetak_bungkus(tr("Folder tidak ditemukan. Pilihan folder sebelumnya dihapus. Pilih folder ROM lagi."))
        return
    periksa_folder(state, jalur)


def cetak_bungkus(teks):
    """Cetak pesan dengan INDENT di kiri, dipotong per baris supaya tidak melewati lebar layar."""
    for baris in textwrap.wrap(teks, lebar_teks()) or [""]:
        print(INDENT + baris)


def potong_kanan(teks, batas):
    """Potong teks dari kanan dengan '…' supaya muat dalam batas kolom."""
    if len(teks) <= batas:
        return teks
    return teks[:max(batas - 1, 0)] + "…"


def baris_info_kanan(label, nilai):
    """Satu baris: label abu-abu di kiri, nilai tebal di kanan. Nilai dipotong dari kanan."""
    lebar = lebar_teks()
    kiri = tr(label)
    nilai = potong_kanan(nilai, lebar - len(kiri) - 1)
    return INDENT + warna(kiri, ABU_TEKS) + " " * (lebar - len(kiri) - len(nilai)) + warna(nilai, TEBAL)


def baris_info_potong(label, nilai):
    """Satu baris info: label abu-abu di kiri, nilai tebal di kanan. Nilai yang terlalu panjang dipotong dari kanan, tanpa '…'."""
    lebar = lebar_teks()
    kiri = tr(label)
    nilai = nilai[: max(lebar - len(kiri) - 1, 0)]
    return INDENT + warna(kiri, ABU_TEKS) + " " * (lebar - len(kiri) - len(nilai)) + warna(nilai, TEBAL)


def baris_status(label, nilai):
    """Baris status. Kalau label dan nilai tidak muat dalam satu baris, nilai ditulis di baris bawah (tidak dipotong)."""
    lebar = lebar_teks()
    kiri = tr(label)
    if len(kiri) + 1 + len(nilai) <= lebar:
        return [INDENT + warna(kiri, ABU_TEKS) + " " * (lebar - len(kiri) - len(nilai)) + warna(nilai, TEBAL)]
    return [INDENT + warna(kiri, ABU_TEKS), INDENT + warna(nilai, TEBAL)]


def baris_bar(persen):
    """Bar progres selebar layar: bagian yang sudah selesai blok oranye, sisanya spasi dengan latar gelap (kode 236)."""
    lebar = lebar_teks()
    terisi = round(lebar * persen / 100)
    return INDENT + warna("█" * terisi, ORANYE) + warna(" " * (lebar - terisi), BAR_KOSONG)


class LayarPemeriksaan:
    """Layar pemeriksaan folder ROM seperti mockup: judul, info, bar progres keseluruhan, lalu ringkasan.
    Layar digambar ulang di tempat yang sama (tidak dibersihkan penuh), jadi tidak berkedip."""

    def __init__(self, jalur, script):
        self.folder = os.path.basename(jalur.rstrip("/")) or jalur
        self.script = script
        self.status = tr("memeriksa")
        self.sedang = ""
        self.sudah = 0
        self.total_file = 0
        self.persen = 0
        self.catatan = []
        self.selesai = False
        self.hasil = None
        self._terakhir = None

    def mulai(self):
        if sys.stdout.isatty():
            sys.stdout.write("\033[?25l")  # kursor disembunyikan selama pemeriksaan berjalan
            sys.stdout.flush()
            bersihkan_layar()
            self._tampil()

    def catat(self, teks):
        """Catatan file korup, hilang, atau tidak bisa dipastikan dari pemeriksa."""
        self.catatan.append(teks)

    def kemajuan(self, nama, ke, total_file, selesai_byte, total_byte):
        self.total_file = total_file
        self.sudah = ke
        self.sedang = nama
        self.persen = 100 if total_byte <= 0 else min(100, selesai_byte * 100 // total_byte)
        kunci = (self.sedang, self.sudah, self.persen)
        if kunci == self._terakhir:
            return
        self._terakhir = kunci
        if sys.stdout.isatty():
            self._tampil()

    def tutup(self, result):
        self.selesai = True
        self.hasil = result
        self.status = tr("DIBLOKIR: file korup/hilang") if result.blocked else tr("siap")
        self.persen = 100
        self.sudah = self.total_file
        self.sedang = ""
        self._tampil()

    def _baris(self):
        lebar = lebar_teks()
        b = [
            baris_header_rom(),
            INDENT + warna("━" * lebar, ORANYE),
            baris_info_kanan("Folder", self.folder),
            baris_info_kanan("Script", self.script),
        ]
        b += baris_status("Status", self.status)
        b.append(INDENT + warna("─" * lebar, ABU))
        b += [
            INDENT + warna(tr("Memeriksa file"), TEBAL),
            baris_info_kanan("Keseluruhan", f"{self.persen}%"),
            baris_bar(self.persen),
        ]
        if not self.selesai:
            if self.sedang:
                b.append(baris_info_kanan("Sedang", self.sedang))
            if self.total_file:
                b.append(baris_info_kanan("Sudah", tr("{ke} dari {total} file", ke=self.sudah, total=self.total_file)))
            for teks in textwrap.wrap(tr("Harap tunggu sampai selesai. Jangan tutup Termux."), lebar_teks()):
                b.append(INDENT + warna(teks, ABU_TEKS))
            b.append(INDENT + warna("━" * lebar, ORANYE))  # garis penutup, seperti mockup 9
            return b
        r = self.hasil
        b.append(baris_info_kanan("Cocok", str(len(r.of(verify.OK)))))
        b.append(baris_info_kanan("Korup", str(len(r.of(verify.CORRUPT)))))
        b.append(baris_info_kanan("Hilang", str(len(r.of(verify.MISSING)))))
        b.append(baris_info_kanan("Tidak bisa dipastikan", str(len(r.of(verify.UNKNOWN)))))
        for teks in self.catatan:
            b.extend(INDENT + baris for baris in (textwrap.wrap(teks, lebar_teks()) or [""]))
        pesan = (tr("FLASH DIBLOKIR: ada file korup atau hilang.") if r.blocked
                 else tr("Pemeriksaan selesai. Folder siap dipakai."))
        for teks in textwrap.wrap(pesan, lebar_teks()):
            b.append(INDENT + warna(teks, TEBAL))
        return b

    def _tampil(self):
        baris = self._baris()
        if sys.stdout.isatty():
            sys.stdout.write("\033[H")
            for b in baris:
                sys.stdout.write(b + "\033[K\n")
            sys.stdout.write("\033[J")
            sys.stdout.flush()
        else:
            for b in baris:
                print(b)


def periksa_folder(state, jalur):
    src = FileRomSource(jalur)
    scripts = list_scripts(src)
    if not scripts:
        reset_folder(state)
        cetak_bungkus(tr("Tidak ada script flash (flash_all.sh) di folder ini. Pastikan paket sudah diekstrak."))
        return
    layar = LayarPemeriksaan(jalur, scripts[0])
    layar.mulai()
    try:
        result = verify.verify_rom(src, scripts[0], log=layar.catat, kemajuan=layar.kemajuan)
    except OSError as e:
        reset_folder(state)
        cetak_bungkus(tr("GAGAL memeriksa file: {e}", e=e))
        return
    state.folder = jalur
    state.script = scripts[0]
    state.blocked = result.blocked
    state.plan_blocked = False
    layar.tutup(result)


def simpan_target(dev):
    """Dipanggil worker setelah hp terbaca: codename dan serial disimpan supaya menu bisa menampilkannya."""
    try:
        os.makedirs(os.path.dirname(TARGET_FILE), exist_ok=True)
        with open(TARGET_FILE, "w", encoding="utf-8") as f:
            json.dump({"product": dev.product, "serial": dev.serial,
                       "max_download": dev.max_download, "anti": dev.anti, "crc": dev.crc}, f, default=str)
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
    return {
        "product": product,
        "serial": str(d.get("serial", "")).strip(),
        "max_download": d.get("max_download"),
        "anti": d.get("anti"),
        "crc": d.get("crc"),
    }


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


def tampilkan_menunggu_usb(state):
    """Layar saat cek hp menunggu izin USB dari popup. Tidak ada menu dan tidak ada prompt Pilih,
    karena program sedang menunggu termux-usb (batas waktu CEK_USB_TIMEOUT detik)."""
    bersihkan_layar()
    tampilkan_header_rom()
    tampilkan_info("Nama perangkat", tr("belum dicek"))
    print(INDENT + warna(tr("Menunggu izin USB..."), TEBAL))
    for baris in textwrap.wrap(tr("Tekan Oke atau Izinkan pada popup. Batas waktu {d} detik.", d=CEK_USB_TIMEOUT),
                               lebar_teks()):
        print(INDENT + warna(baris, ABU_TEKS))
    garis_oranye()


def cek_fastboot(state):
    """Cek hp dalam mode fastboot. Hasil dibaca dari file, jadi data lama tidak terbawa jika cek gagal.
    Tidak ada teks mentah: hasil tampil sebagai info di menu, atau pesan gagal di bawah info."""
    hapus_target()
    tampilkan_menunggu_usb(state)
    _, teks = run_worker(["rom-info"], tangkap=True, batas=CEK_USB_TIMEOUT)
    state.target = baca_target()
    state.pesan_cek = ""
    state.hint_cek = ""
    if state.target is None:
        baris = [b.strip() for b in teks.splitlines() if b.strip()]
        # Tanpa keluaran sama sekali berarti worker tidak pernah jalan: izin USB belum diberikan.
        if not baris:
            baris = pesan_izin_usb().splitlines()
        state.pesan_cek = baris[0]
        state.hint_cek = " ".join(baris[1:])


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
        cetak_bungkus(tr("HP belum dicek. Sambungkan HP dalam mode fastboot, lalu pilih 2 (cek hp)."))
        return
    if state.plan_blocked:
        cetak_bungkus(tr("JALANKAN dimatikan sampai folder ROM dipilih lagi (menu 1)."))
        return
    if not state.folder:
        cetak_bungkus(tr("Pilih folder ROM dulu (menu 1)."))
        return
    if state.blocked:
        cetak_bungkus(tr("Flash tidak bisa dijalankan karena ada file korup atau hilang. Pilih folder ROM lagi."))
        return
    if ada_banyak_usb():
        cetak_bungkus(tr(PESAN_BANYAK_USB))
        return
    cetak_bungkus(tr("Flash bisa menghapus data, jadi cadangkan dulu, sebelum melakukan flashing rom. "
             "Selama flashing rom berjalan, hp yang menjalankan Termux tidak boleh mati layarnya, ditutup, "
             "atau ditekan tombolnya."))
    if ask_dengan_garis(INDENT + tr("Lanjutkan flash? (y/n) [n]: ")).lower() not in ("y", "ya"):
        cetak_bungkus(tr("Flash dibatalkan."))
        return
    hapus_rencana_gagal()
    run_worker(["rom-run", state.folder, state.target["product"], state.target["serial"]])
    if os.path.exists(RENCANA_GAGAL_FILE):
        state.plan_blocked = True


def menu_fastboot_rom():
    state = RomState()
    # Begitu menu ini dibuka, hp langsung dicek dalam mode fastboot. Hasilnya tampil di menu, tanpa Tekan Enter.
    bersihkan_layar()
    cek_fastboot(state)
    while True:
        tampilkan_menu_rom(state)
        pilih = ask_dengan_garis(INDENT + tr("Pilih: "))
        if pilih == "0":
            return
        if pilih == "1":
            pilih_folder(state)
            jeda_rom()
        elif pilih == "2":
            cek_fastboot(state)
        elif pilih == "3" and bisa_jalankan(state):
            garis_abu()
            jalankan_rom(state)
            jeda_rom()
        else:
            garis_abu()
            cetak_bungkus(tr("Pilihan tidak ada."))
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
                garis_abu()
            tampilkan_baris_menu_utama(nomor, tr(teks))
        garis_oranye()
        pilih = ask_dengan_garis(INDENT + tr("Pilih: "))
        if pilih == "1":
            menu_fastboot_rom()
        elif pilih == "0":
            return
        elif pilih in ("2", "3", "4"):
            cetak_bungkus(tr("Menu ini belum dibuat."))
            jeda()
        else:
            cetak_bungkus(tr("Pilihan tidak ada."))
            jeda()


FOLDER_LOG_FLASH = ("/sdcard/Download", os.path.join(HOME, "storage", "downloads"))
FOLDER_LOG_CADANGAN = os.path.join(HOME, ".config", "flashmate-tool", "log")


def buka_file_log():
    """Membuka file txt untuk satu kali flash. Nama memuat tanggal dan jam, file lama tidak ditimpa.
    Mengembalikan (berkas, jalur). Kalau file tidak bisa dibuat, berkas None dan flash tetap jalan."""
    folder = next((f for f in FOLDER_LOG_FLASH if os.path.isdir(f) and os.access(f, os.W_OK)), None)
    if folder is None:
        folder = FOLDER_LOG_CADANGAN
        print(tr("Belum bisa menyimpan ke /sdcard/Download. Log disimpan di {folder}. "
                 "Untuk /sdcard/Download, jalankan termux-setup-storage sekali.", folder=folder))
    try:
        os.makedirs(folder, exist_ok=True)
        dasar = "flashmate-log-" + time.strftime("%Y-%m-%d_%H%M")
        for n in range(1, 100):
            jalur = os.path.join(folder, dasar + (".txt" if n == 1 else f"-{n}.txt"))
            try:
                return open(jalur, "x", encoding="utf-8"), jalur
            except FileExistsError:
                continue
        raise OSError(tr("terlalu banyak file dengan nama yang sama"))
    except OSError as e:
        print(tr("Catatan: log tidak bisa dibuat sebagai file ({e}).", e=e))
        return None, None


def buat_pencetak(berkas):
    """Tanpa berkas: teks dicetak ke layar. Dengan berkas: teks hanya ditulis ke file log, baris demi baris.
    Dengan berkas, layar ditampilkan oleh menu dengan membaca file ini."""
    def cetak_log(teks=""):
        if berkas is None:
            print(teks)
            return
        try:
            berkas.write(teks + "\n")
            berkas.flush()
        except OSError:
            # Flash tetap jalan walau file log gagal ditulis.
            pass
    return cetak_log


def worker_main(args):
    """Dijalankan di dalam termux-usb: membuka perangkat lalu mengerjakan satu perintah.
    rom-run dengan 5 argumen: argumen terakhir adalah file log yang sudah dibuat menu."""
    berkas = None
    cetak = print
    if args[:1] == ["rom-run"] and len(args) == 5:
        try:
            berkas = open(args[4], "a", encoding="utf-8")
        except OSError:
            berkas = None
        cetak = buat_pencetak(berkas)
    try:
        return _jalankan_perintah(args, cetak)
    finally:
        if berkas is not None:
            berkas.close()


def _jalankan_perintah(args, cetak):
    try:
        fb = fbusb.open_fastboot()
    except FbError as e:
        cetak(tr("GAGAL: {e}", e=e))
        return 1
    try:
        if args[:1] == ["rom-info"]:
            fb.batas_perintah = fbusb.BATAS_CEK_MS
            try:
                dev = romplan.read_device(fb)
            except fbusb.FbDiam:
                # Hanya untuk cek hp: pesan "pilih 2" berlaku di sini. Saat flash, pesan biasa yang dipakai.
                cetak(pesan_hp_diam())
                return 1
            simpan_target(dev)
            return 0
        if args[:1] == ["rom-run"] and len(args) in (4, 5):
            folder, product, serial = args[1], args[2], args[3]
            src = FileRomSource(folder)
            scripts = list_scripts(src)
            if not scripts:
                cetak(tr("Script flash (flash_all.sh) tidak ditemukan."))
                return 1
            dev = romplan.read_device(fb)
            if not sama_perangkat(dev, product, serial):
                cetak(tr("Perangkat berbeda dari hasil cek. Flash diblokir. "
                         "Pilih 2 untuk cek hp lagi, lalu jalankan ulang."))
                return 1
            plan = romplan.build_plan(src, scripts[0], dev, folder)
            cetak(romplan.describe_plan(plan, src))
            if plan.errors:
                tandai_rencana_gagal()
                cetak(tr("Rencana tidak dijalankan karena ada error di atas."))
                return 1
            try:
                romplan.run_plan(fb, src, plan, log=cetak)
            except FbError as e:
                # Flash berhenti di tengah: hp belum lengkap, jadi petunjuknya flash dari awal.
                cetak(tr("GAGAL: {e}", e=e))
                cetak("")
                cetak(tr("Hp belum selesai di-flash."))
                cetak(tr("Pasang ulang kabel OTG dengan rapat, lalu pilih 2 (cek hp)."))
                cetak(tr("Jika sudah terbaca, pilih 3 (Jalankan) untuk flash dari awal."))
                return 1
            return 0
        cetak(tr("Perintah worker tidak dikenal."))
        return 2
    except FbError as e:
        cetak(tr("GAGAL: {e}", e=e))
        return 1
    finally:
        fb.close()


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "--worker":
            # Tanda bahwa worker benar-benar jalan. Kalau tanda ini tidak ada di log saat macet, termux-usb yang macet.
            catat_usb("worker", f"mulai, TERMUX_USB_FD {'ada' if os.environ.get('TERMUX_USB_FD') else 'tidak ada'}")
            kode = worker_main(sys.argv[2:])
            catat_usb("worker", f"selesai, kode {kode}")
            sys.exit(kode)
        main_menu()
    except (KeyboardInterrupt, EOFError):
        print("\n" + INDENT + tr("Keluar."))
