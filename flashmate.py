#!/usr/bin/env python3
"""FLASHMATE-TOOL untuk Termux: menu flash.

Jalankan tanpa argumen untuk membuka menu. Bagian yang bicara ke hp dijalankan
ulang lewat termux-usb (argumen --worker), supaya Termux mendapat izin USB.
"""

import atexit
import base64
import codecs
import contextlib
import json
import os
import re
import select
import shlex
import shutil
import subprocess
import sys
import termios
import textwrap
import threading
import time
import tty

import i18n
from i18n import tr
import adbsideload
import fbusb
import nama_pasar
import romplan
import sparse
import verify
from fbusb import FbError
from romscript import FileRomSource, human, list_scripts

SELF = os.path.abspath(__file__)
HOME = os.path.expanduser("~")
TARGET_FILE = os.path.join(HOME, ".config", "flashmate-tool", "target.json")
# Tanda rencana flash yang error. Dibuat worker, dihapus sebelum setiap JALANKAN.
RENCANA_GAGAL_FILE = os.path.join(HOME, ".config", "flashmate-tool", "rencana-gagal")
# Folder kerja flash: shim fastboot per proses, dan file status yang ditulis worker untuk layar.
RUN_FOLDER = os.path.join(HOME, ".config", "flashmate-tool", "run")
# Catatan langkah USB (termux-usb, worker, dan perintah fastboot). Disimpan di fbusb.USB_LOG.
USB_LOG = fbusb.USB_LOG
# Penyimpanan bersama HP, dibuat oleh termux-setup-storage (sama seperti SKYTOOL)
STORAGE_HP = os.path.join(HOME, "storage", "shared")
# Folder ROM dikenali dari isinya: harus ada folder images dan script flash_all.sh
SCRIPT_ROM = "flash_all.sh"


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


def ask_dengan_garis(prompt, lebar=None):
    """Prompt dengan garis oranye di baris bawahnya (mockup 13 dan y/n). Kursor tampil selama menunggu jawaban.
    Jawaban diketik di baris prompt, tepat setelah prompt. Garis hanya tampil saat menunggu jawaban,
    lalu dihapus setelah Enter. Prompt harus muat satu baris, karena posisi kursor dihitung dari panjangnya."""
    if not sys.stdout.isatty():
        return ask(prompt)
    tampilkan_kursor()
    # Tulis prompt, lalu garis di baris bawahnya. Kursor naik satu baris dan pindah ke kolom setelah prompt,
    # supaya jawaban diketik di baris prompt. Memakai gerakan kursor biasa (naik dan geser), bukan ESC 7 / ESC 8.
    sys.stdout.write(prompt + "\n" + INDENT + warna("━" * lebar_teks(lebar), ORANYE)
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


LEBAR_MENU_UTAMA = 40  # hanya menu utama; layar lain tetap LEBAR (52)


def lebar_teks(lebar=None):
    """Lebar untuk teks di kiri: lebar layar dikurangi INDENT. Tanpa lebar, memakai lebar_menu()."""
    return (lebar_menu() if lebar is None else lebar) - len(INDENT)


ORANYE = "1;38;5;208"
ABU = "90"  # garis dan bar
ABU_TEKS = ORANYE  # tulisan kecil dan label: oranye biasa, sama dengan ORANYE
BAR_KOSONG = "48;5;236"  # latar gelap untuk sisa bar progres
TEBAL = "1"
PUTIH = "97"  # putih terang, tidak tebal
INDENT = " "  # teks dan nomor di sebelah kiri digeser 1 kolom


def warna(teks, kode):
    if not sys.stdout.isatty():
        return teks
    return f"\033[{kode}m{teks}\033[0m"


def baris_menu_utama(sel):
    """Baris menu utama dalam bingkai sudut bulat dengan garis tipis. Judul di atas, lalu tiap menu di barisnya sendiri
    dengan garis oranye di antaranya. Baris yang dipilih (sel) diapit panah ▶ dan ◀ dengan teks oranye tebal.
    Lebarnya LEBAR_MENU_UTAMA kolom."""
    lebar = LEBAR_MENU_UTAMA
    dalam = lebar - 2
    baris = [warna("╭", ORANYE) + warna("─" * dalam, ORANYE) + warna("╮", ORANYE)]
    kiri, kanan = "FLASHMATE", "TOOL"
    spasi = " " * (dalam - 2 - len(kiri) - len(kanan))
    baris.append(warna("│", ORANYE) + " " + warna(kiri, ORANYE) + spasi + warna(kanan, TEBAL) + " " + warna("│", ORANYE))
    baris.append(warna("├", ORANYE) + warna("─" * dalam, ORANYE) + warna("┤", ORANYE))
    for i, (_, teks) in enumerate(MENU_UTAMA):
        teks = tr(teks)[:dalam]
        if i == sel:
            # Pilihan yang dipilih diapit panah ▶ dan ◀, teksnya oranye tebal.
            teks = f"▶ {teks} ◀"[:dalam]
        kiri_pad = (dalam - len(teks)) // 2
        isi = " " * kiri_pad + teks + " " * (dalam - kiri_pad - len(teks))
        tampil = warna(isi, ORANYE) if i == sel else isi
        baris.append(warna("│", ORANYE) + tampil + warna("│", ORANYE))
        if i < len(MENU_UTAMA) - 1:
            baris.append(warna("├", ORANYE) + warna("─" * dalam, ORANYE) + warna("┤", ORANYE))
    baris.append(warna("╰", ORANYE) + warna("─" * dalam, ORANYE) + warna("╯", ORANYE))
    return baris


# Layar menu utama terakhir yang digambar, dan ukurannya. Disimpan terpisah dari FLASH FASTBOOT ROM.
MENU_UTAMA_FRAME_TERAKHIR = [None]
MENU_UTAMA_UKURAN_TERAKHIR = [None]
MENU_UTAMA_KUNCI = threading.RLock()


def utama_gambar(baris):
    """Menggambar menu utama. Kalau ukuran layar berubah, layar dibersihkan sekali lalu digambar ulang.
    Kalau layar lebih sempit dari 40 kolom atau lebih pendek dari menu, yang tampil hanya pesan."""
    with MENU_UTAMA_KUNCI:
        MENU_UTAMA_FRAME_TERAKHIR[0] = baris
        ukuran = rom_ukuran()
        terminal = sys.stdout.isatty()
        if terminal and MENU_UTAMA_UKURAN_TERAKHIR[0] not in (None, ukuran):
            sys.stdout.write("\033[H\033[2J")
            sys.stdout.flush()
        MENU_UTAMA_UKURAN_TERAKHIR[0] = ukuran
        if terminal and (ukuran[0] < LEBAR_MENU_UTAMA or len(baris) > ukuran[1]):
            baris = rom_pesan_sempit(ukuran[0])[:ukuran[1]]
        return _gambar_ulang(baris)


@contextlib.contextmanager
def utama_penjaga_ukuran():
    """Selama menu utama menunggu tombol, ukuran layar dicek tiap 0,3 detik. Kalau berubah, menu terakhir
    digambar ulang tanpa perlu menekan tombol. Penjaga berhenti sebelum submenu dibuka."""
    berhenti = threading.Event()

    def jaga():
        while not berhenti.wait(0.3):
            with MENU_UTAMA_KUNCI:
                if MENU_UTAMA_FRAME_TERAKHIR[0] is not None and rom_ukuran() != MENU_UTAMA_UKURAN_TERAKHIR[0]:
                    utama_gambar(MENU_UTAMA_FRAME_TERAKHIR[0])

    penjaga = threading.Thread(target=jaga, daemon=True)
    penjaga.start()
    try:
        yield
    finally:
        berhenti.set()
        penjaga.join(1)


def tampilkan_menu_utama(sel):
    """Menggambar menu utama dengan pilihan sel."""
    return utama_gambar(baris_menu_utama(sel))


def baca_tombol():
    """Membaca satu tombol tanpa perlu Enter. Mengembalikan 'UP', 'DOWN', 'ENTER', atau teks yang diketik.
    Tombol Enter dari bar Termux dan dari keyboard sama-sama dibaca sebagai 'ENTER'.
    Kalau masukan bukan terminal (misalnya dijalankan dari skrip), dipakai input biasa: w/k naik, s/j turun, kosong = Enter."""
    if not sys.stdin.isatty():
        jawaban = input().strip().lower()
        if jawaban == "":
            return "ENTER"
        if jawaban in ("w", "k"):
            return "UP"
        if jawaban in ("s", "j"):
            return "DOWN"
        return jawaban
    fd = sys.stdin.fileno()
    lama = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        tombol = os.read(fd, 1)
        if tombol == b"\x1b":
            # Panah dikirim sebagai ESC [ A / ESC [ B (atau ESC O A / ESC O B). ESC sendiri juga mungkin.
            if select.select([fd], [], [], 0.05)[0]:
                sisa = os.read(fd, 2)
                if sisa in (b"[A", b"OA"):
                    return "UP"
                if sisa in (b"[B", b"OB"):
                    return "DOWN"
            return "ESC"
        if tombol in (b"\r", b"\n"):
            return "ENTER"
        if tombol == b"\x03":
            raise KeyboardInterrupt
        return tombol.decode("utf-8", "ignore")
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, lama)


def bersihkan_layar():
    """Mengosongkan layar sebelum menu digambar ulang, supaya yang tampil hanya menu."""
    if sys.stdout.isatty():
        sys.stdout.write("\033[H\033[2J\033[3J")
        sys.stdout.flush()


def jeda():
    """Menahan hasil aksi di layar sampai Enter ditekan, sebelum menu digambar ulang."""
    ask("\n" + INDENT + warna(tr("Tekan Enter untuk kembali ke menu..."), ABU_TEKS))


def garis_abu(lebar=None):
    print(INDENT + warna("─" * lebar_teks(lebar), ABU))


def garis_oranye(lebar=None):
    print(INDENT + warna("━" * lebar_teks(lebar), ORANYE))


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


PESAN_BANYAK_USB = "Ada lebih dari satu perangkat USB terhubung. Cabut yang lain, sisakan hp, lalu pilih 1 lagi."
# Cek hp menunggu izin USB dari popup paling lama sekian detik. Lewat itu, menu kembali tanpa Termux ditutup.
CEK_USB_TIMEOUT = 30
PESAN_IZIN_USB = "GAGAL: izin USB belum diberikan."
HINT_IZIN_USB = "Pilih 1 (CEK FASTBOOT), lalu tekan Oke pada popup."
# Dipakai kalau termux-usb tidak melihat perangkat sama sekali. Di sini cabut-pasang kabel memang perlu.
HINT_HP_TIDAK_TERBACA = "Cabut dan pasang ulang kabel OTG, pastikan hp dalam mode fastboot, lalu pilih 1 (CEK FASTBOOT)."


def pesan_izin_usb():
    """Dua baris: penyebab dan langkah berikutnya. Dipakai kalau izin belum diberikan atau batas waktu habis."""
    return tr(PESAN_IZIN_USB) + "\n" + tr(HINT_IZIN_USB)


PESAN_HP_DIAM = "GAGAL: hp tidak menjawab perintah fastboot."
HINT_HP_DIAM = "Hp masih dalam mode fastboot, tetapi tidak membalas. Pilih 1 untuk coba lagi. Rincian langkah ada di usb.log."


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



def pick_device(cetak=None):
    cetak = cetak or cetak_bungkus
    devices = list_usb_devices()
    if not devices:
        cetak(tr("Hp belum terbaca lewat USB."))
        cetak(tr("Pastikan hp dalam mode fastboot, kabel OTG terpasang rapat, dan kabelnya bisa mengirim data."))
        return None
    if len(devices) > 1:
        raise PerangkatBanyak()
    return devices[0]


def kode_argumen(args):
    """Argumen worker sebagai teks yang hanya berisi huruf, angka, '-' dan '_'. Tanpa spasi dan tanda khusus,
    jadi jalur file dengan spasi (misalnya 'images lunaris AOSP') tidak terpecah saat lewat termux-usb -e.
    Setiap teks diawali 'k' supaya tidak pernah kosong. Sisi worker membukanya lagi dengan arg_dari_kode."""
    keluar = []
    for a in args:
        kode = base64.urlsafe_b64encode(a.encode("utf-8")).decode("ascii").rstrip("=")
        keluar.append("k" + kode)
    return keluar


def arg_dari_kode(teks):
    """Kebalikan kode_argumen. ValueError kalau teks tidak valid."""
    if not teks.startswith("k"):
        raise ValueError("argumen worker tidak valid")
    isi = teks[1:]
    return base64.urlsafe_b64decode((isi + "=" * (-len(isi) % 4)).encode("ascii")).decode("utf-8")


def run_worker(args, batas=None):
    """Menjalankan flashmate.py --worker dengan izin USB dari termux-usb, untuk cek hp dari menu.
    Keluaran worker dikembalikan sebagai (berhasil, teks) supaya menu yang menampilkannya.
    Kalau ada lebih dari satu perangkat USB, tidak ada yang dipilih: program berhenti dengan pesan PESAN_BANYAK_USB.
    batas (detik): kalau izin USB tidak dijawab sampai batas itu, termux-usb dihentikan dan dikembalikan
    pesan izin USB. Tanpa batas, program menunggu selamanya kalau popup tidak pernah dijawab."""
    if not list_usb_devices():
        return False, tr("Hp belum terbaca lewat USB.") + "\n" + tr(HINT_HP_TIDAK_TERBACA)
    try:
        dev = pick_device()
    except FbError as e:
        return False, tr("GAGAL: {e}", e=e)
    except PerangkatBanyak:
        return False, tr(PESAN_BANYAK_USB)
    if dev is None:
        return False, ""
    # -u: keluaran worker tidak ditahan di buffer, jadi tiap baris langsung sampai ke sini.
    cmd = " ".join([f"python3 -u {shlex.quote(SELF)} --worker"] + [shlex.quote(a) for a in kode_argumen(args)])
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


def _baca_baru(jalur, posisi, dekoder):
    """Teks baru di file sejak posisi. Mengembalikan (teks, posisi_baru). File yang belum ada dianggap kosong."""
    try:
        with open(jalur, "rb") as f:
            f.seek(posisi)
            data = f.read()
    except OSError:
        data = b""
    return dekoder.decode(data), posisi + len(data)


def _pecah_baris(sisa, teks):
    """Memisahkan teks menjadi baris yang sudah lengkap dan sisa yang belum diakhiri Enter."""
    potongan = (sisa + teks).split("\n")
    return [b.rstrip("\r") for b in potongan[:-1]], potongan[-1]


