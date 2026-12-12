#!/usr/bin/env python3
"""Cek koneksi USB ke hp dalam mode fastboot, satu langkah tiap kali.

Cara pakai di Termux:
    python3 cek_usb.py

Skrip ini hanya membaca data dari hp (getvar). Tidak mengirim perintah
yang mengubah isi hp. Hasilnya bisa disalin dan dikirim kembali.
"""

import os
import re
import shlex
import shutil
import subprocess
import sys

SELF = os.path.abspath(__file__)
sys.path.insert(0, os.path.dirname(SELF))
from i18n import tr


def langkah(nomor, judul):
    print(f"\n[{nomor}] {judul}")


def ok(pesan):
    print(f"    OK: {pesan}")


def gagal(pesan):
    print("    " + tr("GAGAL: {pesan}", pesan=pesan))


def samarkan(serial):
    """Serial hanya tampil 4 karakter terakhir, supaya aman saat disalin."""
    if not serial:
        return "-"
    return "*" * max(len(serial) - 4, 0) + serial[-4:]


def cek_worker():
    """Dijalankan di dalam termux-usb, saat izin USB sudah diberikan."""
    print(tr("Cek di dalam termux-usb"))

    langkah(1, tr("Izin USB (TERMUX_USB_FD)"))
    if not os.environ.get("TERMUX_USB_FD"):
        gagal(tr("TERMUX_USB_FD kosong. Jalankan skrip tanpa --worker."))
        return 1
    ok(tr("izin USB diterima"))

    langkah(2, tr("pyusb melihat perangkat"))
    try:
        import usb.core
    except ImportError:
        gagal(tr("pyusb belum terpasang. Jalankan: pip install pyusb"))
        return 1
    try:
        semua = list(usb.core.find(find_all=True))
    except usb.core.NoBackendError:
        gagal(tr("libusb tidak ditemukan. Pasang paket libusb."))
        return 1
    if not semua:
        gagal(tr("pyusb tidak melihat perangkat. Cabut dan pasang ulang kabel OTG."))
        return 1
    ok(tr("{n} perangkat terlihat", n=len(semua)))
    for d in semua:
        print(f"    - {d.idVendor:04x}:{d.idProduct:04x}")

    langkah(3, tr("Interface fastboot"))
    import fbusb  # pyusb sudah dipastikan ada di langkah 2

    try:
        fb = fbusb.open_fastboot()
    except fbusb.FbError as e:
        gagal(str(e))
        return 1
    ok(tr("interface fastboot ditemukan"))

    langkah(4, tr("Baca data hp (hanya membaca)"))
    try:
        produk = (fb.getvar("product") or "").strip()
        serial = (fb.getvar("serialno") or "").strip()
        anti = (fb.getvar("anti") or "").strip()
        crc = (fb.getvar("crc") or "").strip()
        maks = fbusb.parse_max_download(fb.getvar("max-download-size"))
        nama = fbusb.nama_usb(fb.dev)
    except fbusb.FbError as e:
        gagal(str(e))
        return 1
    finally:
        fb.close()
    ok(tr("data hp terbaca"))
    print("    " + tr("Codename: {kode}", kode=produk or "-"))
    print("    " + tr("Serial: {serial}", serial=samarkan(serial)))
    print("    " + tr("Batas kiriman: {batas} byte", batas=maks if maks else "-"))
    print("    " + tr("Antirollback: {anti}", anti=anti or "-"))
    print("    " + tr("Status CRC: {status}", status=tr("aktif") if crc == "1" else tr("tidak aktif")))
    print("    " + tr("Nama produk USB: {nama}", nama=nama or tr("tidak terbaca")))
    return 0


def cek_utama():
    print(tr("Cek koneksi USB hp dalam mode fastboot"))

    langkah(1, "Termux:API (termux-usb)")
    if shutil.which("termux-usb") is None:
        gagal(tr("termux-usb tidak ditemukan. Pasang Termux:API dan paket termux-api."))
        return 1
    ok(tr("termux-usb ada"))

    langkah(2, "pyusb")
    try:
        import usb.core  # noqa: F401
    except ImportError:
        gagal(tr("pyusb belum terpasang. Jalankan: pip install pyusb"))
        return 1
    ok(tr("pyusb terpasang"))

    langkah(3, tr("Perangkat USB yang terbaca Termux"))
    out = subprocess.run(["termux-usb", "-l"], capture_output=True, text=True).stdout
    perangkat = list(dict.fromkeys(re.findall(r"/dev/bus/usb/[0-9/]+", out)))
    if not perangkat:
        gagal(tr("termux-usb tidak melihat perangkat."))
        print("    " + tr("Cek: hp dalam mode fastboot, kabel OTG terpasang rapat, dan kabelnya bisa transfer data."))
        return 1
    for d in perangkat:
        print(f"    - {d}")
    if len(perangkat) > 1:
        # Tidak memilih sendiri: cek berhenti dan meminta hanya hp yang tersambung
        gagal(tr("Ada lebih dari satu perangkat USB terhubung. Cabut yang lain, sisakan hp, lalu jalankan cek ini lagi."))
        return 1
    ok(tr("perangkat terbaca"))

    langkah(4, tr("Izin USB"))
    print("    " + tr("Layar akan minta izin USB. Pilih izinkan."))
    sys.stdout.flush()
    hasil = subprocess.run(
        ["termux-usb", "-r", "-E", "-e", f"python3 {shlex.quote(SELF)} --worker", perangkat[0]]
    )
    return hasil.returncode


if __name__ == "__main__":
    sys.exit(cek_worker() if "--worker" in sys.argv else cek_utama())
