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


def langkah(nomor, judul):
    print(f"\n[{nomor}] {judul}")


def ok(pesan):
    print(f"    OK: {pesan}")


def gagal(pesan):
    print(f"    GAGAL: {pesan}")


def samarkan(serial):
    """Serial hanya tampil 4 karakter terakhir, supaya aman saat disalin."""
    if not serial:
        return "-"
    return "*" * max(len(serial) - 4, 0) + serial[-4:]


def cek_worker():
    """Dijalankan di dalam termux-usb, saat izin USB sudah diberikan."""
    print("Cek di dalam termux-usb")

    langkah(1, "Izin USB (TERMUX_USB_FD)")
    if not os.environ.get("TERMUX_USB_FD"):
        gagal("TERMUX_USB_FD kosong. Jalankan skrip tanpa --worker.")
        return 1
    ok("izin USB diterima")

    langkah(2, "pyusb melihat perangkat")
    try:
        import usb.core
    except ImportError:
        gagal("pyusb belum terpasang. Jalankan: pip install pyusb")
        return 1
    try:
        semua = list(usb.core.find(find_all=True))
    except usb.core.NoBackendError:
        gagal("libusb tidak ditemukan. Pasang paket libusb.")
        return 1
    if not semua:
        gagal("pyusb tidak melihat perangkat. Cabut dan pasang ulang kabel OTG.")
        return 1
    ok(f"{len(semua)} perangkat terlihat")
    for d in semua:
        print(f"    - {d.idVendor:04x}:{d.idProduct:04x}")

    langkah(3, "Interface fastboot")
    import fbusb  # pyusb sudah dipastikan ada di langkah 2

    try:
        fb = fbusb.open_fastboot()
    except fbusb.FbError as e:
        gagal(str(e))
        return 1
    ok("interface fastboot ditemukan")

    langkah(4, "Baca data hp (hanya membaca)")
    try:
        produk = (fb.getvar("product") or "").strip()
        serial = (fb.getvar("serialno") or "").strip()
        anti = (fb.getvar("anti") or "").strip()
        crc = (fb.getvar("crc") or "").strip()
        maks = fbusb.parse_max_download(fb.getvar("max-download-size"))
    except fbusb.FbError as e:
        gagal(str(e))
        return 1
    finally:
        fb.close()
    ok("data hp terbaca")
    print(f"    Codename: {produk or '-'}")
    print(f"    Serial: {samarkan(serial)}")
    print(f"    Batas kiriman: {maks if maks else '-'} byte")
    print(f"    Antirollback: {anti or '-'}")
    print(f"    Status CRC: {'aktif' if crc == '1' else 'tidak aktif'}")
    return 0


def cek_utama():
    print("Cek koneksi USB hp dalam mode fastboot")

    langkah(1, "Termux:API (termux-usb)")
    if shutil.which("termux-usb") is None:
        gagal("termux-usb tidak ditemukan. Pasang Termux:API dan paket termux-api.")
        return 1
    ok("termux-usb ada")

    langkah(2, "pyusb")
    try:
        import usb.core  # noqa: F401
    except ImportError:
        gagal("pyusb belum terpasang. Jalankan: pip install pyusb")
        return 1
    ok("pyusb terpasang")

    langkah(3, "Perangkat USB yang terbaca Termux")
    out = subprocess.run(["termux-usb", "-l"], capture_output=True, text=True).stdout
    perangkat = list(dict.fromkeys(re.findall(r"/dev/bus/usb/[0-9/]+", out)))
    if not perangkat:
        gagal("termux-usb tidak melihat perangkat.")
        print("    Cek: hp dalam mode fastboot, kabel OTG terpasang rapat, dan kabelnya bisa transfer data.")
        return 1
    for d in perangkat:
        print(f"    - {d}")
    if len(perangkat) > 1:
        print("    Ada lebih dari satu perangkat. Yang dicek: yang pertama.")
    ok("perangkat terbaca")

    langkah(4, "Izin USB")
    print("    Layar akan minta izin USB. Pilih izinkan.")
    sys.stdout.flush()
    hasil = subprocess.run(
        ["termux-usb", "-r", "-E", "-e", f"python3 {shlex.quote(SELF)} --worker", perangkat[0]]
    )
    return hasil.returncode


if __name__ == "__main__":
    sys.exit(cek_worker() if "--worker" in sys.argv else cek_utama())