def _format_waktu(detik):
    return "%02d:%02d" % (detik // 60, detik % 60)


def _info_target(state):
    kode = state.target["product"]
    mx = state.target["max_download"]
    anti = state.target["anti"]
    nama = state.target.get("nama") or tr("tidak terbaca")
    return [
        ("Perangkat", nama),
        ("Codename", kode),
        ("Serial", state.target["serial"] or "-"),
        ("Slot aktif", img_teks_slot(state.target)),
        ("Batas kiriman hp", human(mx) if isinstance(mx, int) else "-"),
        ("Antirollback perangkat", str(anti) if anti is not None else "-"),
        ("Status CRC", tr("aktif") if state.target["crc"] else tr("tidak aktif")),
    ]


def _baris_info_port(state):
    """Empat baris info layar FLASH ROM PORT: perangkat (nama pasar), codename, serial, slot aktif.
    Batas kiriman, antirollback, dan CRC tidak ditampilkan di layar ini."""
    t = state.target
    return [
        baris_info_kanan("Perangkat", t.get("nama") or tr("tidak terbaca")),
        baris_info_kanan("Codename", t["product"]),
        baris_info_kanan("Serial", t["serial"] or "-"),
        baris_info_kanan("Slot aktif", img_teks_slot(t)),
    ]


def _baris_status_ringkas(kode, detik, jumlah):
    """Satu baris status: keadaan flash, lama berjalan, dan jumlah baris log yang diterima."""
    if kode is None:
        nilai, gaya = tr("flash berjalan"), ORANYE
    elif kode == 0:
        nilai, gaya = tr("selesai"), TEBAL
    else:
        nilai, gaya = " %s · %s %d " % (tr("GAGAL"), tr("kode"), kode), "1;30;48;5;208"
    return (INDENT + warna(tr("Status") + " ", ABU_TEKS) + warna(nilai, gaya)
            + warna("  ·  %s  ·  %s %d" % (_format_waktu(detik), tr("baris"), jumlah), TEBAL))


_RE_LANGKAH = re.compile(r"^\[(\d+)/(\d+)\]\s*(.*)$")
_RE_KIRIM = re.compile(r"Kirim bagian (\d+)/(\d+)")


def _posisi_dari_log(baris_log):
    """Posisi flash menurut log asli yang dicetak script: langkah terakhir "[n/m] ...", dan bagian
    terakhir yang dikirim untuk langkah itu. Semua diambil langsung dari teks log, tidak ditebak."""
    langkah = None
    bagian = None
    for b in baris_log:
        cocok = _RE_LANGKAH.match(b.strip())
        if cocok:
            langkah = (int(cocok.group(1)), int(cocok.group(2)), cocok.group(3).strip())
            bagian = None
            continue
        kirim = _RE_KIRIM.search(b)
        if kirim and langkah:
            bagian = (int(kirim.group(1)), int(kirim.group(2)))
    return langkah, bagian


def _baris_proses(baris_log, kode_akhir, progres=None):
    """Bagian proses di layar, gaya layar pengecekan file. Nama langkah, bagian, dan nomor langkah
    diambil dari log asli script. Sedang menampilkan teks log sebelum " dari " (sama seperti log)."""
    lebar = lebar_teks()
    langkah, bagian = _posisi_dari_log(baris_log)
    if langkah is None:
        persen, sedang, sudah = 0, tr("menyiapkan"), None
    else:
        n, m, teks = langkah
        persen = min(100, n * 100 // m) if m else 0
        sedang = teks.split(" dari ")[0]
        if bagian:
            sedang += " · " + tr("bagian {a}/{b}", a=bagian[0], b=bagian[1])
        sudah = tr("{n} dari {m} langkah", n=n, m=m)
    if progres and progres[1] > 0:
        # Persen dari ukuran byte yang sudah terkirim, supaya bar ikut bergerak selama gambar besar
        persen = min(100, progres[0] * 100 // progres[1])
    keluar = [
        INDENT + warna(tr("Flash ROM"), TEBAL),
        baris_info_kanan("Keseluruhan", "%d%%" % persen),
        baris_bar(persen),
        baris_info_kanan("Sedang", sedang),
    ]
    if sudah:
        keluar.append(baris_info_kanan("Sudah", sudah))
    if kode_akhir is None:
        for b in textwrap.wrap(tr("Harap tunggu sampai selesai. Jangan tutup Termux."), lebar):
            keluar.append(INDENT + warna(b, ABU_TEKS))
    return keluar



def _layar_flash(state, pra, detik, baris_log, kode, alasan, progres=None):
    """Isi layar flash FLASH ROM PORT sebagai daftar baris. Pesan GAGAL tampil di bawah garis paling bawah,
    hanya saat gagal. (FLASH FASTBOOT ROM memakai tampilkan_flash_rom.)"""
    lebar = lebar_teks()
    keluar = [baris_header_rom(state.judul), _garis_tebal()]
    if state.target:
        keluar.extend(_baris_info_port(state))
    if pra:
        keluar.append(_garis_tipis())
        for gaya, p in pra:
            # Pesan Flashmate ditampilkan lengkap di layar. Pesan ini tidak ditulis ke file log.
            if gaya == "K" and "\t" in p:
                # Baris tabel: label di kiri, nilai rata kanan (sama dengan bagian info)
                kiri, nilai = p.split("\t", 1)
                keluar.append(baris_info_kanan(kiri, nilai))
                continue
            for b in textwrap.wrap(p, lebar) or [""]:
                keluar.append(INDENT + warna(b, gaya))
    keluar.append(_garis_tipis())
    keluar.append(_baris_status_ringkas(kode, detik, len(baris_log)))
    keluar.append(_garis_tipis())
    keluar.extend(_baris_proses(baris_log, kode, progres))
    keluar.append(_garis_tebal())
    if alasan:
        for b in textwrap.wrap(alasan, lebar) or [""]:
            keluar.append(INDENT + warna(b, ORANYE))
        for hint in (tr("Hp belum selesai di-flash."),
                     tr("Untuk flash dari awal, buka menu ini lagi: pilih 1 (CEK FASTBOOT), lalu 1 (PILIH FOLDER ROM), lalu 1 (JALANKAN).")):
            for b in textwrap.wrap(hint, lebar):
                keluar.append(INDENT + warna(b, ABU_TEKS))
    return keluar


def _garis_tebal():
    return INDENT + warna("━" * lebar_teks(), ORANYE)


def _garis_tipis():
    return INDENT + warna("─" * lebar_teks(), ABU)



def _gambar_flash(state, pra, detik, baris_log, kode, alasan, progres=None):
    """Menggambar layar flash. FLASH ROM PORT memakai layar lamanya; FLASH FASTBOOT ROM memakai bingkai 40 kolom."""
    if state.port:
        return _gambar_ulang(_layar_flash(state, pra, detik, baris_log, kode, alasan, progres), hanya_berubah=True)
    return rom_gambar(tampilkan_flash_rom(state, pra, detik, baris_log, kode, alasan, progres), hanya_berubah=True)


# Baris yang terakhir tampil di layar. Dipakai mode hanya_berubah: hanya baris yang isinya berubah
# yang ditulis ulang, jadi baris yang sama tidak dihapus lalu digambar lagi tiap pembaruan.
_LAYAR_TERTULIS = [None]


def _gambar_ulang(baris, hanya_berubah=False):
    """Menggambar layar dari baris 1. Tiap baris ditulis di nomor barisnya sendiri, jadi layar tidak perlu
    dikosongkan dulu (tidak ada kedipan). Tidak ada baris baru yang menggulung layar, jadi gambar lama
    tidak tertinggal di riwayat layar."""
    if not sys.stdout.isatty():
        for b in baris:
            sys.stdout.write(b + "\n")
        sys.stdout.flush()
        return len(baris)
    lama = _LAYAR_TERTULIS[0]
    if hanya_berubah and lama is not None and len(lama) == len(baris):
        keluar = ["\033[%d;1H\033[K%s" % (nomor, b) for nomor, (b, l) in enumerate(zip(baris, lama), start=1) if b != l]
        if keluar:
            sys.stdout.write("".join(keluar))
            sys.stdout.flush()
        _LAYAR_TERTULIS[0] = list(baris)
        return len(baris)
    # Hapus baris dulu, baru tulis teksnya. Kalau penghapusan dikirim setelah teks yang tepat 40 kolom,
    # kolom terakhir (sisi kanan bingkai) ikut terhapus di Termux.
    keluar = ["\033[%d;1H\033[K%s" % (nomor, b) for nomor, b in enumerate(baris, start=1)]
    # Sisa layar di bawah bingkai dihapus, mulai dari baris pertama di bawah bingkai. Tidak mulai dari
    # akhir baris terakhir, karena di sana penghapusan ikut memotong sudut kanan bawah bingkai.
    # Kalau bingkai setinggi layar, tidak ada sisa di bawahnya yang perlu dihapus.
    tinggi = tinggi_layar()
    if not baris:
        keluar.append("\033[1;1H\033[J")
    elif len(baris) < tinggi:
        keluar.append("\033[%d;1H\033[J" % (len(baris) + 1))
    sys.stdout.write("".join(keluar))
    sys.stdout.flush()
    _LAYAR_TERTULIS[0] = list(baris)
    return len(baris)


def _hapus_berkas(jalur):
    if jalur:
        try:
            os.remove(jalur)
        except OSError:
            pass


def _simpan_log_terakhir(jalur):
    """Log flash yang gagal disimpan sebagai satu file, ditimpa setiap gagal. Isinya hanya keluaran script.
    Mengembalikan jalur file itu, atau None."""
    if not jalur:
        return None
    try:
        if os.path.getsize(jalur) == 0:
            os.remove(jalur)
            return None
        tujuan = os.path.join(FOLDER_LOG, LOG_TERAKHIR)
        os.replace(jalur, tujuan)
        return tujuan
    except OSError:
        return None


def _hapus_log_kosong(jalur):
    """File log yang kosong tidak perlu disimpan. Mengembalikan True kalau file dihapus."""
    try:
        kosong = os.path.getsize(jalur) == 0
    except OSError:
        kosong = True
    if kosong:
        try:
            os.remove(jalur)
        except OSError:
            pass
    return kosong



def _tampil_flash(state, proses, jalur, status, posisi_usb, cetak=None):
    """Menampilkan layar flash selama worker berjalan. Baris script dibaca dari file log, pesan Flashmate
    dibaca dari file status (lihat worker: MULAI, P, F, R, S). cetak menampung pesan yang muncul sebelum flash dimulai."""
    cetak = cetak or cetak_bungkus
    dek_log = codecs.getincrementaldecoder("utf-8")(errors="replace")
    dek_st = codecs.getincrementaldecoder("utf-8")(errors="replace")
    pos_log = pos_st = 0
    sisa_log = sisa_st = ""
    pra, baris_log = [], []
    mulai = None
    kode_akhir = None
    progres = None
    alasan = None
    terakhir = None
    while True:
        selesai = proses.poll() is not None
        teks_st, pos_st = _baca_baru(status, pos_st, dek_st)
        baris_st, sisa_st = _pecah_baris(sisa_st, teks_st)
        for b in baris_st:
            if b == "MULAI":
                mulai = time.monotonic()
                if state.port:
                    # FLASH ROM PORT lama membersihkan layar dulu. FLASH FASTBOOT ROM digambar ulang di tempat.
                    bersihkan_layar()
                sembunyikan_kursor()
            elif b.startswith("P "):
                pra.append((TEBAL, b[2:]))
            elif b.startswith("W "):
                pra.append((ORANYE, b[2:]))
            elif b.startswith("F "):
                alasan = b[2:]
            elif b.startswith("K "):
                pra.append(("K", b[2:]))
            elif b.startswith("R "):
                try:
                    _, a, t = b.split()
                    progres = (int(a), int(t))
                except ValueError:
                    pass
            elif b.startswith("S "):
                try:
                    kode_akhir = int(b[2:])
                except ValueError:
                    kode_akhir = 1
        teks_log, pos_log = _baca_baru(jalur, pos_log, dek_log)
        baru, sisa_log = _pecah_baris(sisa_log, teks_log)
        baris_log.extend(baru)
        if mulai is not None:
            detik = int(time.monotonic() - mulai)
            kunci = (len(baris_log), detik, kode_akhir, alasan, len(pra), progres)
            if kunci != terakhir and not selesai:
                _gambar_flash(state, pra, detik, baris_log, kode_akhir, alasan, progres)
                terakhir = kunci
        if selesai:
            break
        time.sleep(0.2)
    if sisa_log:
        baris_log.append(sisa_log)
    kode_proses = proses.returncode
    keluaran = (proses.stderr.read() or "").strip()
    catat_usb("-r", f"selesai, kode {kode_proses}")
    if keluaran:
        catat_usb("-r", "keluaran lain: " + " | ".join(keluaran.splitlines()))
    if mulai is None:
        # Worker belum sempat mulai flash: pesan biasa, tanpa layar flash.
        for _, p in pra:
            cetak(p)
        if alasan:
            cetak(alasan)
        elif kode_proses != 0:
            if fbusb.worker_mulai_sejak(posisi_usb):
                cetak(tr("GAGAL: Flashmate berhenti sebelum flash dimulai (kode {kode}).", kode=kode_proses))
            else:
                # termux-usb menolak sebelum worker jalan (misalnya Batal di popup): pesan izin USB, sama seperti di cek hp.
                cetak(pesan_izin_usb())
        if not _hapus_log_kosong(jalur):
            _simpan_log_terakhir(jalur)
        return
    if kode_akhir is None:
        # Worker berhenti tanpa menulis S: anggap gagal.
        kode_akhir = kode_proses or 1
        if not alasan:
            alasan = tr("GAGAL: Flashmate berhenti sebelum selesai.")
    detik = int(time.monotonic() - mulai)
    _gambar_flash(state, pra, detik, baris_log, kode_akhir, alasan, progres)
    if kode_akhir == 0 and not alasan:
        _hapus_berkas(jalur)
    else:
        tujuan = _simpan_log_terakhir(jalur)
        if tujuan:
            if state.port:
                print(tr("Log disimpan ke: {jalur}", jalur=tujuan))
            else:
                rom_cetak_log(tujuan)



def jalankan_flash(state, mode="rom-run", cetak=None):
    """Menjalankan flash_all.sh yang asli lewat worker. Layar menampilkan baris dari script apa adanya.
    mode "rom-port": FLASH ROM PORT (tanpa pemeriksaan antirollback, file, dan CRC).
    cetak: tempat pesan yang muncul sebelum flash dimulai. FLASH FASTBOOT ROM menampungnya untuk ditampilkan di menu."""
    cetak = cetak or cetak_bungkus
    _LAYAR_TERTULIS[0] = None  # flash mulai dari layar penuh, bukan dari sisa layar sebelumnya
    try:
        dev = pick_device(cetak)
    except FbError as e:
        cetak(tr("GAGAL: {e}", e=e))
        return
    except PerangkatBanyak:
        cetak(tr(PESAN_BANYAK_USB))
        return
    if dev is None:
        return
    berkas, jalur = buka_file_log()
    if berkas is not None:
        berkas.close()
    if jalur is None:
        cetak(tr("Flash dibatalkan karena log tidak bisa dibuat."))
        return
    os.makedirs(RUN_FOLDER, exist_ok=True)
    status = os.path.join(RUN_FOLDER, os.path.basename(jalur) + ".status")
    if os.path.exists(status):
        # Nama log sekarang tetap, jadi file status flash sebelumnya harus dihapus dulu. Worker menambah isinya.
        os.remove(status)
    args = [mode, state.folder, state.target["product"], state.target["serial"], jalur, status]
    cmd = " ".join([f"python3 -u {shlex.quote(SELF)} --worker"] + [shlex.quote(a) for a in kode_argumen(args)])
    catat_usb("-r", f"mulai, {dev}")
    posisi_usb = fbusb.posisi_log()
    proses = subprocess.Popen(["termux-usb", "-r", "-E", "-e", cmd, dev],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    _tampil_flash(state, proses, jalur, status, posisi_usb, cetak)
    # Worker sudah dijalankan (berhasil atau gagal). Pemanggil memakai ini untuk memilih Enter ke menu utama.
    return True


class RomState:
    def __init__(self):
        self.folder = None
        self.script = None
        self.blocked = False
        self.plan_blocked = False
        self.target = None
        self.pesan_cek = ""
        self.hint_cek = ""
        self.judul = "FLASH FASTBOOT ROM"
        # True untuk FLASH ROM PORT: layar info 3 baris dan pesan GAGAL di bawah garis paling bawah
        self.port = False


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


def baris_header_rom(judul="FLASH FASTBOOT ROM"):
    kiri, kanan = "FLASHMATE", judul
    return INDENT + warna(kiri, ORANYE) + " " * (lebar_teks() - len(kiri) - len(kanan)) + warna(kanan, TEBAL)


def tampilkan_header_rom(judul="FLASH FASTBOOT ROM"):
    print(baris_header_rom(judul))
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



def tampilkan_menu_rom(state, pilihan, sel):
    """Layar menu FLASH FASTBOOT ROM dalam bingkai 40 kolom: info perangkat, folder dan status, pesan, lalu pilihan.
    Tiap bagian dipisah garis. Pilihan yang dipilih diapit ▶ dan ◀."""
    b = [rom_bingkai_atas(), rom_header(state.judul), rom_garis()]
    if state.target:
        for label, nilai in _info_target(state):
            b.append(rom_info(label, nilai))
        b.append(rom_garis())
    if state.folder:
        b.append(rom_info("Folder", os.path.basename(state.folder.rstrip("/")) or state.folder))
        b.append(rom_info("Status", status_rom(state)))
        b.append(rom_garis())
    if state.pesan_cek:
        b += rom_teks(state.pesan_cek, TEBAL)
        if state.hint_cek:
            b += rom_teks(state.hint_cek, ABU_TEKS)
        b.append(rom_garis())
    for i, (_, teks) in enumerate(pilihan):
        if i:
            b.append(rom_garis())
        b.append(rom_pilihan(teks, i == sel))
    b.append(rom_bingkai_bawah())
    return b


def jeda_rom(ke_menu_utama=False):
    """Hasil aksi tampil, lalu Enter. Gaya layar Pemasangan.
    ke_menu_utama=True dipakai setelah flash dijalankan: Enter kembali ke menu utama."""
    if ke_menu_utama:
        print(INDENT + warna(tr("Tekan Enter untuk kembali ke menu utama..."), ABU_TEKS))
    else:
        print(INDENT + warna(tr("Tekan Enter untuk kembali ke menu..."), ABU_TEKS))
    garis_oranye()
    ask("")



def pilih_folder(state):
    """Daftar folder ROM di penyimpanan HP dalam bingkai 40 kolom. Nama yang tidak muat dipotong dari kanan.
    Pilih dengan panah lalu Enter: folder diperiksa. Kembali kembali ke menu tanpa pesan."""
    state.pesan_cek = ""
    state.hint_cek = ""
    kandidat = cari_folder_rom()
    if kandidat is None:
        state.pesan_cek = tr("Akses penyimpanan HP belum ada. Jalankan ulang perintah awal, lalu izinkan akses penyimpanan.")
        return
    pesan = ""
    if not kandidat:
        pesan = tr("Tidak ada folder ROM di penyimpanan HP. Folder ROM harus berisi folder images dan flash_all.sh. "
                   "Ekstrak paket ROM dulu, lalu pilih PILIH FOLDER ROM lagi.")
    sel = 0
    jumlah = len(kandidat) + 1
    while True:
        rom_gambar(tampilkan_pilih_folder_rom(state, kandidat, sel, pesan))
        tombol = baca_tombol()
        if tombol == "UP":
            sel = (sel - 1) % jumlah
        elif tombol == "DOWN":
            sel = (sel + 1) % jumlah
        elif tombol == "ENTER":
            if sel == len(kandidat):
                return
            jalur = kandidat[sel]
            if not adalah_folder_rom(jalur):
                reset_folder(state)
                state.pesan_cek = tr("Folder tidak ditemukan. Pilihan folder sebelumnya dihapus. Pilih folder ROM lagi.")
                return
            periksa_folder(state, jalur)
            return


def cetak_bungkus(teks, lebar=None):
    """Cetak pesan dengan INDENT di kiri, dipotong per baris supaya tidak melewati lebar layar."""
    for baris in textwrap.wrap(teks, lebar_teks(lebar)) or [""]:
        print(INDENT + baris)


def potong_kanan(teks, batas):
    """Potong teks dari kanan dengan '…' supaya muat dalam batas kolom."""
    if len(teks) <= batas:
        return teks
    return teks[:max(batas - 1, 0)] + "…"


def baris_info_kanan(label, nilai, kode_nilai=TEBAL):
    """Satu baris: label abu-abu di kiri, nilai tebal di kanan. Nilai dipotong dari kanan.
    kode_nilai bisa diganti (misalnya oranye untuk Gagal)."""
    lebar = lebar_teks()
    kiri = tr(label)
    nilai = potong_kanan(nilai, lebar - len(kiri) - 1)
    return INDENT + warna(kiri, ABU_TEKS) + " " * (lebar - len(kiri) - len(nilai)) + warna(nilai, kode_nilai)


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
    """Layar progres pemeriksaan folder ROM dalam bingkai 40 kolom. Digambar ulang di tempat yang sama, tanpa berkedip.
    Setelah selesai tidak ada layar hasil: program kembali ke menu, yang menampilkan pesannya."""

    def __init__(self, jalur, script):
        self.folder = os.path.basename(jalur.rstrip("/")) or jalur
        self.script = script
        self.sedang = ""
        self.sudah = 0
        self.total_file = 0
        self.persen = 0
        self.catatan = []
        self._terakhir = None

    def mulai(self):
        sembunyikan_kursor()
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
        if kunci != self._terakhir:
            self._terakhir = kunci
            self._tampil()

    def _tampil(self):
        rom_gambar(tampilkan_periksa_rom("FLASH FASTBOOT ROM", self.folder, self.script, tr("memeriksa"),
                                            self.sedang, self.sudah, self.total_file, self.persen))


def periksa_folder(state, jalur):
    """Memeriksa file folder ROM dengan layar progres. Setelah selesai tidak ada layar hasil:
    program kembali ke menu, dan menu menampilkan pesannya."""
    src = FileRomSource(jalur)
    scripts = list_scripts(src)
    if not scripts:
        reset_folder(state)
        state.pesan_cek = tr("Tidak ada script flash (flash_all.sh) di folder ini. Pastikan paket sudah diekstrak.")
        return
    layar = LayarPemeriksaan(jalur, scripts[0])
    layar.mulai()
    try:
        result = verify.verify_rom(src, scripts[0], log=layar.catat, kemajuan=layar.kemajuan)
    except OSError as e:
        reset_folder(state)
        state.pesan_cek = tr("GAGAL memeriksa file: {e}", e=e)
        return
    state.folder = jalur
    state.script = scripts[0]
    state.blocked = result.blocked
    state.plan_blocked = False
    if result.blocked:
        state.pesan_cek = tr("FLASH DIBLOKIR: ada file korup atau hilang.")
    else:
        state.pesan_cek = tr("Pemeriksaan selesai. Folder siap dipakai.")


def simpan_target(dev, nama="", slot=None):
    """Dipanggil worker setelah hp terbaca: codename, serial, nama pasar, dan slot aktif disimpan supaya menu bisa menampilkannya."""
    try:
        os.makedirs(os.path.dirname(TARGET_FILE), exist_ok=True)
        with open(TARGET_FILE, "w", encoding="utf-8") as f:
            json.dump({"product": dev.product, "serial": dev.serial, "nama": nama, "slot": slot,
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
        "nama": str(d.get("nama", "") or "").strip(),
        "slot": d.get("slot") if isinstance(d.get("slot"), str) else None,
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
    tampilkan_header_rom(state.judul)
    tampilkan_info("Codename", tr("belum dicek"))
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
    _, teks = run_worker(["rom-info"], batas=CEK_USB_TIMEOUT)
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
    """JALANKAN: layar Lanjutkan flash? lalu flash lewat worker. True kalau flash sudah berjalan (berhasil atau gagal),
    supaya Enter kembali ke menu utama. Kalau gagal sebelum flash dimulai, pesannya tampil di menu."""
    if ada_banyak_usb():
        state.pesan_cek = rom_ganti_nomor(tr(PESAN_BANYAK_USB))
        state.hint_cek = ""
        return False
    if not konfirmasi_rom(state):
        state.pesan_cek = ""
        state.hint_cek = ""
        return False
    hapus_rencana_gagal()
    tampung = []
    sudah = jalankan_flash(state, cetak=tampung.append)
    if os.path.exists(RENCANA_GAGAL_FILE):
        state.plan_blocked = True
    if tampung:
        state.pesan_cek = rom_ganti_nomor(tampung[0])
        state.hint_cek = " ".join(rom_ganti_nomor(t) for t in tampung[1:])
        return False
    # True hanya kalau flash benar-benar dijalankan. Batal (Tidak) dan gagal sebelum flash dimulai tidak termasuk.
    return bool(sudah)



def menu_fastboot_rom():
    """Menu FLASH FASTBOOT ROM, dengan penjaga ukuran layar yang aktif selama menu ini tampil."""
    with rom_penjaga_ukuran():
        _menu_fastboot_rom()


def _menu_fastboot_rom():
    """Menu FLASH FASTBOOT ROM: panah atas-bawah lalu Enter, tanpa nomor. Layar digambar ulang di tempat yang sama."""
    state = RomState()
    sel = 0
    sembunyikan_kursor()
    while True:
        pilihan = rom_pilihan_menu(state)
        sel = min(sel, len(pilihan) - 1)
        rom_gambar(tampilkan_menu_rom(state, pilihan, sel))
        tombol = baca_tombol()
        if tombol == "UP":
            sel = (sel - 1) % len(pilihan)
        elif tombol == "DOWN":
            sel = (sel + 1) % len(pilihan)
        elif tombol == "ENTER":
            kode = pilihan[sel][0]
            sel = 0
            if kode == "kembali":
                return
            if kode == "cek":
                cek_fastboot_rom(state)
            elif kode == "pilih":
                pilih_folder(state)
            elif kode == "jalankan" and jalankan_rom(state):
                # Flash sudah dijalankan: setelah Enter kembali ke menu utama.
                rom_jeda_menu_utama()
                return


# ---------- FLASH FASTBOOT ROM: bingkai 40 kolom ----------
# Layar kotak 40 kolom. Pilihan dipilih dengan panah atas-bawah lalu Enter, tanpa nomor.
# Layar digambar ulang di tempat yang sama (_gambar_ulang), jadi tidak berkedip.
ROM_LEBAR = 40
ROM_DALAM = ROM_LEBAR - 2  # lebar di dalam bingkai kiri dan kanan
ROM_TEKS = ROM_DALAM - 2  # lebar teks, dengan satu spasi di kiri dan kanan
ROM_LABEL_FLASH = {"Batas kiriman hp": "Batas kiriman", "Antirollback perangkat": "Antirollback", "Status CRC": "CRC"}
ROM_PERINGATAN = ("Flash bisa menghapus data, jadi cadangkan dulu, sebelum melakukan flashing rom. "
                  "Selama flashing rom berjalan, hp yang menjalankan Termux tidak boleh mati layarnya, "
                  "ditutup, atau ditekan tombolnya.")


# Layar FLASH FASTBOOT ROM digambar ulang kalau ukuran layar berubah (cubit zoom di Termux).
# Termux menyusun ulang isi layar saat jumlah kolomnya berubah, dan tampilan lama tertinggal
# kalau tidak dibersihkan. Penjaga di latar belakang memeriksa ukuran tiap 0,3 detik, jadi perubahan
# juga terdeteksi saat Flashmate sedang menunggu tombol atau menunggu hp.
ROM_FRAME_TERAKHIR = [None]
ROM_UKURAN_TERAKHIR = [None]
ROM_KUNCI = threading.RLock()


def rom_ukuran():
    """Lebar dan tinggi layar terminal sekarang (kolom, baris)."""
    try:
        ukuran = os.get_terminal_size(sys.stdout.fileno())
        return (ukuran.columns, ukuran.lines)
    except OSError:
        return (ROM_LEBAR, 40)


def rom_pesan_sempit(kolom):
    """Layar lebih sempit dari 40 kolom atau lebih pendek dari isinya: bingkai tidak muat, jadi yang tampil hanya pesan."""
    teks = tr("Tulisan terlalu besar. Perkecil tulisan dengan cubit, lalu layar akan digambar ulang otomatis.")
    return textwrap.wrap(teks, width=max(kolom - 1, 8))


def rom_gambar(baris, hanya_berubah=False):
    """Menggambar layar FLASH FASTBOOT ROM. Kalau ukuran layar berubah, riwayat layar ikut dibersihkan lalu
    layar digambar ulang tanpa dikosongkan dulu, jadi tidak ada kilatan kosong. Kalau layar lebih sempit
    dari 40 kolom atau lebih pendek dari isinya, yang tampil hanya pesan."""
    with ROM_KUNCI:
        ROM_FRAME_TERAKHIR[0] = baris
        ukuran = rom_ukuran()
        terminal = sys.stdout.isatty()
        if terminal and ROM_UKURAN_TERAKHIR[0] not in (None, ukuran):
            # \033[3J menghapus riwayat, jadi sisa gambar lama tidak tertinggal saat digulir.
            # Tidak memakai \033[2J: _gambar_ulang menulis ulang tiap baris dan menghapus sisa di bawahnya.
            sys.stdout.write("\033[H\033[3J")
            sys.stdout.flush()
            _LAYAR_TERTULIS[0] = None
        ROM_UKURAN_TERAKHIR[0] = ukuran
        if terminal and (ukuran[0] < ROM_LEBAR or len(baris) > ukuran[1]):
            baris = rom_pesan_sempit(ukuran[0])[:ukuran[1]]
        return _gambar_ulang(baris, hanya_berubah)


@contextlib.contextmanager
def rom_penjaga_ukuran():
    """Selama menu FLASH FASTBOOT ROM tampil, ukuran layar dicek tiap 0,3 detik. Kalau berubah, layar terakhir
    digambar ulang. Kalau ukurannya sama, tidak ada yang digambar, jadi tidak berkedip."""
    berhenti = threading.Event()

    def jaga():
        while not berhenti.wait(0.3):
            with ROM_KUNCI:
                if ROM_FRAME_TERAKHIR[0] is not None and rom_ukuran() != ROM_UKURAN_TERAKHIR[0]:
                    rom_gambar(ROM_FRAME_TERAKHIR[0])

    penjaga = threading.Thread(target=jaga, daemon=True)
    penjaga.start()
    try:
        yield
    finally:
        berhenti.set()
        penjaga.join(1)


def rom_ganti_nomor(teks):
    """Nomor pilihan di pesan diganti nama pilihannya, karena FLASH FASTBOOT ROM tidak memakai nomor.
    Teks lain tidak diubah."""
    teks = re.sub(r"\b(pilih|Pilih) 1 untuk CEK FASTBOOT lagi", r"\1 CEK FASTBOOT lagi", teks)
    teks = re.sub(r"\b(pilih|Pilih) 1 \(CEK FASTBOOT\)", r"\1 CEK FASTBOOT", teks)
    teks = re.sub(r"\b(choose|Choose) 1 \(CHECK FASTBOOT\)", r"\1 CHECK FASTBOOT", teks)
    teks = re.sub(r"\b(pilih|Pilih) 1\b(?! \()", r"\1 CEK FASTBOOT", teks)
    teks = re.sub(r"\b(choose|Choose) 1\b(?! \()", r"\1 CHECK FASTBOOT", teks)
    return teks


def rom_garis(kiri="├", kanan="┤"):
    return warna(kiri + "─" * ROM_DALAM + kanan, ORANYE)


def rom_bingkai_atas():
    return rom_garis("╭", "╮")


def rom_bingkai_bawah():
    return rom_garis("╰", "╯")


def _rom_warna(teks, gaya):
    return teks if gaya is None else warna(teks, gaya)


def rom_baris(kiri, kanan=None, gaya_kiri=TEBAL, gaya_kanan=TEBAL):
    """Satu baris di dalam bingkai: teks di kiri, dan nilai yang rata kanan kalau ada.
    Lebar dihitung dari teks biasa, jadi warna tidak mengubah tata letak."""
    if kanan is None:
        isi = _rom_warna(kiri, gaya_kiri) + " " * (ROM_TEKS - len(kiri))
    else:
        sisa = ROM_TEKS - len(kiri) - len(kanan)
        isi = _rom_warna(kiri, gaya_kiri) + " " * max(sisa, 1) + _rom_warna(kanan, gaya_kanan)
    return warna("│", ORANYE) + " " + isi + " " + warna("│", ORANYE)


def rom_teks(teks, gaya=ABU_TEKS):
    """Teks panjang dibungkus di dalam bingkai. gaya None berarti tanpa warna."""
    return [rom_baris(b, gaya_kiri=gaya) for b in (textwrap.wrap(teks, ROM_TEKS) or [""])]


def rom_info(label, nilai, gaya_nilai=TEBAL):
    """Satu baris info: label abu-abu di kiri, nilai rata kanan. Nilai yang tidak muat dipotong dari kanan."""
    label = tr(label)
    batas = max(ROM_TEKS - len(label) - 1, 0)
    return rom_baris(label, str(nilai)[:batas], gaya_kiri=ABU_TEKS, gaya_kanan=gaya_nilai)


def rom_header(judul):
    kiri = "FLASHMATE"
    isi = _rom_warna(kiri, ORANYE) + " " * (ROM_TEKS - len(kiri) - len(judul)) + _rom_warna(judul, TEBAL)
    return warna("│", ORANYE) + " " + isi + " " + warna("│", ORANYE)


def rom_tengah(teks, gaya):
    kiri = (ROM_DALAM - len(teks)) // 2
    kanan = ROM_DALAM - len(teks) - kiri
    return warna("│", ORANYE) + " " * kiri + _rom_warna(teks, gaya) + " " * kanan + warna("│", ORANYE)


def rom_pilihan(teks, terpilih):
    """Satu pilihan di tengah bingkai. Yang dipilih diapit ▶ dan ◀ dengan teks oranye."""
    if terpilih:
        return rom_tengah("▶ " + teks[: ROM_DALAM - 6] + " ◀", ORANYE)
    return rom_tengah(teks[: ROM_DALAM - 2], TEBAL)


def rom_bar(persen):
    terisi = round(ROM_TEKS * persen / 100)
    isi = _rom_warna("█" * terisi, ORANYE) + _rom_warna(" " * (ROM_TEKS - terisi), BAR_KOSONG)
    return warna("│", ORANYE) + " " + isi + " " + warna("│", ORANYE)


def rom_pilihan_menu(state):
    """Pilihan menu FLASH FASTBOOT ROM menurut tahapnya: CEK FASTBOOT, lalu PILIH FOLDER ROM, lalu JALANKAN."""
    if not state.target:
        utama = ("cek", tr("CEK FASTBOOT"))
    elif bisa_jalankan(state):
        utama = ("jalankan", tr("JALANKAN"))
    else:
        utama = ("pilih", tr("PILIH FOLDER ROM"))
    return [utama, ("kembali", tr("Kembali"))]


def tampilkan_tunggu_usb_rom(state):
    """Layar saat cek hp menunggu izin USB dari popup. Tanpa info dan tanpa pilihan."""
    b = [rom_bingkai_atas(), rom_header(state.judul), rom_garis()]
    b += rom_teks(tr("Menunggu izin USB..."), TEBAL)
    b += rom_teks(tr("Tekan Oke atau Izinkan pada popup."), ABU_TEKS)
    b += rom_teks(tr("Batas waktu {d} detik.", d=CEK_USB_TIMEOUT), ABU_TEKS)
    b.append(rom_bingkai_bawah())
    return b


def tampilkan_pilih_folder_rom(state, kandidat, sel, pesan):
    """Daftar folder ROM: penyimpanan, jumlah folder, daftar folder, lalu Kembali. pesan tampil di bagian bawah."""
    b = [rom_bingkai_atas(), rom_header(state.judul), rom_garis()]
    b.append(rom_info("Dicari di", tr("penyimpanan HP")))
    b.append(rom_info("Folder ROM", tr("{n} ditemukan", n=len(kandidat))))
    b.append(rom_garis())
    teks_pilihan = [os.path.basename(j.rstrip("/")) for j in kandidat] + [tr("Kembali")]
    for i, teks in enumerate(teks_pilihan):
        if i:
            b.append(rom_garis())
        b.append(rom_pilihan(teks, i == sel))
    if pesan:
        b.append(rom_garis())
        b += rom_teks(pesan, TEBAL)
    b.append(rom_bingkai_bawah())
    return b


def tampilkan_konfirmasi_rom(state, sel):
    """Layar konfirmasi sebelum flash: peringatan, Lanjutkan flash?, lalu Tidak dan Ya."""
    b = [rom_bingkai_atas(), rom_header(state.judul), rom_garis()]
    b += rom_teks(tr(ROM_PERINGATAN), None)
    b.append(rom_garis())
    b.append(rom_baris(tr("Lanjutkan flash?"), gaya_kiri=TEBAL))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Tidak"), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Ya"), sel == 1))
    b.append(rom_bingkai_bawah())
    return b


def tampilkan_periksa_rom(judul, folder, script, status, sedang, sudah, total, persen):
    """Layar progres pemeriksaan folder ROM."""
    b = [rom_bingkai_atas(), rom_header(judul), rom_garis()]
    b.append(rom_info("Folder", folder))
    b.append(rom_info("Script", script))
    b.append(rom_info("Status", status))
    b.append(rom_garis())
    b.append(rom_baris(tr("Memeriksa file"), gaya_kiri=TEBAL))
    b.append(rom_info("Keseluruhan", "%d%%" % persen))
    b.append(rom_bar(persen))
    if sedang:
        b.append(rom_info("Sedang", sedang))
    if total:
        b.append(rom_info("Sudah", tr("{ke} dari {total} file", ke=sudah, total=total)))
    b += rom_teks(tr("Harap tunggu sampai selesai. Jangan tutup Termux."), ABU_TEKS)
    b.append(rom_bingkai_bawah())
    return b


def rom_proses(baris_log, kode_akhir, progres=None):
    """Persen, bagian yang sedang dikerjakan, dan jumlah langkah. Semua diambil dari log asli script."""
    langkah, bagian = _posisi_dari_log(baris_log)
    persen, sedang, sudah = 0, "", ""
    if langkah is None:
        sedang = tr("menyiapkan")
    else:
        n, m, teks = langkah
        persen = min(100, n * 100 // m) if m else 0
        sedang = teks.split(" dari ")[0]
        if bagian:
            sedang += " · " + tr("bagian {a}/{b}", a=bagian[0], b=bagian[1])
        sudah = tr("{n} dari {m} langkah", n=n, m=m)
    if progres and progres[1] > 0:
        # Persen dari ukuran byte yang sudah terkirim, supaya bar ikut bergerak selama gambar besar
        persen = min(100, progres[0] * 100 // progres[1])
    if kode_akhir == 0:
        persen = 100
    return persen, sedang, sudah


def tampilkan_flash_rom(state, pra, detik, baris_log, kode, alasan, progres=None):
    """Layar flash FLASH FASTBOOT ROM: info perangkat, blok CRC kalau ada, status, lalu progres.
    Kalau gagal, alasan dan petunjuk tampil di bagian bawah bingkai."""
    b = [rom_bingkai_atas(), rom_header(state.judul), rom_garis()]
    if state.target:
        for label, nilai in _info_target(state):
            b.append(rom_info(ROM_LABEL_FLASH.get(label, label), nilai))
    b.append(rom_garis())
    if pra:
        for gaya, p in pra:
            if gaya == "K" and "\t" in p:
                kiri, nilai = p.split("\t", 1)
                b.append(rom_info(kiri, nilai))
            else:
                b += rom_teks(p, ORANYE if gaya == ORANYE else TEBAL)
        b.append(rom_garis())
    if kode is None:
        nilai, gaya = tr("flash berjalan"), TEBAL
    elif kode == 0:
        nilai, gaya = tr("selesai"), TEBAL
    else:
        nilai, gaya = " %s · %s %d " % (tr("GAGAL"), tr("kode"), kode), "1;30;48;5;208"
    b.append(rom_info(tr("Status"), nilai, gaya_nilai=gaya))
    b.append(rom_info("Waktu", _format_waktu(detik)))
    b.append(rom_info("baris", str(len(baris_log))))
    b.append(rom_garis())
    persen, sedang, sudah = rom_proses(baris_log, kode, progres)
    b.append(rom_baris("Flash ROM", gaya_kiri=TEBAL))
    b.append(rom_info("Keseluruhan", "%d%%" % persen))
    b.append(rom_bar(persen))
    if sedang:
        b.append(rom_info("Sedang", sedang))
    if sudah:
        b.append(rom_info("Sudah", sudah))
    if kode is None:
        b += rom_teks(tr("Harap tunggu sampai selesai. Jangan tutup Termux."), ABU_TEKS)
    if alasan:
        b.append(rom_garis())
        b += rom_teks(alasan, ORANYE)
        b += rom_teks(tr("Hp belum selesai di-flash."), ABU_TEKS)
        b += rom_teks(tr("Untuk flash dari awal, buka menu ini lagi: pilih CEK FASTBOOT, lalu PILIH FOLDER ROM, lalu JALANKAN."), ABU_TEKS)
    b.append(rom_bingkai_bawah())
    return b


def rom_bungkus_jalur(jalur):
    """Baris 'Log disimpan ke: ...' di luar bingkai, rata kiri, lebarnya ROM_LEBAR. Jalur dipotong di '/'
    supaya tidak memotong nama file, dan rumah diganti '~'."""
    if jalur.startswith(HOME + os.sep):
        jalur = "~" + jalur[len(HOME):]
    potongan = re.findall(r"~/\.config/|[^/]*/|[^/]+$", jalur)
    baris, aktif = [], tr("Log disimpan ke:") + " "
    for p in potongan:
        if len(aktif) + len(p) > ROM_LEBAR and aktif.strip():
            baris.append(aktif)
            aktif = ""
        aktif += p
    if aktif:
        baris.append(aktif)
    return baris


def rom_cetak_log(jalur):
    for b in rom_bungkus_jalur(jalur):
        print(warna(b, ABU_TEKS))


def rom_jeda_menu_utama():
    """Setelah flash: Enter kembali ke menu utama. Teks di luar bingkai, rata kiri."""
    for b in textwrap.wrap(tr("Tekan Enter untuk kembali ke menu utama..."), ROM_LEBAR) or [""]:
        print(warna(b, ABU_TEKS))
    ask("")


def cek_fastboot_rom(state):
    """Cek hp untuk FLASH FASTBOOT ROM. Hasilnya sama dengan cek_fastboot, tetapi layar dan pesannya
    memakai bingkai 40 kolom dan tanpa nomor."""
    hapus_target()
    state.pesan_cek = ""
    state.hint_cek = ""
    rom_gambar(tampilkan_tunggu_usb_rom(state))
    _, teks = run_worker(["rom-info"], batas=CEK_USB_TIMEOUT)
    state.target = baca_target()
    if state.target is None:
        baris = [rom_ganti_nomor(b.strip()) for b in teks.splitlines() if b.strip()]
        if not baris:
            baris = rom_ganti_nomor(pesan_izin_usb()).splitlines()
        state.pesan_cek = baris[0]
        state.hint_cek = " ".join(baris[1:])


def konfirmasi_rom(state):
    """Layar Lanjutkan flash?. Tidak dipilih di awal. True hanya kalau Ya dipilih dengan Enter."""
    sel = 0
    while True:
        rom_gambar(tampilkan_konfirmasi_rom(state, sel))
        tombol = baca_tombol()
        if tombol in ("UP", "DOWN"):
            sel = 1 - sel
        elif tombol == "ENTER":
            return sel == 1


# ---------- FLASH ROM PORT ----------
# Mengikuti FLASH FASTBOOT ROM (cek hp dan pilih folder), tanpa pemeriksaan ROM (CRC, antirollback, batas kiriman).
# Layar flash mengikuti mockup yang disetujui. Langkah dibaca dari flash_all.sh yang dipilih, tidak ditulis di kode.
def tampilkan_info_port(state):
    """Blok info: label di kiri, nilai rata kanan. Nama folder dipotong dari kiri jika terlalu panjang."""
    t = state.target
    tampilkan_info("Perangkat", t.get("nama") or tr("tidak terbaca"))
    tampilkan_info("Codename", t["product"])
    tampilkan_info("Serial", t["serial"] or "-")
    tampilkan_info("Slot aktif", img_teks_slot(t))
    if state.folder:
        tampilkan_info("Folder", os.path.basename(state.folder.rstrip("/")) or state.folder)


def tampilkan_menu_rom_port(state):
    bersihkan_layar()
    tampilkan_header_rom(state.judul)
    if state.target:
        tampilkan_info_port(state)
        garis_abu()
    elif state.pesan_cek:
        for baris in textwrap.wrap(state.pesan_cek, lebar_teks()) or [""]:
            print(INDENT + warna(baris, TEBAL))
        if state.hint_cek:
            hint = state.hint_cek
        elif state.pesan_cek == tr(PESAN_BANYAK_USB):
            hint = tr("Sisakan hp saja, lalu pilih 1 (CEK FASTBOOT).")
        else:
            hint = tr("Sambungkan hp, lalu pilih 1 (CEK FASTBOOT).")
        for baris in textwrap.wrap(hint, lebar_teks()):
            print(INDENT + warna(baris, ABU_TEKS))
        garis_abu()
    # Satu pilihan 1 yang berubah sesuai tahap: CEK FASTBOOT, lalu PILIH FOLDER ROM, lalu JALANKAN.
    if not state.target:
        tampilkan_item("1", tr("CEK FASTBOOT"))
    elif not state.folder:
        tampilkan_item("1", tr("PILIH FOLDER ROM"))
    else:
        tampilkan_item("1", tr("JALANKAN"))
    tampilkan_item("0", tr("Kembali"))
    garis_oranye()


def pilih_folder_rom_port(state):
    """Daftar folder ROM di penyimpanan HP. Folder yang dipilih langsung dipakai, tanpa pemeriksaan isi paket."""
    kandidat = cari_folder_rom()
    bersihkan_layar()
    tampilkan_header_rom(state.judul)
    if kandidat is None:
        cetak_bungkus(tr("Akses penyimpanan HP belum ada. Jalankan ulang perintah awal, lalu izinkan akses penyimpanan."))
        jeda_rom()
        return
    # Tampilan sama dengan FLASH FASTBOOT ROM: info jumlah folder, garis abu-abu di antara folder.
    tampilkan_info("Dicari di", tr("penyimpanan HP"))
    tampilkan_info("Folder ROM", tr("{n} ditemukan", n=len(kandidat)))
    garis_abu()
    for i, jalur in enumerate(kandidat, 1):
        tampilkan_item(str(i), os.path.basename(jalur)[: lebar_teks() - 3])
        garis_abu()
    tampilkan_item("0", tr("Kembali"))
    garis_oranye()
    if not kandidat:
        cetak_bungkus(tr("Tidak ada folder ROM di penyimpanan HP. Folder ROM harus berisi folder images dan flash_all.sh. "
                         "Ekstrak paket ROM dulu, lalu pilih 1 lagi."))
        jeda_rom()
        return
    pilih = ask_dengan_garis(INDENT + tr("Pilih: "))
    if pilih in ("", "0"):
        return
    if not pilih.isdigit() or not 1 <= int(pilih) <= len(kandidat):
        garis_abu()
        cetak_bungkus(tr("Pilihan tidak ada."))
        jeda_rom()
        return
    state.folder = kandidat[int(pilih) - 1]
    state.script = os.path.join(state.folder, SCRIPT_ROM)


def jalankan_rom_port(state):
    """JALANKAN FLASH ROM PORT: langsung flash, tanpa pemeriksaan ROM dan tanpa y/n.
    Syarat: hp sudah dicek, folder dipilih, dan rencana tidak error. True jika flash benar-benar dijalankan."""
    if not state.target:
        cetak_bungkus(tr("HP belum dicek. Sambungkan HP dalam mode fastboot, lalu pilih 1 (CEK FASTBOOT)."))
        return False
    if state.plan_blocked:
        cetak_bungkus(tr("JALANKAN dimatikan sampai folder ROM dipilih lagi (menu 1)."))
        return False
    if not state.folder:
        cetak_bungkus(tr("Pilih folder ROM dulu (menu 1)."))
        return False
    if ada_banyak_usb():
        cetak_bungkus(tr(PESAN_BANYAK_USB))
        return False
    hapus_rencana_gagal()
    sudah_jalan = jalankan_flash(state, mode="rom-port")
    if os.path.exists(RENCANA_GAGAL_FILE):
        state.plan_blocked = True
    return bool(sudah_jalan)


def menu_flash_rom_port():
    state = RomState()
    state.judul = "FLASH ROM PORT"
    state.port = True
    while True:
        tampilkan_menu_rom_port(state)
        pilih = ask_dengan_garis(INDENT + tr("Pilih: "))
        if pilih == "0":
            return
        if pilih == "1" and not state.target:
            cek_fastboot(state)
        elif pilih == "1" and not state.folder:
            pilih_folder_rom_port(state)
        elif pilih == "1":
            garis_abu()
            if jalankan_rom_port(state):
                # Flash sudah dijalankan: setelah Enter kembali ke menu utama.
                jeda_rom(ke_menu_utama=True)
                return
            jeda_rom()
        else:
            garis_abu()
            cetak_bungkus(tr("Pilihan tidak ada."))
            jeda_rom()


# ---------- ADB SIDELOAD ----------
# Layar mengikuti mockup yang disetujui dan petunjuk di Flashmate Android (AdbSideloadActivity).
# Baris dari worker dibaca lewat FIFO sementara. Log hanya ada di layar dan di memori, tidak disimpan ke berkas.
ADB_PESAN_IZIN = "izin USB belum diberikan. Pilih CEK ADB SIDELOAD, lalu tekan Oke pada popup."
ADB_PESAN_TIDAK_TERBACA = "Hp belum terbaca lewat USB. Pastikan hp sudah di recovery dan kabel terpasang, lalu pilih CEK ADB SIDELOAD lagi."
ADB_PESAN_BANYAK_USB = "Ada lebih dari satu perangkat USB terhubung. Sisakan hp saja, lalu pilih CEK ADB SIDELOAD lagi."
ADB_PESAN_TIDAK_SELESAI = "proses berhenti sebelum selesai. Pilih JALANKAN untuk coba lagi."
ADB_BULAN_ID = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
ADB_BULAN_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


class AdbState:
    """Keadaan layar ADB SIDELOAD selama layar dibuka. Log hanya ada di memori."""

    def __init__(self):
        self.codename = ""
        self.nama = ""          # nama produk dari USB
        self.serial = ""        # serial dari USB
        self.dicek = False      # sudah ada hasil dari worker (C atau I)
        self.zip_path = None
        self.zip_name = ""
        self.zip_size = 0
        self.sent = False
        # Setiap baris: (jenis, teks). Jenis: "L" biasa, "S" status (diganti di tempat), "J" judul, "G" gagal.
        self.log = []
        self.status_aktif = False
        # Saat zip mulai dikirim (baris S pertama dari worker). None kalau tidak sedang mengirim.
        self.mulai_kirim = None
        # Nomor baris (mulai dari 0) untuk Status dan Waktu di layar. None kalau belum ditampilkan.
        self.baris_status = None
        # CEK ADB SIDELOAD sudah berhasil. Menentukan apakah menu PILIH FILE ZIP sudah tampil.
        self.siap = False
        # Sejak JALANKAN sampai proses kirim selesai. Status menampilkan "pengiriman" selama itu.
        self.kirim_aktif = False
        # Kirim terakhir gagal. Status menampilkan "Gagal" sampai zip lain dipilih atau JALANKAN lagi.
        self.gagal = False


def format_durasi(detik):
    """Lama waktu: MM:SS, atau H:MM:SS kalau sudah lewat satu jam."""
    detik = int(detik)
    jam, sisa = divmod(detik, 3600)
    menit, dtk = divmod(sisa, 60)
    if jam:
        return f"{jam}:{menit:02d}:{dtk:02d}"
    return f"{menit:02d}:{dtk:02d}"


def adb_baris_rata_kanan(kiri, kanan):
    """Teks kiri dibungkus, lalu teks kanan rata kanan di baris terakhir. Kalau tidak muat, kanan di baris sendiri."""
    lebar = lebar_teks()
    baris = textwrap.wrap(kiri, lebar, break_on_hyphens=False) or [""]
    if len(baris[-1]) + 1 + len(kanan) <= lebar:
        baris[-1] = baris[-1] + " " * (lebar - len(baris[-1]) - len(kanan)) + kanan
    else:
        baris.append(" " * (lebar - len(kanan)) + kanan)
    return baris


def tinggi_layar():
    return shutil.get_terminal_size((LEBAR, 40)).lines


def garis_abu_str():
    return INDENT + warna("─" * lebar_teks(), ABU)


def garis_oranye_str():
    return INDENT + warna("━" * lebar_teks(), ORANYE)


def item_str(nomor, teks):
    return INDENT + warna(nomor, ORANYE) + "  " + warna(teks, TEBAL)


def adalah_mindthegapps(nama):
    return "mindthegapps" in nama.lower()


def label_perangkat(st):
    return st.codename or tr("perangkat")


def adalah_zip(jalur):
    """Zip selalu diawali huruf PK."""
    try:
        with open(jalur, "rb") as f:
            return f.read(2) == b"PK"
    except OSError:
        return False


def ukuran_ringkas(byte):
    """Ukuran untuk daftar zip: GB satu desimal, MB, atau KB. Koma sebagai pemisah desimal jika bahasa Indonesia."""
    if byte >= 1024 ** 3:
        teks = f"{byte / 1024 ** 3:.1f} GB"
    elif byte >= 1024 ** 2:
        mb = byte / 1024 ** 2
        teks = f"{mb:.0f} MB" if mb >= 10 else f"{mb:.1f} MB"
    else:
        teks = f"{max(byte // 1024, 1)} KB"
    return teks.replace(".", ",") if i18n.bahasa() == "id" else teks


def tanggal_ringkas(mtime):
    t = time.localtime(mtime)
    bulan = ADB_BULAN_ID if i18n.bahasa() == "id" else ADB_BULAN_EN
    return f"{t.tm_mday} {bulan[t.tm_mon - 1]} {t.tm_year}"


def cari_zip():
    """Semua file .zip di penyimpanan HP, dicari seperti folder ROM: folder Android dilewati, symlink tidak diikuti.
    Mengembalikan daftar (mtime, ukuran, jalur), terbaru di atas. None jika penyimpanan belum bisa dibaca."""
    if not os.path.isdir(STORAGE_HP):
        return None
    akar = os.path.realpath(STORAGE_HP)
    hasil = []
    for dirpath, dirnames, filenames in os.walk(akar):
        dirnames[:] = [d for d in dirnames if d != "Android"]
        for nama in filenames:
            if not nama.lower().endswith(".zip"):
                continue
            jalur = os.path.join(dirpath, nama)
            if os.path.islink(jalur) or not os.path.isfile(jalur):
                continue
            try:
                info = os.stat(jalur)
            except OSError:
                continue
            hasil.append((info.st_mtime, info.st_size, jalur))
    hasil.sort(key=lambda x: x[0], reverse=True)
    return hasil


def adb_tambah_log(st, teks, jenis="L"):
    # Baris status yang sudah diikuti baris baru tidak diganti lagi, jadi jadi baris biasa (seperti log() di Android).
    adb_bersih_status(st)
    st.log.append((jenis, teks))


def adb_tambah_waktu(st, label, nilai):
    """Baris waktu (misalnya 'Selesai dalam  03:12') sebagai baris biasa di log."""
    adb_bersih_status(st)
    st.log.append(("W", (label, nilai)))


def adb_status_log(st, teks):
    """Baris status diganti di tempat selama ia baris terakhir, seperti logStatus di Flashmate Android."""
    if st.status_aktif and st.log and st.log[-1][0] == "S":
        st.log[-1] = ("S", teks)
    else:
        st.log.append(("S", teks))
    st.status_aktif = True


def adb_bersih_status(st):
    """Baris status berhenti diganti. Baris yang terakhir tampil tetap ada di log, seperti clearStatus."""
    if st.log and st.log[-1][0] == "S":
        st.log[-1] = ("L", st.log[-1][1])
    st.status_aktif = False


def adb_baris_log(st):
    """Semua baris log, dibungkus lebar layar. Status abu-abu, judul dan GAGAL oranye, lainnya biasa.
    Baris P (nama file saat kirim) tidak dibungkus: yang tidak muat di kanan dibuang."""
    keluar = []
    for jenis, teks in st.log:
        if jenis == "W":
            # Baris waktu: teks di kiri, angka rata kanan. teks berisi (label, nilai).
            label, nilai = teks
            for b in adb_baris_rata_kanan(label, nilai):
                keluar.append(INDENT + b)
            continue
        if jenis == "P":
            keluar.append(INDENT + teks[:lebar_teks()])
            continue
        for b in textwrap.wrap(teks, lebar_teks(), break_on_hyphens=False) or [""]:
            if jenis in ("S", "N"):
                keluar.append(INDENT + warna(b, ABU_TEKS))
            elif jenis in ("J", "G"):
                keluar.append(INDENT + warna(b, ORANYE))
            else:
                keluar.append(INDENT + b)
    return keluar


def adb_baris_tampil(st, baris_awal):
    """Baris kotak log yang muat di layar, mulai dari baris_awal. Tingginya mengikuti isi.
    Kalau tidak muat, baris yang paling lama disembunyikan."""
    baris = adb_baris_log(st)
    if not baris:
        return []
    # Garis pemisah di atas kotak selalu tampil. Yang dipotong hanya isi log yang paling lama.
    ruang = max(tinggi_layar() - baris_awal + 1, 1)
    isi = baris[-(ruang - 1):] if ruang > 1 else []
    return [garis_oranye_str()] + isi


def adb_sisa_hapus(teks):
    """Sisa teks lama di kanan sebuah baris. Dihapus dengan perintah ESC [K, kecuali baris sudah penuh (tidak ada sisa)."""
    tampak = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", teks)
    return "" if len(tampak) >= lebar_menu() else "\x1b[K"


def adb_tulis_log(st, baris_awal):
    """Kotak log ditulis ulang di tempat yang sama. Setiap baris langsung ditimpa (tidak dihapus dulu),
    dan semuanya dikirim sekaligus, jadi layar tidak sempat tampak kosong."""
    baris = adb_baris_tampil(st, baris_awal)
    if not sys.stdout.isatty():
        if baris:
            print("\n".join(baris))
        return
    tinggi = tinggi_layar()
    keluar = ""
    for i, teks in enumerate(baris):
        nomor = baris_awal + i
        if nomor > tinggi:
            break
        keluar += f"\x1b[{nomor};1H" + teks + adb_sisa_hapus(teks)
    sisa = baris_awal + len(baris)
    if sisa <= tinggi:
        # Baris lama di bawah kotak (kalau kotak jadi lebih pendek) dihapus setelah kotak baru ditulis.
        keluar += f"\x1b[{sisa};1H\x1b[J"
    sys.stdout.write(keluar)
    sys.stdout.flush()


def adb_teks_waktu(st):
    """Angka waktu kirim yang berjalan. '-' kalau zip belum dikirim."""
    if st.mulai_kirim is None:
        return "-"
    return format_durasi(time.monotonic() - st.mulai_kirim)


def adb_teks_langkah(nomor, teks):
    """Satu langkah dengan penanda (misalnya →). Baris lanjutan menjorok sejajar dengan teks, tidak kembali ke kolom 0."""
    awal = f"{nomor}  "
    baris = textwrap.wrap(teks, lebar_teks() - len(awal), break_on_hyphens=False) or [""]
    keluar = [INDENT + warna(nomor, ORANYE) + "  " + baris[0]]
    for b in baris[1:]:
        keluar.append(INDENT + " " * len(awal) + b)
    return keluar


def adb_langkah_pasang(st):
    """Langkah sebelum kirim. Zip MindTheGApps punya langkah sendiri (lihat guideLines di Flashmate Android)."""
    label = label_perangkat(st)
    cek = tr("CEK ADB SIDELOAD")
    pilih = tr("PILIH FILE ZIP")
    jalankan = tr("JALANKAN")
    if adalah_mindthegapps(st.zip_name):
        return [
            tr('Ketuk notifikasi "Mengisi daya perangkat ini", lalu pilih: "pengisian daya terbalik"'),
            tr("Di {label} (recovery), pilih Apply update → Apply from ADB", label=label),
            tr("Di sini, tekan {cek} (setujui popup izin USB jika muncul), lalu {jalankan}",
               cek=cek, jalankan=jalankan),
            tr('Saat di {label} muncul "Install anyway?", pilih Yes', label=label),
        ]
    return [
        tr("Di recovery pilih: Factory reset, lalu konfirmasi (hanya untuk pemasangan rom pertama)"),
        tr('Selanjutnya pasang kabel, ketuk notifikasi "Mengisi daya perangkat ini", lalu pilih: "pengisian daya terbalik".'),
        tr("Lalu pilih: Apply update → Apply from ADB"),
        tr("Kembali ke sini, tekan {cek} (setujui popup izin USB jika muncul), lalu {pilih}, lalu {jalankan}, lihat log di bawah.",
           cek=cek, pilih=pilih, jalankan=jalankan),
    ]


def adb_baris_selesai(st):
    """Baris langkah di kartu Zip Terkirim, sesuai jenis zip (lihat doneRowsFor di Flashmate Android).
    Tiap baris: (label, isi, sorot)."""
    if adalah_mindthegapps(st.zip_name):
        return [("", "Reboot system now", False)]
    if "gapps" in st.zip_name.lower():
        return [(tr("Jika ditanya install paket tambahan :"), tr("pilih No"), False),
                (tr("Lalu :"), "reboot system now", False)]
    return [
        (tr("Tanpa MindTheGApps :"), "reboot system now", False),
        (tr("Pasang MindTheGApps :"), "Advanced → Reboot to recovery", False),
        (tr("Di sini :"), tr("PILIH ZIP BERIKUTNYA"), True),
    ]


def adb_info_nilai(st, nilai):
    """Nilai info perangkat: belum dicek sebelum CEK, tidak terbaca kalau kosong setelah CEK."""
    if not st.dicek:
        return tr("belum dicek")
    return nilai or tr("tidak terbaca")


def adb_detail_zip(jalur, ukuran, mtime):
    """Baris abu-abu di bawah nama zip: folder induk · ukuran · tanggal (sama seperti FLASH FILE IMG)."""
    return img_detail_file(os.path.basename(os.path.dirname(jalur)), ukuran, mtime)


def tampilkan_pilih_zip_adb(kandidat, sel, pesan):
    """Layar PILIH FILE ZIP ADB SIDELOAD (mockup yang disetujui): info sumber dan jumlah zip, daftar zip, dan Kembali."""
    b = [rom_bingkai_atas(), rom_header("ADB SIDELOAD"), rom_garis()]
    b.append(rom_info("Dicari di", tr("penyimpanan HP")))
    b.append(rom_info("File zip", tr("{n} ditemukan", n=len(kandidat))))
    b.append(rom_garis())
    b += rom_teks(tr("Pilih file zip"), TEBAL)
    b.append(rom_garis())
    for i, (mtime, ukuran, jalur) in enumerate(kandidat):
        b.append(rom_pilihan(os.path.basename(jalur), sel == i))
        b.append(rom_tengah(adb_detail_zip(jalur, ukuran, mtime), PUTIH))
        b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == len(kandidat)))
    if pesan:
        b.append(rom_garis())
        b += rom_teks(pesan, TEBAL)
    b.append(rom_bingkai_bawah())
    return b


def pilih_zip_adb():
    """Layar PILIH FILE ZIP. Daftar zip di penyimpanan HP, terbaru di atas. ENTER memilih zip dan mengembalikan
    jalurnya. Kembali mengembalikan None."""
    kandidat = cari_zip()
    daftar = kandidat or []
    pesan = ""
    if kandidat is None:
        pesan = tr("Akses penyimpanan HP belum ada. Jalankan ulang perintah awal, lalu izinkan akses penyimpanan.")
    elif not kandidat:
        pesan = tr("Tidak ada file zip di penyimpanan HP. Simpan zip dulu, lalu pilih lagi.")
    sel = 0
    sembunyikan_kursor()
    while True:
        rom_gambar(tampilkan_pilih_zip_adb(daftar, sel, pesan))
        with rom_penjaga_ukuran():
            tombol = baca_tombol()
        jumlah = len(daftar) + 1
        if tombol == "UP":
            sel = (sel - 1) % jumlah
        elif tombol == "DOWN":
            sel = (sel + 1) % jumlah
        elif tombol == "ENTER":
            if sel == len(daftar):
                return None
            return daftar[sel][2]


def jalankan_worker_adb(args, tangani, tick=None):
    """Menjalankan worker ADB lewat termux-usb. Baris dari worker dibaca lewat FIFO sementara, lalu diteruskan
    ke tangani(kode, isi). Kalau tick diberikan, tick() dipanggil kira-kira tiap detik (untuk angka waktu).
    Mengembalikan 'ok' atau 'gagal'. Tidak ada berkas log."""
    return jalankan_worker_fifo(
        args, tangani, tick, "adb",
        (ADB_PESAN_TIDAK_TERBACA, ADB_PESAN_BANYAK_USB, ADB_PESAN_IZIN, ADB_PESAN_TIDAK_SELESAI))


def jalankan_worker_fifo(args, tangani, tick, tag, pesan):
    """Isi jalankan_worker_adb untuk semua worker yang memakai FIFO. pesan berisi empat teks (kunci tr):
    tidak terbaca, banyak USB, izin USB, dan proses berhenti. tag dipakai di catatan usb.log."""
    tidak_terbaca, banyak, izin, tidak_selesai = pesan
    try:
        daftar = list_usb_devices()
    except FbError as e:
        tangani("G", str(e))
        return "gagal"
    if not daftar:
        tangani("G", tr(tidak_terbaca))
        return "gagal"
    if len(daftar) > 1:
        tangani("G", tr(banyak))
        return "gagal"
    os.makedirs(RUN_FOLDER, exist_ok=True)
    jalur = os.path.join(RUN_FOLDER, f"{tag}-{os.getpid()}.fifo")
    _hapus_berkas(jalur)
    os.mkfifo(jalur, 0o600)
    perintah = " ".join(
        ["python3 -u", shlex.quote(SELF), "--worker"]
        + [shlex.quote(a) for a in kode_argumen([args[0], jalur] + list(args[1:]))]
    )
    hasil = "gagal"
    dimulai = False
    ada_e = False
    ada_g = False
    proc = None
    # Pembaca dibuka dulu (tanpa blokir), supaya penulis di worker bisa langsung menulis.
    fd = os.open(jalur, os.O_RDONLY | os.O_NONBLOCK)
    try:
        fbusb.catat(tag, f"termux-usb mulai, {daftar[0]}")
        proc = subprocess.Popen(["termux-usb", "-r", "-E", "-e", perintah, daftar[0]],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        mulai = time.monotonic()
        tick_berikut = mulai + 1
        sisa = b""
        while True:
            if tick is not None and time.monotonic() >= tick_berikut:
                tick()
                tick_berikut = time.monotonic() + 1
            # Status proses dicek sebelum membaca. Kalau sudah selesai, sisa data pasti sudah ada di pipa.
            selesai_proses = proc.poll() is not None
            try:
                potongan = os.read(fd, 4096)
            except BlockingIOError:
                potongan = None
            if potongan:
                sisa += potongan
                while b"\n" in sisa:
                    baris, sisa = sisa.split(b"\n", 1)
                    kode, _, isi = baris.decode("utf-8", "replace").partition(" ")
                    if kode == "M":
                        dimulai = True
                    elif kode == "E":
                        ada_e = True
                        hasil = "ok" if isi.strip() == "ok" else "gagal"
                    else:
                        if kode == "G":
                            ada_g = True
                        tangani(kode, isi)
                continue
            if selesai_proses:
                break
            if not dimulai and time.monotonic() - mulai > CEK_USB_TIMEOUT:
                proc.terminate()
                break
            time.sleep(0.05)
        proc.wait()
        if not dimulai:
            # termux-usb menolak sebelum worker jalan, misalnya popup izin dibatalkan atau tidak dijawab.
            tangani("G", tr(izin))
            ada_g = True
            hasil = "gagal"
        elif not ada_e:
            if not ada_g:
                tangani("G", tr(tidak_selesai))
            hasil = "gagal"
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
        os.close(fd)
        _hapus_berkas(jalur)
    return hasil


def _jalankan_adb(st, args, gambar, kirim=False):
    """Menjalankan worker. Setiap baris dari worker masuk ke log, lalu layar digambar lewat gambar().
    Kalau kirim, angka waktu dihitung mulai baris status pertama dari worker (bukan saat popup izin USB)."""
    def tangani(kode, isi):
        if kode == "C":
            st.codename = isi.strip()
            st.dicek = True
        elif kode == "I":
            try:
                d = json.loads(isi)
            except ValueError:
                d = {}
            st.nama = str(d.get("nama", "")).strip() if isinstance(d, dict) else ""
            st.serial = str(d.get("serial", "")).strip() if isinstance(d, dict) else ""
            st.dicek = True
        elif kode in ("S", "N"):
            if kirim and st.mulai_kirim is None:
                st.mulai_kirim = time.monotonic()
            if kode == "N":
                # Baris biasa yang tidak diganti (warnanya sama dengan status).
                adb_tambah_log(st, isi, "N")
            else:
                adb_status_log(st, isi)
        elif kode == "G":
            adb_bersih_status(st)
            adb_tambah_log(st, tr("GAGAL: {e}", e=isi), "G")
        gambar()

    def tick():
        # Tiap detik Waktu diperbarui. Layar digambar ulang lewat gambar(), yang hanya menulis baris yang berubah.
        if st.mulai_kirim is not None:
            gambar()

    hasil = jalankan_worker_adb(args, tangani, tick=tick if kirim else None)
    adb_bersih_status(st)
    gambar()
    return hasil


def tampilkan_awal_adb(st, sel):
    """Layar awal ADB SIDELOAD sebelum CEK berhasil (mockup yang disetujui). Langkah di dalam bingkai,
    lalu CEK ADB SIDELOAD dan Kembali. Pesan dari log tampil di bawah Kembali, di dalam bingkai."""
    b = [rom_bingkai_atas(), rom_header("ADB SIDELOAD"), rom_garis()]
    b += adb_blok_langkah_bingkai(st)
    b.append(rom_garis())
    b.append(rom_pilihan(tr("CEK ADB SIDELOAD"), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == 1))
    pesan = img_pesan_bingkai(st)
    if pesan:
        b.append(rom_garis())
        b += pesan
    b.append(rom_bingkai_bawah())
    return b


def adb_teks_langkah_bingkai(teks):
    """Satu langkah di dalam bingkai, dengan penanda → di depan. Baris lanjutan menjorok sejajar dengan teks."""
    awal = "→ "
    baris = textwrap.wrap(teks, ROM_TEKS - len(awal), break_on_hyphens=False) or [""]
    return [rom_baris(awal + baris[0])] + [rom_baris(" " * len(awal) + b) for b in baris[1:]]


def adb_blok_langkah_bingkai(st):
    """Judul 'Langkah di : <perangkat>', garis, lalu langkah pemasangan. Garis di bawahnya ditambahkan pemanggil."""
    b = rom_teks(tr("Langkah di : ") + label_perangkat(st), TEBAL)
    b.append(rom_garis())
    for teks in adb_langkah_pasang(st):
        b += adb_teks_langkah_bingkai(teks)
    return b


def layar_awal_adb(st):
    """Layar awal ADB SIDELOAD. Enter pada CEK ADB SIDELOAD menjalankan cek, lalu layar ini digambar ulang.
    Memakai pemilih dua pilihan yang sama dengan FLASH FILE IMG. Kembali mengembalikan False."""
    return _layar_dua_pilihan_img(st, tampilkan_awal_adb, lambda st, baris_log: aksi_cek_adb(st))


def tampilkan_terdeteksi_adb(st, sel):
    """Layar setelah hp terdeteksi (CEK berhasil), sebelum zip dipilih (mockup yang disetujui).
    Info perangkat, langkah pemasangan, lalu PILIH FILE ZIP dan Kembali."""
    b = adb_bingkai_info(st)
    b += adb_blok_langkah_bingkai(st)
    b.append(rom_garis())
    b.append(rom_pilihan(tr("PILIH FILE ZIP"), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == 1))
    b.append(rom_bingkai_bawah())
    return b


def pilih_zip_dari_layar(st):
    """PILIH FILE ZIP di layar terdeteksi. Daftar zip masih layar lama (belum ada mockup), zip yang dipilih disimpan."""
    zip_baru = pilih_zip_adb()
    if zip_baru:
        adb_pilih_zip(st, zip_baru)


def layar_terdeteksi_adb(st):
    """Layar setelah hp terdeteksi. PILIH FILE ZIP membuka daftar zip. Kembali mengembalikan False."""
    return _layar_dua_pilihan_img(st, tampilkan_terdeteksi_adb, lambda st, baris_log: pilih_zip_dari_layar(st))


def adb_bingkai_info(st):
    """Bagian atas layar ADB SIDELOAD setelah hp dicek: bingkai, judul, info hp, lalu garis.
    Dipakai layar zip, kirim, selesai, dan gagal."""
    b = [rom_bingkai_atas(), rom_header("ADB SIDELOAD"), rom_garis()]
    b.append(rom_info("Perangkat", adb_info_nilai(st, st.nama)))
    b.append(rom_info("Codename", adb_info_nilai(st, st.codename)))
    b.append(rom_info("Serial", adb_info_nilai(st, st.serial)))
    b.append(rom_garis())
    return b


def tampilkan_zip_adb(st, sel):
    """Layar setelah zip dipilih (mockup yang disetujui): info hp, langkah pemasangan, File dan Status,
    lalu JALANKAN dan Kembali. Waktu belum tampil di sini."""
    b = adb_bingkai_info(st)
    b += adb_blok_langkah_bingkai(st)
    b.append(rom_garis())
    b.append(rom_info("File", st.zip_name))
    b.append(rom_info("Status", tr("belum dikirim")))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("JALANKAN"), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == 1))
    b.append(rom_bingkai_bawah())
    return b


def layar_zip_adb(st):
    """Layar setelah zip dipilih. JALANKAN mulai kirim (layar kirim masih yang lama, belum ada mockup).
    Kembali mengembalikan False."""
    return _layar_dua_pilihan_img(st, tampilkan_zip_adb, lambda st, baris_log: aksi_kirim_adb(st))


def tampilkan_selesai_adb(st, sel):
    """Layar setelah kirim selesai (mockup yang disetujui): info hp, langkah setelah kirim, kartu Zip Terkirim,
    lalu PILIH ZIP BERIKUTNYA dan Kembali. Log kirim di bawah, dipotong dari atas kalau tidak muat."""
    b = adb_bingkai_info(st)
    b += rom_teks(tr("Langkah di : ") + label_perangkat(st), TEBAL)
    b.append(rom_garis())
    for label_baris, isi, sorot in adb_baris_selesai(st):
        b += rom_teks(f"{label_baris} {isi}" if label_baris else isi, ORANYE if sorot else None)
    b.append(rom_garis())
    b.append(rom_baris(tr("Zip Terkirim"), gaya_kiri=ORANYE))
    b.append(rom_info("File", st.zip_name))
    b.append(rom_info("Status", tr("Selesai")))
    b.append(rom_garis())
    if adalah_mindthegapps(st.zip_name):
        # Setelah MindTheGApps langkah terakhir sudah Reboot system now, jadi hanya Kembali.
        b.append(rom_pilihan(tr("Kembali"), sel == 0))
    else:
        b.append(rom_pilihan(tr("PILIH ZIP BERIKUTNYA"), sel == 0))
        b.append(rom_garis())
        b.append(rom_pilihan(tr("Kembali"), sel == 1))
    b.append(rom_garis())
    # Sisa tinggi layar untuk log. Satu baris disisakan untuk bingkai bawah.
    b += adb_log_bingkai(st, tinggi_layar() - len(b) - 1)
    b.append(rom_bingkai_bawah())
    return b


def _layar_satu_pilihan_img(st, bangun):
    """Layar dengan satu pilihan (Kembali). Enter keluar, panah tidak berpengaruh. Mengembalikan False."""
    sembunyikan_kursor()
    while True:
        rom_gambar(bangun(st, 0))
        with rom_penjaga_ukuran():
            tombol = baca_tombol()
        if tombol == "ENTER":
            return False


def layar_selesai_adb(st):
    """Layar setelah kirim selesai. PILIH ZIP BERIKUTNYA membuka daftar zip, dan zip yang dipilih menjadi zip baru.
    Kembali mengembalikan False (keluar dari ADB SIDELOAD)."""
    def pilih_berikutnya(st, baris_log):
        zip_baru = pilih_zip_adb()
        if zip_baru:
            # Hp sudah reboot ke recovery, jadi zip dipilih dulu lalu CEK ADB SIDELOAD lagi sebelum JALANKAN.
            st.log = []
            adb_pilih_zip(st, zip_baru)
            st.siap = False
    if adalah_mindthegapps(st.zip_name):
        return _layar_satu_pilihan_img(st, tampilkan_selesai_adb)
    return _layar_dua_pilihan_img(st, tampilkan_selesai_adb, pilih_berikutnya)


def tampilkan_gagal_adb(st, sel):
    """Layar setelah kirim gagal (mockup yang disetujui): info hp, File dan Status Gagal, JALANKAN dan Kembali,
    lalu log kirim. Langkah pemasangan tidak tampil di sini."""
    b = adb_bingkai_info(st)
    b.append(rom_info("File", st.zip_name))
    b.append(rom_info("Status", tr("Gagal"), gaya_nilai=ORANYE))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("JALANKAN"), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == 1))
    b.append(rom_garis())
    # Sisa tinggi layar untuk log. Satu baris disisakan untuk bingkai bawah.
    b += adb_log_bingkai(st, tinggi_layar() - len(b) - 1)
    b.append(rom_bingkai_bawah())
    return b


def layar_gagal_adb(st):
    """Layar setelah kirim gagal. JALANKAN mengirim zip lagi. Kembali mengembalikan False."""
    return _layar_dua_pilihan_img(st, tampilkan_gagal_adb, lambda st, baris_log: aksi_kirim_adb(st))


def tampilkan_cek_zip_adb(st, sel):
    """Layar CEK ADB SIDELOAD setelah zip berikutnya dipilih (mockup yang disetujui): langkah pemasangan,
    File dan Status, lalu CEK dan Kembali. Pesan CEK tampil di bawah Kembali, di dalam bingkai."""
    b = [rom_bingkai_atas(), rom_header("ADB SIDELOAD"), rom_garis()]
    b += adb_blok_langkah_bingkai(st)
    b.append(rom_garis())
    b.append(rom_info("File", st.zip_name))
    b.append(rom_info("Status", tr("belum dikirim")))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("CEK ADB SIDELOAD"), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == 1))
    pesan = img_pesan_bingkai(st)
    if pesan:
        b.append(rom_garis())
        b += pesan
    b.append(rom_bingkai_bawah())
    return b


def layar_cek_zip_adb(st):
    """Layar CEK setelah zip berikutnya dipilih. CEK berhasil lanjut ke layar zip (JALANKAN). Kembali mengembalikan False."""
    return _layar_dua_pilihan_img(st, tampilkan_cek_zip_adb, lambda st, baris_log: aksi_cek_adb(st))


def adb_log_bingkai(st, ruang):
    """Log kirim di dalam bingkai, dengan warna seperti kotak log lama. Kalau tidak muat dalam ruang baris,
    baris yang paling lama disembunyikan."""
    keluar = []
    for jenis, teks in st.log:
        if jenis == "W":
            # Baris waktu: teks di kiri, angka rata kanan. teks berisi (label, nilai).
            keluar.append(rom_info(teks[0], teks[1]))
        elif jenis in ("J", "G"):
            keluar += rom_teks(teks, ORANYE)
        elif jenis in ("S", "N"):
            keluar += rom_teks(teks, ABU_TEKS)
        else:
            # P dan L: teks biasa.
            keluar += rom_teks(teks, None)
    return keluar[-ruang:] if ruang > 0 else []


def tampilkan_kirim_adb(st):
    """Layar saat zip dikirim (mockup yang disetujui): info hp, File, Status dan Waktu, lalu log kirim.
    Langkah pemasangan dan menu tidak tampil selama kirim."""
    b = adb_bingkai_info(st)
    b.append(rom_info("File", st.zip_name))
    b.append(rom_info("Status", tr("pengiriman")))
    b.append(rom_info("Waktu", adb_teks_waktu(st)))
    b.append(rom_garis())
    # Sisa tinggi layar untuk log. Satu baris disisakan untuk bingkai bawah.
    b += adb_log_bingkai(st, tinggi_layar() - len(b) - 1)
    b.append(rom_bingkai_bawah())
    return b


def tampilkan_tunggu_adb():
    """Layar saat CEK ADB SIDELOAD menunggu izin USB dari popup. Tanpa info dan tanpa pilihan, sama seperti FLASH FILE IMG."""
    b = [rom_bingkai_atas(), rom_header("ADB SIDELOAD"), rom_garis()]
    b += rom_teks(tr("Menunggu izin USB..."), TEBAL)
    b += rom_teks(tr("Tekan Oke atau Izinkan pada popup."), ABU_TEKS)
    b += rom_teks(tr("Batas waktu {d} detik.", d=CEK_USB_TIMEOUT), ABU_TEKS)
    b.append(rom_bingkai_bawah())
    return b


def aksi_cek_adb(st):
    """CEK ADB SIDELOAD dari layar awal. Layar tunggu tampil selama worker berjalan. Hasil dan pesan
    digambar ulang di layar awal setelah itu, tidak di kotak log di bawah."""
    adb_tambah_log(st, f"== {tr('CEK ADB SIDELOAD')} ==", "J")
    rom_gambar(tampilkan_tunggu_adb())
    with rom_penjaga_ukuran():
        # Layar tunggu tidak berubah selama worker berjalan, jadi tidak perlu digambar ulang setiap pesan.
        if _jalankan_adb(st, ["adb-cek"], lambda: None) == "ok":
            st.siap = True
            adb_tambah_log(st, tr("Perangkat ADB siap. Pilih zip, lalu tekan JALANKAN."))


def aksi_kirim_adb(st):
    """JALANKAN dari layar zip: kirim zip. Layar kirim digambar ulang setiap ada baris baru dari worker."""
    if not st.zip_path or st.zip_size <= 0:
        adb_tambah_log(st, tr("Pilih file zip dulu."))
        return
    # Saat JALANKAN, log dikosongkan. Yang tampil hanya dari KIRIM ZIP ke bawah.
    st.log = []
    st.status_aktif = False
    adb_tambah_log(st, f"== {tr('KIRIM ZIP')} ==", "J")
    adb_tambah_log(st, "[1/1] " + tr("kirim") + " " + st.zip_name, "P")
    st.mulai_kirim = None
    st.kirim_aktif = True
    st.gagal = False

    def gambar():
        # Hanya baris yang berubah yang ditulis ulang, jadi Waktu yang berubah tiap detik tidak membuat layar berkedip.
        rom_gambar(tampilkan_kirim_adb(st), hanya_berubah=True)

    rom_gambar(tampilkan_kirim_adb(st))
    with rom_penjaga_ukuran():
        hasil = _jalankan_adb(st, ["adb-kirim", st.zip_path], gambar, kirim=True)
    if hasil == "ok":
        st.sent = True
        if st.mulai_kirim is not None:
            lama = format_durasi(time.monotonic() - st.mulai_kirim)
            adb_tambah_waktu(st, tr("Selesai dalam"), lama)
    else:
        st.gagal = True
        if st.mulai_kirim is not None:
            # Gagal setelah pengiriman mulai: baris GAGAL sudah ada, lalu berapa lama sampai berhenti.
            lama = format_durasi(time.monotonic() - st.mulai_kirim)
            adb_tambah_waktu(st, tr("Berhenti setelah"), lama)
    gambar()
    st.mulai_kirim = None
    st.kirim_aktif = False


def adb_pilih_zip(st, jalur):
    st.zip_path = jalur
    st.zip_name = os.path.basename(jalur)
    try:
        st.zip_size = os.path.getsize(jalur)
    except OSError:
        st.zip_size = 0
    st.sent = False
    st.gagal = False
    if not adalah_zip(jalur):
        adb_tambah_log(st, tr("Peringatan: file ini tidak terbaca sebagai zip."))


def menu_adb_sideload():
    """Layar ADB SIDELOAD: cek hp, pilih zip, lalu kirim. Kembali keluar ke menu utama."""
    st = AdbState()
    while True:
        # Sebelum CEK berhasil: layar awal, atau layar CEK dengan File kalau zip berikutnya sudah dipilih.
        # Setelah hp terdeteksi dan sebelum zip dipilih: layar terdeteksi.
        if not st.siap and not st.sent:
            layar = layar_cek_zip_adb if st.zip_name else layar_awal_adb
            if not layar(st):
                return
            continue
        if not st.zip_name:
            if not layar_terdeteksi_adb(st):
                return
            continue
        # Zip sudah dipilih, belum dikirim dan tidak gagal: layar setelah zip dipilih.
        if not st.sent and not st.gagal:
            if not layar_zip_adb(st):
                return
            continue
        # Setelah kirim: layar selesai kalau berhasil, layar gagal kalau tidak.
        if st.sent:
            lanjut = layar_selesai_adb(st)
        else:
            lanjut = layar_gagal_adb(st)
        if not lanjut:
            return


# ---------- FLASH FILE IMG ----------
# Layar mengikuti mockup yang disetujui dan aturan di Flashmate Android (FlashImgActivity).
# Log memakai kotak log ADB SIDELOAD dan hanya tampil di layar. Tidak ada angka waktu di layar ini.
IMG_NAMA_CEPAT = [("1", "boot"), ("2", "init_boot"), ("3", "vendor_boot"), ("4", "recovery")]
IMG_PESAN_TIDAK_TERBACA = "Hp belum terbaca lewat USB. Pastikan hp dalam mode fastboot dan kabel terpasang, lalu coba lagi."
IMG_PESAN_BANYAK_USB = "Ada lebih dari satu perangkat USB terhubung. Sisakan hp saja, lalu coba lagi."
IMG_PESAN_IZIN = "izin USB belum diberikan. Coba lagi, lalu tekan Oke pada popup."
IMG_PESAN_TIDAK_SELESAI = "proses berhenti sebelum selesai. Coba lagi."


class ImgState(AdbState):
    """Keadaan layar FLASH FILE IMG selama layar dibuka. Memakai kotak log yang sama dengan ADB SIDELOAD."""

    def __init__(self):
        super().__init__()
        self.target = None      # {"product", "serial"} dari CEK HP
        self.partisi = ""       # nama partisi yang diisi di NAMA PARTISI
        self.file_path = None
        self.file_name = ""
        self.file_size = 0
        self.file_folder = ""
        self.hasil = None       # (partisi tujuan, slot aktif) setelah flash berhasil
        self.gagal = None       # alasan setelah flash gagal; layar tetap menampilkan form
        self.alasan = ""        # pesan GAGAL terakhir dari worker
        self.persen = 0         # persentase flash terakhir dari baris status worker


def img_partisi_valid(teks):
    """Sama seperti Android: huruf kecil, angka, dan garis bawah."""
    return re.fullmatch(r"[a-z0-9_]+", teks) is not None


def img_langkah(st):
    """Langkah FILE IMG sekarang. Menu hanya menampilkan langkah berikutnya, sesuai urutan di layar."""
    if st.hasil:
        return "hasil"
    if not st.target:
        return "cek"
    if not st.partisi:
        return "partisi"
    if not st.file_path:
        return "file"
    return "jalankan"


IMG_MENU_LANGKAH = {"cek": "CEK FASTBOOT", "partisi": "NAMA PARTISI", "file": "PILIH FILE .IMG", "jalankan": "JALANKAN"}


def img_teks_slot(t):
    """Teks Slot aktif di layar: a atau b, tidak ada (hp tanpa slot A/B), atau tidak terbaca."""
    if not t:
        return tr("belum dicek")
    slot = t.get("slot")
    if slot is None:
        return tr("tidak terbaca")
    return slot or tr("tidak ada")


def img_cari_file():
    """File .img di penyimpanan HP. Hanya yang ada langsung di penyimpanan utama, atau langsung di dalam satu
    folder teratas. File di folder yang lebih dalam tidak ditampilkan. Folder Android dan symlink dilewati.
    Terbaru di atas. None kalau penyimpanan belum bisa dibaca."""
    if not os.path.isdir(STORAGE_HP):
        return None
    akar = os.path.realpath(STORAGE_HP)
    hasil = []

    def tambah_dari(folder, label):
        try:
            entri = list(os.scandir(folder))
        except OSError:
            return
        for e in entri:
            try:
                if e.is_symlink() or not e.is_file(follow_symlinks=False):
                    continue
                if not e.name.lower().endswith(".img"):
                    continue
                info = e.stat(follow_symlinks=False)
            except OSError:
                continue
            hasil.append((info.st_mtime, info.st_size, e.path, label))

    tambah_dari(akar, tr("penyimpanan utama"))
    try:
        teratas = list(os.scandir(akar))
    except OSError:
        teratas = []
    for e in teratas:
        try:
            if e.name == "Android" or e.is_symlink() or not e.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        tambah_dari(e.path, e.name)
    return sorted(hasil, key=lambda x: x[0], reverse=True)


def img_detail_file(folder, ukuran, mtime):
    """Baris abu-abu di bawah nama file: folder · ukuran · tanggal. Kalau tidak muat dalam 36 kolom, nama folder dipotong."""
    akhir = f" · {ukuran_ringkas(ukuran)} · {tanggal_ringkas(mtime)}"
    sisa = ROM_TEKS - len(akhir)
    if len(folder) > sisa:
        folder = folder[: max(sisa - 1, 0)] + "…"
    return folder + akhir


def tampilkan_pilih_file_img(st, kandidat, sel, pesan):
    """Layar 4 FLASH FILE IMG: info nama partisi, dicari di, dan jumlah file, lalu daftar file .img dan Kembali."""
    b = [rom_bingkai_atas(), rom_header("FLASH FILE IMG"), rom_garis()]
    b.append(rom_info("Nama partisi", st.partisi or tr("belum diisi")))
    b.append(rom_info(tr("Dicari di"), tr("penyimpanan HP")))
    b.append(rom_info("File .img", tr("{n} ditemukan", n=len(kandidat))))
    b.append(rom_garis())
    b += rom_teks(tr("Pilih file .img"), TEBAL)
    b.append(rom_garis())
    for i, (mtime, ukuran, jalur, folder) in enumerate(kandidat):
        b.append(rom_pilihan(os.path.basename(jalur), sel == i))
        b.append(rom_tengah(img_detail_file(folder, ukuran, mtime), PUTIH))
        b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == len(kandidat)))
    if pesan:
        b.append(rom_garis())
        b += rom_teks(pesan, TEBAL)
    b.append(rom_bingkai_bawah())
    return b


def pilih_file_img(st):
    """Layar 4 FLASH FILE IMG: daftar file .img. ENTER memilih file dan mengisi st.file_*.
    Kembali mengosongkan nama partisi, jadi layar berikutnya adalah NAMA PARTISI."""
    kandidat = img_cari_file()
    daftar = kandidat or []
    pesan = ""
    if kandidat is None:
        pesan = tr("Akses penyimpanan HP belum ada. Jalankan ulang perintah awal, lalu izinkan akses penyimpanan.")
    elif not kandidat:
        pesan = tr("Tidak ada file .img di penyimpanan HP. Simpan file dulu, lalu pilih lagi.")
    sel = 0
    sembunyikan_kursor()
    while True:
        frame = tampilkan_pilih_file_img(st, daftar, sel, pesan)
        rom_gambar(frame)
        with rom_penjaga_ukuran():
            tombol = baca_tombol()
        jumlah = len(daftar) + 1
        if tombol == "UP":
            sel = (sel - 1) % jumlah
        elif tombol == "DOWN":
            sel = (sel + 1) % jumlah
        elif tombol == "ENTER":
            if sel == len(daftar):
                st.partisi = ""
                return
            _, ukuran, jalur, folder = daftar[sel]
            st.file_path = jalur
            st.file_name = os.path.basename(jalur)
            st.file_size = ukuran
            st.file_folder = folder
            return


IMG_PARTISI_KETIK = len(IMG_NAMA_CEPAT)         # indeks Ketik sendiri di daftar nama partisi
IMG_PARTISI_KEMBALI = len(IMG_NAMA_CEPAT) + 1   # indeks Kembali di daftar nama partisi
IMG_PARTISI_JUMLAH = len(IMG_NAMA_CEPAT) + 2


def tampilkan_pilih_partisi_img(st, sel):
    """Layar 3 FLASH FILE IMG: header disambung dengan info perangkat lewat garis pembatas, lalu daftar nama partisi."""
    t = st.target
    b = [rom_bingkai_atas(), rom_header("FLASH FILE IMG"), rom_garis()]
    b.append(rom_info("Perangkat", (t.get("nama") or tr("tidak terbaca")) if t else tr("belum dicek")))
    b.append(rom_info("Codename", t["product"] if t else tr("belum dicek")))
    b.append(rom_info("Serial", t["serial"] if t else tr("belum dicek")))
    b.append(rom_info("Slot aktif", img_teks_slot(t)))
    b.append(rom_garis())
    b += rom_teks(tr("Pilih nama partisi"), TEBAL)
    b.append(rom_garis())
    for i, (_, nama) in enumerate(IMG_NAMA_CEPAT):
        b.append(rom_pilihan(nama, sel == i))
    b.append(rom_pilihan(tr("Ketik sendiri"), sel == IMG_PARTISI_KETIK))
    b.append(rom_tengah(tr("contoh: vbmeta, super, boot_a"), ABU_TEKS))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == IMG_PARTISI_KEMBALI))
    b.append(rom_bingkai_bawah())
    return b


def _ketik_nama_partisi(st, baris):
    """Prompt nama partisi di bawah bingkai, mulai di baris yang diberikan. Kosong kembali tanpa pesan.
    Nama tidak valid masuk ke log, lalu tampil di layar NAMA PARTISI."""
    sys.stdout.write("\033[%d;1H\033[K" % baris)
    sys.stdout.flush()
    tampilkan_kursor()
    ketik = ask(INDENT + tr("Nama partisi: ")).strip()
    if not ketik:
        return
    if not img_partisi_valid(ketik):
        adb_tambah_log(st, tr("Nama partisi tidak valid. Pakai huruf kecil, angka, atau garis bawah, contoh: boot"), "G")
        return
    st.partisi = ketik


def pilih_partisi_img(st):
    """Layar 3 FLASH FILE IMG: daftar nama partisi. Panah atas-bawah memilih, Enter memakai pilihan.
    Ketik sendiri meminta nama di bawah bingkai. Kembali menutup daftar tanpa mengubah nama partisi."""
    sel = 0
    sembunyikan_kursor()
    while True:
        frame = tampilkan_pilih_partisi_img(st, sel)
        rom_gambar(frame)
        with rom_penjaga_ukuran():
            tombol = baca_tombol()
        if tombol == "UP":
            sel = (sel - 1) % IMG_PARTISI_JUMLAH
        elif tombol == "DOWN":
            sel = (sel + 1) % IMG_PARTISI_JUMLAH
        elif tombol == "ENTER":
            if sel == IMG_PARTISI_KEMBALI:
                return
            if sel == IMG_PARTISI_KETIK:
                _ketik_nama_partisi(st, len(frame) + 2)
                return
            st.partisi = IMG_NAMA_CEPAT[sel][1]
            return


def _jalankan_img(st, baris_log, args, gambar=None):
    """Menjalankan worker FILE IMG lewat FIFO. Setiap baris dari worker langsung masuk ke kotak log.
    Kalau gambar diberikan, layar itu yang digambar ulang setiap ada baris baru. Kalau tidak, kotak log di bawah."""
    def tampil():
        if gambar is not None:
            gambar()
        else:
            adb_tulis_log(st, baris_log)

    def tangani(kode, isi):
        if kode == "T":
            try:
                d = json.loads(isi)
            except ValueError:
                d = None
            st.target = d if isinstance(d, dict) and d.get("product") and d.get("serial") else None
        elif kode == "S":
            adb_status_log(st, isi)
            m = re.search(r"(\d+)%$", isi)
            if m:
                st.persen = int(m.group(1))
        elif kode == "L":
            adb_tambah_log(st, isi)
        elif kode == "R":
            part, _, slot = isi.partition(" ")
            st.hasil = (part, slot.strip())
        elif kode == "G":
            adb_bersih_status(st)
            st.alasan = isi
            adb_tambah_log(st, tr("GAGAL: {e}", e=isi), "G")
        tampil()

    hasil = jalankan_worker_fifo(
        args, tangani, None, "img",
        (IMG_PESAN_TIDAK_TERBACA, IMG_PESAN_BANYAK_USB, IMG_PESAN_IZIN, IMG_PESAN_TIDAK_SELESAI))
    adb_bersih_status(st)
    tampil()
    return hasil


def aksi_cek_img(st, baris_log):
    """Cek hp. Dipakai saat layar dibuka dan saat 1 (CEK FASTBOOT) dipilih. Hanya hasil yang tampil di log."""
    st.target = None
    rom_gambar(tampilkan_tunggu_img())
    with rom_penjaga_ukuran():
        _jalankan_img(st, baris_log, ["img-cek"])


IMG_POPUP_SLOT = "Ada slot A/B: file ditulis ke slot yang aktif (contoh: boot_a). Tanpa slot: langsung ke partisi ini."
IMG_POPUP_PERINGATAN = ("Isi partisi akan diganti. Aplikasi tidak mengecek file ini. Kalau file salah, hp bisa gagal "
                        "menyala dan tidak bisa dikembalikan.")


def tampilkan_popup_konfirmasi_img(st, sel):
    """Popup konfirmasi sebelum flash (layar 6): apa yang akan ditulis, slot, peringatan, lalu Tidak dan Ya."""
    b = [rom_bingkai_atas(), rom_header("FLASH FILE IMG"), rom_garis()]
    b += rom_teks(tr("Flash {f} ke partisi {p} di hp {c}?", f=st.file_name, p=st.partisi,
                     c=st.target["product"]), TEBAL)
    b.append(rom_garis())
    b += rom_teks(tr(IMG_POPUP_SLOT), ABU_TEKS)
    b.append(rom_garis())
    b += rom_teks(tr(IMG_POPUP_PERINGATAN), ABU_TEKS)
    b.append(rom_garis())
    b.append(rom_baris(tr("Lanjutkan flash?"), gaya_kiri=TEBAL))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Tidak"), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Ya"), sel == 1))
    b.append(rom_bingkai_bawah())
    return b


def popup_konfirmasi_img(st):
    """Popup konfirmasi sebelum flash. Tidak terpilih dulu. Mengembalikan True hanya kalau Ya dipilih."""
    sel = 0
    sembunyikan_kursor()
    while True:
        rom_gambar(tampilkan_popup_konfirmasi_img(st, sel))
        with rom_penjaga_ukuran():
            tombol = baca_tombol()
        if tombol == "UP":
            sel = (sel - 1) % 2
        elif tombol == "DOWN":
            sel = (sel + 1) % 2
        elif tombol == "ENTER":
            return sel == 1


def aksi_jalankan_img(st):
    if not st.target:
        adb_tambah_log(st, tr("HP belum dicek. Pilih CEK FASTBOOT dulu."))
        return
    if not st.partisi:
        adb_tambah_log(st, tr("Nama partisi belum diisi. Pilih NAMA PARTISI dulu."))
        return
    if not st.file_path:
        adb_tambah_log(st, tr("File .img belum dipilih. Pilih PILIH FILE .IMG dulu."))
        return
    if not os.path.isfile(st.file_path):
        adb_tambah_log(st, tr("File .img tidak ada lagi. Pilih PILIH FILE .IMG lagi."))
        return
    if not popup_konfirmasi_img(st):
        adb_tambah_log(st, tr("Flash dibatalkan."))
        return
    # Setelah YA, layar proses flash digambar. Log hanya berisi aksi ini, jadi log flash sebelumnya dihapus.
    st.log = []
    st.status_aktif = False
    st.persen = 0
    st.alasan = ""
    st.gagal = None  # status GAGAL dari flash sebelumnya hanya dihapus kalau flash dijalankan

    def gambar():
        rom_gambar(tampilkan_flash_img(st), hanya_berubah=True)

    gambar()
    mulai = time.monotonic()
    # Penjaga ukuran ikut jalan selama flash: layar digambar ulang kalau hp diperbesar atau diperkecil,
    # walaupun worker belum mengirim pesan baru.
    with rom_penjaga_ukuran():
        hasil = _jalankan_img(st, None,
                              ["img-flash", st.partisi, st.file_path, st.target["product"], st.target["serial"]],
                              gambar)
    lama = format_durasi(time.monotonic() - mulai)
    if hasil == "ok":
        adb_tambah_waktu(st, tr("Selesai dalam"), lama)
    else:
        # Gagal: status GAGAL dan alasannya tampil di layar. Detail lengkap hanya muncul saat gagal.
        st.gagal = st.alasan or tr(IMG_PESAN_TIDAK_SELESAI)
        adb_tambah_log(st, tr("Detail lengkap: {f}", f=_lokasi_usb_log()))


def img_pesan_flash(st):
    """Tiga baris terakhir dari log untuk layar proses flash: status, GAGAL, waktu, atau detail."""
    keluar = []
    for jenis, teks in st.log[-3:]:
        if jenis == "W":
            keluar += rom_teks(f"{teks[0]} {teks[1]}", ABU_TEKS)
        elif jenis == "G":
            keluar += rom_teks(teks, TEBAL)
        elif jenis in ("S", "L"):
            keluar += rom_teks(teks, ABU_TEKS)
    return keluar


def _kepala_flash_img(st):
    """Bagian atas layar FILE IMG: bingkai, judul, info perangkat dan file, lalu garis. Dipakai layar flash dan reboot."""
    t = st.target
    b = [rom_bingkai_atas(), rom_header("FLASH FILE IMG"), rom_garis()]
    b.append(rom_info("Perangkat", (t.get("nama") or tr("tidak terbaca")) if t else tr("belum dicek")))
    b.append(rom_info("Codename", t["product"] if t else tr("belum dicek")))
    b.append(rom_info("Serial", t["serial"] if t else tr("belum dicek")))
    b.append(rom_info("Slot aktif", img_teks_slot(t)))
    b.append(rom_info("Nama partisi", st.partisi or tr("belum diisi")))
    b.append(rom_info("File", st.file_name or tr("belum dipilih")))
    b.append(rom_garis())
    return b


def _badan_flash_img(st):
    """Bagian layar FILE IMG dari bingkai atas sampai pesan terakhir. Dipakai layar proses, hasil, dan gagal."""
    b = _kepala_flash_img(st)
    gagal = st.gagal or any(jenis == "G" for jenis, _ in st.log)
    if gagal:
        nilai, gaya = " %s " % tr("GAGAL"), "1;30;48;5;208"
    elif st.hasil:
        nilai, gaya = tr("selesai"), TEBAL
    else:
        nilai, gaya = tr("flash berjalan"), TEBAL
    b.append(rom_info(tr("Status"), nilai, gaya_nilai=gaya))
    persen = 100 if st.hasil else st.persen
    b.append(rom_info(tr("Keseluruhan"), "%d%%" % persen))
    b.append(rom_bar(persen))
    pesan = img_pesan_flash(st)
    if pesan:
        b.append(rom_garis())
        b += pesan
    return b


def tampilkan_flash_img(st):
    """Layar proses flash FILE IMG, selama flash masih berjalan."""
    b = _badan_flash_img(st)
    b.append(rom_bingkai_bawah())
    return b


def tampilkan_hasil_img(st, sel):
    """Layar setelah flash berhasil: di bawah pesan ada FLASH FILE LAIN dan REBOOT PERANGKAT."""
    b = _badan_flash_img(st)
    b.append(rom_garis())
    b.append(rom_pilihan(tr("FLASH FILE LAIN"), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("REBOOT PERANGKAT"), sel == 1))
    b.append(rom_bingkai_bawah())
    return b


def tampilkan_gagal_img(st, sel):
    """Layar setelah flash gagal: status GAGAL dan alasannya tetap tampil. JALANKAN untuk coba lagi, Kembali untuk pilih file lagi."""
    b = _badan_flash_img(st)
    b.append(rom_garis())
    b.append(rom_pilihan(tr(IMG_MENU_LANGKAH["jalankan"]), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == 1))
    b.append(rom_bingkai_bawah())
    return b


def layar_hasil_img(st):
    """Layar setelah flash berhasil. Dipilih dengan panah atas-bawah lalu Enter, tanpa Kembali.
    Mengembalikan "lain" untuk FLASH FILE LAIN, atau "reboot" untuk REBOOT PERANGKAT."""
    sel = 0
    sembunyikan_kursor()
    while True:
        rom_gambar(tampilkan_hasil_img(st, sel))
        with rom_penjaga_ukuran():
            tombol = baca_tombol()
        if tombol == "UP":
            sel = (sel - 1) % 2
        elif tombol == "DOWN":
            sel = (sel + 1) % 2
        elif tombol == "ENTER":
            return "lain" if sel == 0 else "reboot"


def _lokasi_usb_log():
    """Lokasi usb.log dengan ~ untuk folder home, supaya pendek di layar."""
    return fbusb.USB_LOG.replace(os.path.expanduser("~"), "~", 1)


def tampilkan_reboot_gagal_img(st):
    """Layar REBOOT PERANGKAT yang gagal: info perangkat dan file, status GAGAL dengan alasannya, lalu menunggu Enter."""
    b = _kepala_flash_img(st)
    b.append(rom_info(tr("Status"), " %s " % tr("GAGAL"), gaya_nilai="1;30;48;5;208"))
    b.append(rom_garis())
    b += img_pesan_flash(st)
    b.append(rom_garis())
    b += rom_teks(tr("Tekan Enter untuk kembali ke menu..."), ABU_TEKS)
    b.append(rom_bingkai_bawah())
    return b


def layar_reboot_gagal_img(st):
    """Menampilkan layar REBOOT PERANGKAT yang gagal sampai Enter ditekan. Setelah itu kembali ke menu utama."""
    sembunyikan_kursor()
    while True:
        rom_gambar(tampilkan_reboot_gagal_img(st))
        with rom_penjaga_ukuran():
            tombol = baca_tombol()
        if tombol == "ENTER":
            return


def aksi_reboot_img(st):
    """REBOOT PERANGKAT. Kalau perintah reboot terkirim, tidak ada layar perantara: langsung kembali ke menu utama.
    Kalau gagal, layar dan alasannya tampil sampai Enter ditekan."""
    st.log = []
    st.status_aktif = False
    adb_tambah_log(st, f"== {tr('REBOOT PERANGKAT')} ==", "J")
    # Worker jalan tanpa menggambar layar. Layar hanya digambar kalau gagal.
    if _jalankan_img(st, None, ["img-reboot"], lambda: None) == "ok":
        return
    layar_reboot_gagal_img(st)


def img_reset_berkas(st):
    """FLASH FILE LAIN: partisi dan file dikosongkan. Hasil CEK HP tetap dipakai."""
    st.partisi = ""
    st.file_path = None
    st.file_name = ""
    st.file_size = 0
    st.file_folder = ""
    st.hasil = None
    st.gagal = None
    st.log = []
    st.status_aktif = False


# Layar 1 FLASH FILE IMG (sebelum hp dicek): bingkai 40 kolom seperti FLASH FASTBOOT ROM.
# CEK FASTBOOT dan Kembali dipilih dengan panah atas-bawah lalu Enter, tanpa nomor.
def tampilkan_awal_img(st, sel):
    b = [rom_bingkai_atas(), rom_header("FLASH FILE IMG"), rom_garis()]
    b.append(rom_pilihan(tr("CEK FASTBOOT"), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == 1))
    pesan = img_pesan_bingkai(st)
    if pesan:
        b.append(rom_garis())
        b += pesan
    b.append(rom_bingkai_bawah())
    return b


def tampilkan_tunggu_img():
    """Layar saat CEK FASTBOOT menunggu izin USB dari popup. Tanpa info dan tanpa pilihan, sama seperti FASTBOOT ROM."""
    b = [rom_bingkai_atas(), rom_header("FLASH FILE IMG"), rom_garis()]
    b += rom_teks(tr("Menunggu izin USB..."), TEBAL)
    b += rom_teks(tr("Tekan Oke atau Izinkan pada popup."), ABU_TEKS)
    b += rom_teks(tr("Batas waktu {d} detik.", d=CEK_USB_TIMEOUT), ABU_TEKS)
    b.append(rom_bingkai_bawah())
    return b


def img_pesan_bingkai(st):
    """Tiga pesan terakhir dari log, misalnya izin USB belum diberikan. Dibungkus di dalam bingkai."""
    keluar = []
    for jenis, teks in st.log[-3:]:
        if jenis in ("G", "L", "S"):
            keluar += rom_teks(teks, TEBAL if jenis == "G" else ABU_TEKS)
    return keluar


def _layar_dua_pilihan_img(st, bangun, aksi):
    """Layar FLASH FILE IMG dengan dua pilihan: pilihan pertama menjalankan aksi, pilihan kedua Kembali.
    Dipilih dengan panah atas-bawah lalu Enter. Kembali mengembalikan False; aksi selesai mengembalikan True."""
    sel = 0
    sembunyikan_kursor()
    while True:
        frame = bangun(st, sel)
        rom_gambar(frame)
        with rom_penjaga_ukuran():
            tombol = baca_tombol()
        if tombol == "UP":
            sel = (sel - 1) % 2
        elif tombol == "DOWN":
            sel = (sel + 1) % 2
        elif tombol == "ENTER":
            if sel == 1:
                return False
            aksi(st, len(frame) + 2)
            return True


def layar_awal_img(st):
    """Layar 1 FLASH FILE IMG. Enter pada CEK FASTBOOT menjalankan cek lalu layar ini digambar ulang."""
    return _layar_dua_pilihan_img(st, tampilkan_awal_img, lambda st, baris_log: aksi_cek_img(st, baris_log))


# Layar 2 FLASH FILE IMG (hp sudah dicek, nama partisi belum diisi): info Perangkat, lalu NAMA PARTISI dan Kembali.
def tampilkan_partisi_img(st, sel):
    t = st.target
    b = [rom_bingkai_atas(), rom_header("FLASH FILE IMG"), rom_garis()]
    b.append(rom_info("Perangkat", (t.get("nama") or tr("tidak terbaca")) if t else tr("belum dicek")))
    b.append(rom_info("Codename", t["product"] if t else tr("belum dicek")))
    b.append(rom_info("Serial", t["serial"] if t else tr("belum dicek")))
    b.append(rom_info("Slot aktif", img_teks_slot(t)))
    # Baris nama partisi hanya tampil setelah nama partisi dipilih.
    if st.partisi:
        b.append(rom_info("Nama partisi", st.partisi))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("NAMA PARTISI"), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == 1))
    pesan = img_pesan_bingkai(st)
    if pesan:
        b.append(rom_garis())
        b += pesan
    b.append(rom_bingkai_bawah())
    return b


def layar_partisi_img(st):
    """Layar 2 FLASH FILE IMG. Enter pada NAMA PARTISI membuka daftar nama partisi (layar 3)."""
    return _layar_dua_pilihan_img(st, tampilkan_partisi_img, lambda st, baris_log: pilih_partisi_img(st))


def tampilkan_jalankan_img(st, sel):
    """Layar 5 FLASH FILE IMG: info perangkat, nama partisi, dan file, lalu JALANKAN dan Kembali."""
    t = st.target
    b = [rom_bingkai_atas(), rom_header("FLASH FILE IMG"), rom_garis()]
    b.append(rom_info("Perangkat", (t.get("nama") or tr("tidak terbaca")) if t else tr("belum dicek")))
    b.append(rom_info("Codename", t["product"] if t else tr("belum dicek")))
    b.append(rom_info("Serial", t["serial"] if t else tr("belum dicek")))
    b.append(rom_info("Slot aktif", img_teks_slot(t)))
    b.append(rom_info("Nama partisi", st.partisi or tr("belum diisi")))
    b.append(rom_info("File", st.file_name or tr("belum dipilih")))
    b.append(rom_garis())
    b.append(rom_pilihan(tr(IMG_MENU_LANGKAH["jalankan"]), sel == 0))
    b.append(rom_garis())
    b.append(rom_pilihan(tr("Kembali"), sel == 1))
    pesan = img_pesan_bingkai(st)
    if pesan:
        b.append(rom_garis())
        b += pesan
    b.append(rom_bingkai_bawah())
    return b


def layar_jalankan_img(st):
    """Layar 5 FLASH FILE IMG. Enter pada JALANKAN membuka popup konfirmasi. Kembali mengembalikan False."""
    return _layar_dua_pilihan_img(st, tampilkan_jalankan_img, lambda st, baris_log: aksi_jalankan_img(st))


def layar_gagal_img(st):
    """Layar setelah flash gagal. JALANKAN membuka popup konfirmasi lagi. Kembali mengembalikan False."""
    return _layar_dua_pilihan_img(st, tampilkan_gagal_img, lambda st, baris_log: aksi_jalankan_img(st))


def menu_flash_img():
    """Layar FLASH FILE IMG. Setiap langkah punya layarnya sendiri. Keluar ke menu utama lewat Kembali di layar awal atau nama partisi, atau lewat REBOOT PERANGKAT."""
    st = ImgState()
    # Layar dibuka tanpa cek otomatis. Cek hanya jalan kalau 1 CEK FASTBOOT dipilih.
    while True:
        langkah = img_langkah(st)
        if langkah == "file":
            pilih_file_img(st)
            continue
        if langkah == "jalankan":
            # Setelah flash gagal, layar gagal yang tampil. Kembali di sana juga menghapus status gagal.
            if not (layar_gagal_img(st) if st.gagal else layar_jalankan_img(st)):
                # Kembali: file dikosongkan, jadi layar berikutnya daftar file. Nama partisi tetap.
                st.file_path = None
                st.file_name = ""
                st.file_size = 0
                st.file_folder = ""
                st.gagal = None
            continue
        if langkah == "cek" or langkah == "partisi":
            if not (layar_awal_img(st) if langkah == "cek" else layar_partisi_img(st)):
                return
            continue
        # Langkah terakhir: flash sudah berhasil (st.hasil).
        if layar_hasil_img(st) == "lain":
            img_reset_berkas(st)
            continue
        aksi_reboot_img(st)
        return


# KIRIM FILE (menu 4): file dari folder Download hp ini dikirim ke hp penerima lewat kabel OTG dengan adb push.
# Cara ini sama seperti kirim_file_adb.sh di SKYTOOL. Hanya membaca hp penerima dan menulis file ke folder Download-nya.
KIRIM_FOLDER_HP = os.path.join(HOME, "storage", "shared", "Download")
KIRIM_TUJUAN_HP = "/sdcard/Download"
KIRIM_BATAS_CEK = 10  # detik untuk "adb devices"
KIRIM_BATAS_IZIN = 30  # detik untuk popup izin USB, sama dengan CEK_USB_TIMEOUT
KIRIM_LANGKAH_CEK = [
    "Aktifkan USB debugging (Opsi pengembang).",
    "Sambungkan kabel OTG dari hp penerima ke hp ini, pastikan hp penerima harus dalam mengisi daya.",
    'Setelah pilih 1, di hp penerima jika muncul popup "Izinkan debugging USB", pilih Oke.',
]


class KirimHasil:
    """Hasil satu file: berhasil atau tidak, ukuran, lama kirim, rata-rata kecepatan, dan penyebab gagal."""

    def __init__(self, nama, ukuran, berhasil, detik, rata, pesan=""):
        self.nama = nama
        self.ukuran = ukuran
        self.berhasil = berhasil
        self.detik = detik
        self.rata = rata
        self.pesan = pesan


def kirim_judul():
    kiri, kanan = "FLASHMATE", tr("KIRIM FILE")
    return [INDENT + warna(kiri, ORANYE) + " " * (lebar_teks() - len(kiri) - len(kanan)) + warna(kanan, TEBAL),
            garis_oranye_str()]


def kirim_teks(teks):
    """Teks biasa dengan INDENT, dipotong per kata supaya tidak melewati lebar layar."""
    return [INDENT + baris for baris in (textwrap.wrap(teks, lebar_teks()) or [""])]


def kirim_format_waktu(detik):
    return f"{detik // 60:02d}:{detik % 60:02d}"


def kirim_format_kecepatan(mb_per_detik):
    teks = f"{mb_per_detik:.1f} MB/s"
    return teks.replace(".", ",") if i18n.bahasa() == "id" else teks


def kirim_ukuran_file(nama):
    try:
        return ukuran_ringkas(os.path.getsize(os.path.join(KIRIM_FOLDER_HP, nama)))
    except OSError:
        return "-"


def kirim_izin_usb():
    """Meminta izin USB untuk semua perangkat yang terbaca, seperti ka_izin_usb di SKYTOOL.
    Dipanggil saat CEK PERANGKAT ADB ditekan, bukan saat kabel tersambung."""
    try:
        daftar = list_usb_devices()
    except FbError:
        return
    for dev in daftar:
        try:
            subprocess.run(["termux-usb", "-r", dev], capture_output=True, timeout=KIRIM_BATAS_IZIN)
        except (subprocess.TimeoutExpired, OSError):
            pass


def kirim_cek_hp():
    """Membaca daftar adb. Mengembalikan 'siap', 'izin', 'tanpa_adb', atau None kalau hp penerima belum terdeteksi.
    Hanya membaca, tidak mengubah hp penerima."""
    if shutil.which("adb") is None:
        return "tanpa_adb"
    kirim_izin_usb()
    try:
        keluaran = subprocess.run(["adb", "devices"], capture_output=True, text=True,
                                  timeout=KIRIM_BATAS_CEK).stdout
    except (subprocess.TimeoutExpired, OSError):
        return None
    for baris in keluaran.splitlines():
        kolom = baris.split()
        if len(kolom) == 2 and kolom[1] == "device":
            return "siap"
        if len(kolom) == 2 and kolom[1] == "unauthorized":
            return "izin"
    return None


def kirim_baca_info():
    """Info hp penerima yang sudah siap. Hanya membaca: serial dari adb devices, codename dan model dari getprop."""
    info = {"serial": "", "codename": "", "model": ""}
    try:
        keluaran = subprocess.run(["adb", "devices"], capture_output=True, text=True,
                                  timeout=KIRIM_BATAS_CEK).stdout
    except (subprocess.TimeoutExpired, OSError):
        keluaran = ""
    for baris in keluaran.splitlines():
        kolom = baris.split()
        if len(kolom) == 2 and kolom[1] == "device":
            info["serial"] = kolom[0]
            break
    for kunci, prop in (("codename", "ro.product.device"), ("model", "ro.product.model")):
        try:
            info[kunci] = subprocess.run(["adb", "shell", "getprop", prop], capture_output=True, text=True,
                                         timeout=KIRIM_BATAS_CEK).stdout.strip()
        except (subprocess.TimeoutExpired, OSError):
            info[kunci] = ""
    return info


def kirim_info_perangkat(info):
    """Blok Perangkat, Codename, dan Serial. Perangkat: nama pasar dari codename, kalau tidak ada di tabel pakai model."""
    codename = info.get("codename", "")
    nama = nama_pasar.NAMA_PASAR.get(codename.lower()) or info.get("model", "") or tr("tidak terbaca")
    return [baris_info_kanan("Perangkat", nama),
            baris_info_kanan("Codename", codename or tr("tidak terbaca")),
            baris_info_kanan("Serial", info.get("serial", "") or tr("tidak terbaca"))]


def kirim_daftar_file():
    """Nama semua file di folder Download, urut abjad. None kalau folder belum bisa dibaca."""
    try:
        return sorted(nama for nama in os.listdir(KIRIM_FOLDER_HP)
                      if os.path.isfile(os.path.join(KIRIM_FOLDER_HP, nama)))
    except OSError:
        return None


def kirim_ambil_pilihan(teks, daftar):
    """Nomor (misalnya 1,3 atau 1 3) atau nama file. Mengembalikan (daftar_nama, pesan_salah)."""
    if re.fullmatch(r"\d+(?:[ ,]+\d+)*", teks):
        pilihan = []
        for angka in re.split(r"[ ,]+", teks):
            no = int(angka)
            if not 1 <= no <= len(daftar):
                return [], tr("Pilihan tidak ada.")
            if daftar[no - 1] not in pilihan:
                pilihan.append(daftar[no - 1])
        return pilihan, ""
    if "/" in teks:
        return [], tr("Ketik nama file saja, tanpa folder.")
    if os.path.isfile(os.path.join(KIRIM_FOLDER_HP, teks)):
        return [teks], ""
    return [], tr("File itu tidak ada di folder Download.")


def kirim_baca_byte(pid):
    """Jumlah byte yang sudah dibaca proses adb (rchar di /proc). None kalau proses sudah tidak ada."""
    try:
        with open(f"/proc/{pid}/io") as f:
            for baris in f:
                if baris.startswith("rchar:"):
                    return int(baris.split()[1])
    except (OSError, ValueError):
        pass
    return None


def kirim_gambar(baris):
    """Gambar ulang layar dari pojok kiri atas. Hanya di terminal, supaya tidak berkedip."""
    if sys.stdout.isatty():
        sys.stdout.write("\033[H" + "".join(b + "\033[K\n" for b in baris) + "\033[J")
        sys.stdout.flush()


def kirim_layar_kirim(nama, ukuran, detik, kecepatan, info):
    baris = kirim_judul()
    baris += kirim_info_perangkat(info)
    baris.append(garis_abu_str())
    baris.append(baris_info_kanan("Status", tr("Mengirim")))
    baris.append(baris_info_potong("File", nama))
    baris.append(baris_info_kanan("Waktu", kirim_format_waktu(detik)))
    baris.append(baris_info_kanan("Ukuran", ukuran))
    baris.append(baris_info_kanan("Kecepatan", kecepatan))
    baris.append(garis_abu_str())
    baris += kirim_teks(tr("Jangan cabut kabel OTG sampai layar ini selesai."))
    baris += kirim_teks(tr("Batal: tekan Ctrl+C."))
    return baris


def kirim_pesan_gagal(teks_log):
    """Satu penyebab gagal, dicari dari akhir log adb (sama seperti ka_pesan_gagal di SKYTOOL)."""
    akhir = teks_log[-2000:].lower()
    if "no devices" in akhir or "offline" in akhir:
        return tr("Sambungan ke hp penerima putus. Cek kabel OTG, lalu coba lagi.")
    if "unauthorized" in akhir:
        return tr("Izinkan USB debugging di hp penerima, lalu coba lagi.")
    if "no space" in akhir or "not enough" in akhir:
        return tr("Ruang penyimpanan di hp penerima tidak cukup.")
    return tr("Pengiriman gagal. Cek kabel OTG dan hp penerima, lalu coba lagi.")


def kirim_satu_file(nama, info):
    """Mengirim satu file dengan adb push, seperti kirim_file_adb.sh. Layar diperbarui selama adb berjalan.
    Ctrl+C membatalkan file yang sedang dikirim. Mengembalikan KirimHasil."""
    sumber = os.path.join(KIRIM_FOLDER_HP, nama)
    try:
        ukuran_byte = os.path.getsize(sumber)
    except OSError:
        return KirimHasil(nama, "-", False, 0, "-- MB/s", tr("File itu tidak ada di folder Download."))
    ukuran = ukuran_ringkas(ukuran_byte)
    os.makedirs(FOLDER_LOG, exist_ok=True)
    jalur_log = os.path.join(FOLDER_LOG, "kirim-file-log.txt")
    mulai = time.time()
    t_lalu = mulai
    byte_lalu = 0
    kecepatan = "-- MB/s"
    dibatalkan = False
    bersihkan_layar()
    with open(jalur_log, "w") as log:
        proc = subprocess.Popen(["adb", "push", "-Z", sumber, KIRIM_TUJUAN_HP + "/"],
                                stdout=log, stderr=subprocess.STDOUT)
        try:
            while True:
                selesai = proc.poll() is not None
                now = time.time()
                if now - t_lalu >= 1:
                    byte = kirim_baca_byte(proc.pid)
                    if byte is not None:
                        kecepatan = kirim_format_kecepatan((byte - byte_lalu) / 1024 ** 2 / (now - t_lalu))
                        byte_lalu = byte
                    t_lalu = now
                kirim_gambar(kirim_layar_kirim(nama, ukuran, int(now - mulai), kecepatan, info))
                if selesai:
                    break
                time.sleep(0.2)
        except KeyboardInterrupt:
            dibatalkan = True
            proc.kill()
        proc.wait()
    detik = int(time.time() - mulai)
    with open(jalur_log, encoding="utf-8", errors="replace") as f:
        teks_log = f.read()
    cocok = re.findall(r"([0-9]+(?:\.[0-9]+)?) MB/s", teks_log)
    rata = kirim_format_kecepatan(float(cocok[-1])) if cocok else "-- MB/s"
    if dibatalkan:
        return KirimHasil(nama, ukuran, False, detik, rata, tr("Pengiriman dibatalkan."))
    if proc.returncode == 0:
        return KirimHasil(nama, ukuran, True, detik, rata)
    return KirimHasil(nama, ukuran, False, detik, rata, kirim_pesan_gagal(teks_log))


def kirim_layar_awal(pesan):
    baris = kirim_judul()
    baris += kirim_teks(tr("Sebelum pilih 1, di hp penerima:"))
    for langkah in KIRIM_LANGKAH_CEK:
        baris += adb_teks_langkah("→", tr(langkah))
    baris.append(garis_abu_str())
    baris.append(item_str("1", tr("CEK PERANGKAT ADB")))
    baris.append(item_str("0", tr("Kembali")))
    if pesan:
        baris.append(garis_abu_str())
        baris += kirim_teks(pesan)
    baris.append(garis_oranye_str())
    return baris


def kirim_layar_pilih(daftar, pesan, info):
    baris = kirim_judul()
    baris += kirim_info_perangkat(info)
    baris.append(garis_abu_str())
    baris.append(baris_info_kanan("Status", tr("Siap")))
    baris.append(baris_info_kanan("Folder", "Download"))
    baris.append(garis_abu_str())
    if daftar is None:
        baris += kirim_teks(tr("Folder Download belum bisa dibaca. Jalankan termux-setup-storage dulu."))
    elif not daftar:
        baris.append(INDENT + warna(tr("(tidak ada file di folder Download)"), ABU_TEKS))
    else:
        baris.append(INDENT + tr("File yang ada:"))
        for no, nama in enumerate(daftar, 1):
            awal = f"{no}  "
            baris.append(INDENT + warna(str(no), ORANYE) + "  "
                         + warna(nama[: max(lebar_teks() - len(awal), 0)], TEBAL))
            baris.append(INDENT + " " * len(awal) + warna(kirim_ukuran_file(nama), ABU_TEKS))
    baris.append(garis_abu_str())
    baris.append(item_str("0", tr("Kembali")))
    baris.append(garis_oranye_str())
    if pesan:
        baris += kirim_teks(pesan)
    baris += kirim_teks(tr("Ketik 1,3 untuk banyak file, lalu Enter."))
    return baris


def kirim_layar_selesai(hasil):
    baris = kirim_judul()
    if len(hasil) == 1:
        h = hasil[0]
        baris.append(baris_info_kanan("Status", tr("Selesai")))
        baris.append(baris_info_potong("File", h.nama))
        baris.append(baris_info_kanan("Waktu", kirim_format_waktu(h.detik)))
        baris.append(baris_info_kanan("Ukuran", h.ukuran))
        baris.append(baris_info_kanan("Kecepatan rata-rata", h.rata))
        baris.append(garis_abu_str())
        baris.append(INDENT + "OK  " + tr("File berhasil dikirim"))
        baris += kirim_teks(tr("Lokasi di hp penerima: {tujuan}", tujuan=KIRIM_TUJUAN_HP + "/"))
    else:
        ok = sum(1 for h in hasil if h.berhasil)
        baris.append(baris_info_kanan("Status", tr("{ok} dari {total} file terkirim", ok=ok, total=len(hasil))))
        baris.append(garis_abu_str())
        for h in hasil:
            tanda = "OK" if h.berhasil else "!!"
            awal = f"{tanda}  "
            baris.append(INDENT + warna(tanda, ORANYE) + "  " + h.nama[: max(lebar_teks() - len(awal), 0)])
            if not h.berhasil:
                baris += [INDENT + "    " + b for b in textwrap.wrap(h.pesan, lebar_teks() - 4)]
        baris.append(garis_abu_str())
        baris += kirim_teks(tr("Lokasi di hp penerima: {tujuan}", tujuan=KIRIM_TUJUAN_HP + "/"))
    baris.append(garis_abu_str())
    baris.append(item_str("1", tr("Kirim file berikutnya")))
    baris.append(item_str("0", tr("Kembali")))
    baris.append(garis_oranye_str())
    return baris


def menu_kirim_file():
    """Menu 4 KIRIM FILE: cek hp penerima (1), pilih file, kirim, lalu layar hasil. 0 kembali ke menu utama."""
    layar = "awal"
    pesan = ""
    hasil = []
    info = {}
    while True:
        bersihkan_layar()
        if layar == "awal":
            print("\n".join(kirim_layar_awal(pesan)))
            pesan = ""
            pilih = ask_dengan_garis(INDENT + tr("Pilih: "))
            if pilih == "0":
                return
            if pilih == "1":
                status = kirim_cek_hp()
                if status == "siap":
                    info = kirim_baca_info()
                    layar = "pilih"
                elif status == "izin":
                    pesan = tr("Izinkan USB debugging di hp penerima, lalu cek lagi.")
                elif status == "tanpa_adb":
                    pesan = tr("adb belum terpasang. Jalankan setup.sh dulu.")
            elif pilih:
                pesan = tr("Pilihan tidak ada.")
        elif layar == "pilih":
            daftar = kirim_daftar_file()
            print("\n".join(kirim_layar_pilih(daftar, pesan, info)))
            pesan = ""
            masukan = ask_dengan_garis(INDENT + tr("Pilih: "))
            if masukan in ("", "0"):
                layar = "awal"
                continue
            pilihan, pesan = kirim_ambil_pilihan(masukan, daftar or [])
            if pilihan:
                hasil = [kirim_satu_file(nama, info) for nama in pilihan]
                if len(hasil) == 1 and not hasil[0].berhasil:
                    pesan = hasil[0].pesan
                else:
                    layar = "selesai"
        else:
            print("\n".join(kirim_layar_selesai(hasil)))
            pilih = ask_dengan_garis(INDENT + tr("Pilih: "))
            if pilih == "1":
                layar = "pilih"
            elif pilih == "0":
                return


MENU_UTAMA = [
    ("1", "FLASH FASTBOOT ROM"),
    ("2", "FLASH FILE IMG"),
    ("3", "ADB SIDELOAD"),
    ("4", "KIRIM FILE"),
    ("5", "FLASH ROM PORT"),
    ("0", "Keluar"),
]


# Bar tombol Termux: ↑ ENTER ↓ di baris pertama, CTRL di baris kedua, paling kiri. Ditulis ke
# ~/.termux/termux.properties setiap menu dibuka. Hanya baris extra-keys yang diganti;
# pengaturan lain di file itu tidak diubah.
TERMUX_PROPERTIES = os.path.join(os.path.expanduser("~"), ".termux", "termux.properties")
BAR_TOMBOL_EXTRA_KEYS = (
    "extra-keys = [[{key: '', display: ''},{key: UP},{key: '', display: ''},{key: ENTER, display: ENTER},{key: '', display: ''},{key: DOWN},{key: '', display: ''}],['CTRL',{key: '', display: ''},{key: '', display: ''},{key: '', display: ''},{key: '', display: ''},{key: '', display: ''},{key: BKSP, display: HAPUS}]]"
)


def pasang_bar_tombol():
    """Pastikan baris extra-keys di termux.properties sama dengan BAR_TOMBOL_EXTRA_KEYS.
    Kalau sudah sama, tidak ada yang ditulis dan Termux tidak dimuat ulang."""
    try:
        isi = ""
        if os.path.exists(TERMUX_PROPERTIES):
            with open(TERMUX_PROPERTIES, encoding="utf-8") as f:
                isi = f.read()
        hasil = []
        ada = False
        for b in isi.splitlines():
            if re.match(r"\s*extra-keys\s*=", b):
                if not ada:
                    hasil.append(BAR_TOMBOL_EXTRA_KEYS)
                    ada = True
                continue
            hasil.append(b)
        if not ada:
            hasil.append(BAR_TOMBOL_EXTRA_KEYS)
        baru = "\n".join(hasil)
        if baru.rstrip("\n") == isi.rstrip("\n"):
            return
        os.makedirs(os.path.dirname(TERMUX_PROPERTIES), exist_ok=True)
        with open(TERMUX_PROPERTIES, "w", encoding="utf-8") as f:
            f.write(baru + "\n")
        if shutil.which("termux-reload-settings"):
            subprocess.run(["termux-reload-settings"], check=False, timeout=10)
    except (OSError, subprocess.SubprocessError):
        # Bar tombol hanya kenyamanan. Kalau gagal, menu tetap dibuka.
        pass


def main_menu():
    """Menu utama: panah atas dan bawah memilih, Enter membuka. Tidak ada nomor dan tidak ada prompt Pilih."""
    sel = 0
    while True:
        sembunyikan_kursor()
        bersihkan_layar()
        tampilkan_menu_utama(sel)
        # Penjaga ukuran hanya aktif selama menunggu tombol, jadi berhenti sebelum submenu dibuka.
        with utama_penjaga_ukuran():
            tombol = baca_tombol()
        if tombol == "UP":
            sel = (sel - 1) % len(MENU_UTAMA)
        elif tombol == "DOWN":
            sel = (sel + 1) % len(MENU_UTAMA)
        elif tombol == "ENTER":
            nomor = MENU_UTAMA[sel][0]
            if nomor == "1":
                menu_fastboot_rom()
            elif nomor == "2":
                menu_flash_img()
            elif nomor == "3":
                menu_adb_sideload()
            elif nomor == "4":
                menu_kirim_file()
            elif nomor == "5":
                menu_flash_rom_port()
            elif nomor == "0":
                return


# Log flash hanya disimpan di folder pribadi Termux, bukan di Download. File yang sedang dipakai diberi nama tetap
# dan ditimpa setiap flash. Kalau flash berhasil, file itu dihapus. Kalau gagal, disimpan sebagai log terakhir.
FOLDER_LOG = os.path.join(HOME, ".config", "flashmate-tool", "log")
LOG_SEDANG_BERJALAN = "flashmate-log-sedang-berjalan.txt"
LOG_TERAKHIR = "flashmate-log-terakhir.txt"


def buka_file_log():
    """Membuka file log sementara untuk satu kali flash. Mengembalikan (berkas, jalur).
    Kalau file tidak bisa dibuat, berkas None dan flash tetap jalan."""
    try:
        os.makedirs(FOLDER_LOG, exist_ok=True)
        jalur = os.path.join(FOLDER_LOG, LOG_SEDANG_BERJALAN)
        return open(jalur, "w", encoding="utf-8"), jalur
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


def buat_penulis_status(berkas):
    """Penulis file status untuk layar flash. Isinya pesan Flashmate, terpisah dari baris script di file log.
    Baris: 'P teks' (pesan sebelum flash), 'MULAI', 'F teks' (alasan gagal), 'R terkirim total' (progres byte), 'S kode' (selesai)."""
    def tulis(teks):
        if berkas is None:
            return
        try:
            berkas.write(teks + "\n")
            berkas.flush()
        except OSError:
            pass
    return tulis


def adb_teks_tunggu(nama, label):
    """Teks status saat zip sudah dikirim dan hp sedang memasang (lihat waitTextFor di Flashmate Android)."""
    if adalah_mindthegapps(nama):
        return tr('menunggu {label} memproses file... Jika di layar {label} muncul "Install anyway?", No atau Yes, '
                  'pilih Yes. Jika di layar {label} tidak memunculkan "Install anyway?", No atau Yes, tapi di layar '
                  '{label} langsung muncul tulisan "Install completed with status 0", langsung Reboot system now.',
                  label=label)
    return tr("menunggu {label} memproses file... Jika di layar {label} muncul pilihan Yes atau No, pilih No.",
              label=label)


def adb_teks_selesai(nama, label):
    """Teks log setelah zip terkirim (lihat finishTextFor di Flashmate Android)."""
    if adalah_mindthegapps(nama):
        return tr('MindTheGApps sudah terkirim. Pastikan di layar {label} ada tulisan "Install completed with status 0", '
                  'lalu ikuti langkah di {label} di atas.', label=label)
    return tr('Zip sudah terkirim. Pastikan di layar {label} ada tulisan "Install completed with status 0", '
              'lalu ikuti langkah di {label} di atas.', label=label)


def worker_adb(args):
    """Dijalankan di dalam termux-usb: cek hp atau kirim zip lewat ADB sideload.
    Argumen: mode, jalur FIFO, dan (untuk kirim) jalur zip. Baris untuk layar dikirim lewat FIFO, satu per baris:
    M (mulai), C codename, I nama dan serial (JSON), S status, G gagal, E ok atau gagal. Tidak ada berkas log."""
    mode, jalur = args[0], args[1]
    try:
        tulis = open(jalur, "w", encoding="utf-8", buffering=1)
    except OSError:
        tulis = None

    def kirim(kode, isi=""):
        if tulis is None:
            return
        try:
            tulis.write(f"{kode} {isi.replace(chr(10), ' ')}\n")
            tulis.flush()
        except OSError:
            pass

    try:
        kirim("M")
        try:
            dev = adbsideload.open_adb()
        except FbError as e:
            kirim("G", str(e))
            kirim("E", "gagal")
            return 1
        try:
            codename = dev.connect()
            kirim("C", codename)
            _, serial_usb = dev.identitas_usb()
            nama_hp = nama_pasar.nama_untuk(codename)
            kirim("I", json.dumps({"nama": nama_hp, "serial": serial_usb}))
            if mode == "adb-cek":
                kirim("E", "ok")
                return 0
            zip_path = args[2]
            nama = os.path.basename(zip_path)
            label = codename or tr("perangkat")
            size = os.path.getsize(zip_path)
            # Baris Proses tetap ada. Teks menunggu sudah tampil sejak awal dan tidak berubah sampai selesai.
            kirim("N", tr("Proses mengirim file ke {label}", label=label))
            kirim("S", adb_teks_tunggu(nama, label))

            with open(zip_path, "rb") as f:
                def baca_blok(off, n):
                    f.seek(off)
                    return f.read(n)

                dev.sideload(size, baca_blok, lambda terkirim: None)
            kirim("S", adb_teks_selesai(nama, label))
            kirim("E", "ok")
            return 0
        except FbError as e:
            kirim("G", str(e))
            kirim("E", "gagal")
            return 1
        except OSError as e:
            kirim("G", tr("Gagal membaca zip: {e}", e=e))
            kirim("E", "gagal")
            return 1
        finally:
            dev.close()
    finally:
        if tulis is not None:
            tulis.close()


# ---------- FLASH FILE IMG: worker ----------
# Dijalankan di dalam termux-usb. Baris untuk layar lewat FIFO, satu per baris:
# M mulai, T target (JSON product dan serial), S status, L baris log, R partisi dan slot aktif, G gagal, E ok/gagal.


def _penulis_fifo(jalur):
    """kirim(kode, isi) menulis satu baris ke FIFO. tutup() menutup berkasnya."""
    try:
        tulis = open(jalur, "w", encoding="utf-8", buffering=1)
    except OSError:
        tulis = None

    def kirim(kode, isi=""):
        if tulis is None:
            return
        try:
            tulis.write(f"{kode} {isi.replace(chr(10), ' ')}\n")
            tulis.flush()
        except OSError:
            pass

    def tutup():
        if tulis is not None:
            tulis.close()

    return kirim, tutup


def img_hex(teks):
    """Jawaban seperti partition-size: 0x... dibaca sebagai heksadesimal, sama seperti parseHex di Android.
    None kalau tidak terbaca."""
    s = (teks or "").strip()
    if s.startswith("0x"):
        s = s[2:]
    try:
        return int(s, 16)
    except ValueError:
        return None


def img_partisi_ada(fb, nama):
    return img_hex(fb.getvar("partition-size:" + nama)) is not None


def img_resolve_partisi(fb, base, cur, log):
    """Nama partisi tujuan, sama seperti resolvePartition di Android. Akhiran _a atau _b dipakai apa adanya.
    Partisi yang punya slot ditulis ke slot aktif cur. Partisi tanpa slot memakai nama apa adanya."""
    if base.endswith("_a") or base.endswith("_b"):
        return base
    ada_slot = cur in ("a", "b")
    punya_slot = (fb.getvar("has-slot:" + base) or "").strip().lower()
    if punya_slot == "yes":
        if ada_slot:
            return f"{base}_{cur}"
        raise FbError(tr("Slot aktif tidak terbaca dari perangkat. Flash dibatalkan."))
    if punya_slot == "no":
        log(tr("Partisi {p} tidak punya slot, nama dipakai apa adanya", p=base))
        return base
    # Perangkat tidak menjawab has-slot: periksa langsung partisi mana yang ada.
    if ada_slot and img_partisi_ada(fb, f"{base}_{cur}"):
        return f"{base}_{cur}"
    if img_partisi_ada(fb, base):
        log(tr("Partisi {p} tidak punya slot, nama dipakai apa adanya", p=base))
        return base
    if ada_slot:
        return f"{base}_{cur}"
    log(tr("Perangkat tidak punya slot A/B, nama partisi dipakai apa adanya"))
    return base


def img_pastikan_sama(dev, product, serial):
    """Perangkat harus sama dengan hasil CEK FASTBOOT. Kalau tidak, flash diblokir."""
    if not dev.product or not dev.serial:
        raise FbError(tr("Codename atau serial tidak terbaca. Flash diblokir."))
    if dev.product != product or dev.serial != serial:
        raise FbError(tr("Perangkat berbeda dari hasil CEK FASTBOOT. Flash diblokir. "
                         "Pilih CEK FASTBOOT lagi, lalu jalankan ulang."))


def baca_slot(fb):
    """Slot aktif hp: "a" atau "b", "" kalau hp tidak punya slot A/B, None kalau tidak bisa dibaca."""
    try:
        r = fb.cmd("getvar:current-slot")
    except fbusb.FbRejected:
        # Hp menolak getvar ini (jawaban FAIL), artinya hp tidak punya slot A/B.
        return ""
    except fbusb.FbError:
        return None
    if r.code != "OKAY":
        return None
    return r.text.strip()


def _img_cek(fb, kirim):
    fb.batas_perintah = fbusb.BATAS_CEK_MS
    try:
        dev = romplan.read_device(fb)
    except fbusb.FbDiam:
        kirim("G", tr("Hp tidak menjawab. Pastikan hp dalam mode fastboot, lalu pilih CEK FASTBOOT lagi."))
        kirim("E", "gagal")
        return 1
    if not dev.product or not dev.serial:
        kirim("G", tr("Codename atau serial tidak terbaca. Flash diblokir."))
        kirim("E", "gagal")
        return 1
    nama = nama_pasar.nama_untuk(dev.product)
    slot = baca_slot(fb)
    simpan_target(dev, nama, slot)
    kirim("T", json.dumps({"product": dev.product, "serial": dev.serial, "nama": nama, "slot": slot}))
    kirim("E", "ok")
    return 0


def _img_flash(fb, args, kirim):
    """Satu file ke satu partisi, sama seperti flashToPartition di Android. Mengembalikan 0 kalau berhasil."""
    base, path, product, serial = args[2], args[3], args[4], args[5]

    def log(teks):
        # Detail langkah hanya masuk usb.log. Layar hanya menampilkan hasil penting.
        fbusb.catat("img", teks)

    kirim("S", tr("Memeriksa perangkat..."))
    dev = romplan.read_device(fb)
    img_pastikan_sama(dev, product, serial)
    cur = (fb.getvar("current-slot") or "").strip()
    part = img_resolve_partisi(fb, base, cur, log)
    m = sparse.scan(path)
    keluar = m.total_blks * m.blk
    ukuran_part = img_hex(fb.getvar("partition-size:" + part))
    if ukuran_part is None:
        kirim("L", tr("Ukuran partisi {p} tidak terbaca, pengecekan ukuran dilewati", p=part))
    elif keluar > ukuran_part:
        raise FbError(tr("File ({f}) lebih besar dari partisi {p} ({s})",
                         f=human(keluar), p=part, s=human(ukuran_part)))
    else:
        log(tr("Ukuran file {f} muat di partisi {p} ({s})", f=human(keluar), p=part, s=human(ukuran_part)))
    log(tr("Tujuan: {p} (slot aktif: {s})", p=part, s=cur or tr("tidak ada")))
    total_file = max(os.path.getsize(path), 1)

    def kemajuan(terkirim):
        persen = min(100, terkirim * 100 // total_file)
        kirim("S", tr("Flash {b} ke {p} {n}%", b=base, p=part, n=persen))

    kirim("S", tr("Flash {b} ke {p} {n}%", b=base, p=part, n=0))
    romplan.flash_image(fb, path, part, dev.max_download, log, kemajuan)
    log(tr("Selesai: {p} sudah ditulis.", p=part))
    kirim("R", f"{part} {cur}")
    kirim("E", "ok")
    return 0


def _img_reboot(fb, kirim):
    fb.reboot()
    kirim("L", tr("Perintah reboot dikirim."))
    kirim("E", "ok")
    return 0


def worker_img(args):
    """Dijalankan di dalam termux-usb untuk FLASH FILE IMG: cek hp, flash satu file, atau reboot.
    Argumen: mode, jalur FIFO, lalu argumen mode (untuk flash: partisi, file, product, serial)."""
    mode, jalur = args[0], args[1]
    kirim, tutup = _penulis_fifo(jalur)
    try:
        kirim("M")
        try:
            fb = fbusb.open_fastboot()
        except FbError as e:
            kirim("G", str(e))
            kirim("E", "gagal")
            return 1
        try:
            if mode == "img-cek":
                return _img_cek(fb, kirim)
            if mode == "img-flash":
                return _img_flash(fb, args, kirim)
            return _img_reboot(fb, kirim)
        except FbError as e:
            kirim("G", str(e))
            kirim("E", "gagal")
            return 1
        except OSError as e:
            kirim("G", tr("Gagal membaca file: {e}", e=e))
            kirim("E", "gagal")
            return 1
        finally:
            fb.close()
    finally:
        tutup()


def worker_main(args):
    """Dijalankan di dalam termux-usb: membuka perangkat lalu mengerjakan satu perintah.
    rom-run dengan 5 argumen: folder, codename, serial, file log, file status (keduanya dibuat menu)."""
    if (args[:1] == ["adb-cek"] and len(args) == 2) or (args[:1] == ["adb-kirim"] and len(args) == 3):
        return worker_adb(args)
    if (args[:1] in (["img-cek"], ["img-reboot"]) and len(args) == 2) or (args[:1] == ["img-flash"] and len(args) == 6):
        return worker_img(args)
    berkas = None
    berkas_status = None
    if args[:1] in (["rom-run"], ["rom-port"]) and len(args) == 6:
        try:
            berkas = open(args[4], "a", encoding="utf-8")
        except OSError:
            berkas = None
        try:
            berkas_status = open(args[5], "a", encoding="utf-8")
        except OSError:
            berkas_status = None
    cetak = buat_pencetak(berkas)
    st = buat_penulis_status(berkas_status)
    try:
        return _jalankan_perintah(args, cetak, st)
    finally:
        for b in (berkas, berkas_status):
            if b is not None:
                b.close()


def _flash_worker(fb, args, cetak, st, port=False):
    """Pemeriksaan sebelum flash, lalu menjalankan langkah seperti Flashmate Android. Pesan Flashmate lewat
    st (file status), baris langkah lewat cetak (file log). Mengembalikan kode akhir.
    port=True: FLASH ROM PORT, tanpa pemeriksaan antirollback, file, dan CRC."""
    folder, product, serial = args[1], args[2], args[3]
    src = FileRomSource(folder)
    scripts = list_scripts(src)
    if not scripts:
        st("F " + tr("Script flash (flash_all.sh) tidak ditemukan."))
        return 1
    try:
        dev = romplan.read_device(fb)
    except FbError as e:
        st("F " + tr("GAGAL: {e}", e=e))
        return 1
    if not sama_perangkat(dev, product, serial):
        st("F " + tr("Perangkat berbeda dari hasil cek. Flash diblokir. "
                     "Pilih 1 untuk CEK FASTBOOT lagi, lalu jalankan ulang."))
        return 1
    plan = romplan.build_plan(src, scripts[0], dev, folder, port=port)
    if plan.errors:
        st("P " + tr("TIDAK BISA DIJALANKAN:"))
        for e in plan.errors:
            st("P - " + e)
        tandai_rencana_gagal()
        st("F " + tr("Rencana tidak dijalankan karena ada error di atas."))
        return 1
    for n in plan.notes:
        st("P " + n)
    for kode_st, teks in plan.crc_blok:
        st(kode_st + " " + teks)
    st("MULAI")
    kode = _jalankan_rencana(fb, src, plan, cetak, st)
    st("S %d" % kode)
    return kode


def _jalankan_rencana(fb, src, plan, cetak, st):
    """Menjalankan langkah seperti Flashmate Android (romplan.run_plan): perintah fastboot dikirim langsung
    lewat USB yang dipegang worker. Baris langkah dicetak ke log. Mengembalikan kode akhir."""
    try:
        romplan.run_plan(fb, src, plan, cetak,
                         progres=lambda a, b: st("R %d %d" % (a, b)))
    except (FbError, OSError) as e:
        st("F " + str(e))
        return 1
    return 0


def _jalankan_perintah(args, cetak, st=None):
    if st is None:
        st = buat_penulis_status(None)
    try:
        fb = fbusb.open_fastboot()
    except FbError as e:
        if args[:1] in (["rom-run"], ["rom-port"]):
            # Flash belum mulai: pesan lewat file status, supaya menu yang menampilkannya.
            st("F " + tr("GAGAL: {e}", e=e))
        else:
            cetak(tr("GAGAL: {e}", e=e))
        return 1
    try:
        if args[:1] == ["rom-info"]:
            fb.batas_perintah = fbusb.BATAS_CEK_MS
            try:
                dev = romplan.read_device(fb)
            except fbusb.FbDiam:
                # Hanya untuk cek hp: pesan "pilih 1" berlaku di sini. Saat flash, pesan biasa yang dipakai.
                cetak(pesan_hp_diam())
                return 1
            slot = baca_slot(fb)
            simpan_target(dev, nama_pasar.nama_untuk(dev.product), slot)
            return 0
        if args[:1] in (["rom-run"], ["rom-port"]) and len(args) == 6:
            return _flash_worker(fb, args, cetak, st, port=args[:1] == ["rom-port"])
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
            try:
                argumen = [arg_dari_kode(a) for a in sys.argv[2:]]
            except ValueError:
                catat_usb("worker", "argumen tidak bisa dibaca, berhenti")
                sys.exit(2)
            kode = worker_main(argumen)
            catat_usb("worker", f"selesai, kode {kode}")
            sys.exit(kode)
        pasang_bar_tombol()
        main_menu()
    except (KeyboardInterrupt, EOFError):
        print("\n" + INDENT + tr("Keluar."))
