"""Tes kecil: membuka perangkat fastboot dari Termux, lalu membaca info dengan getvar.

Tes ini hanya membaca. Tidak ada perintah flash, erase, atau reboot di sini.
Cara menjalankannya ada di README.md.
"""

import os
import sys

import usb.core
import usb.util

# Penanda standar interface fastboot: kelas 0xFF, subkelas 0x42, protokol 0x03.
KELAS_FASTBOOT = 0xFF
SUBKELAS_FASTBOOT = 0x42
PROTOKOL_FASTBOOT = 0x03

TIMEOUT_MS = 3000


def cari_interface_fastboot():
    """Cari perangkat dan interface fastboot. Mengembalikan (perangkat, interface), atau (None, None)."""
    for perangkat in usb.core.find(find_all=True):
        for konfigurasi in perangkat:
            for interface in konfigurasi:
                penanda = (
                    interface.bInterfaceClass,
                    interface.bInterfaceSubClass,
                    interface.bInterfaceProtocol,
                )
                if penanda == (KELAS_FASTBOOT, SUBKELAS_FASTBOOT, PROTOKOL_FASTBOOT):
                    return perangkat, interface
    return None, None


def buka_interface(perangkat, interface):
    """Siapkan interface dan kembalikan endpoint keluar (kirim) dan masuk (terima)."""
    try:
        perangkat.set_configuration()
    except usb.core.USBError:
        # Perangkat sudah dikonfigurasi sebelumnya, jadi tidak perlu diatur lagi.
        pass

    usb.util.claim_interface(perangkat, interface.bInterfaceNumber)

    ep_keluar = usb.util.find_descriptor(
        interface,
        custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress)
        == usb.util.ENDPOINT_OUT,
    )
    ep_masuk = usb.util.find_descriptor(
        interface,
        custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress)
        == usb.util.ENDPOINT_IN,
    )
    if ep_keluar is None or ep_masuk is None:
        raise RuntimeError("Endpoint fastboot tidak ditemukan.")
    return ep_keluar, ep_masuk


def kirim_perintah(ep_keluar, ep_masuk, perintah):
    """Kirim satu perintah fastboot, lalu baca balasannya.

    Balasan fastboot diawali empat huruf: OKAY, FAIL, DATA, atau INFO.
    INFO hanya pesan tambahan, jadi dibaca dan dilewati.
    """
    ep_keluar.write(perintah.encode("ascii"), TIMEOUT_MS)
    while True:
        paket = bytes(ep_masuk.read(ep_masuk.wMaxPacketSize, TIMEOUT_MS))
        teks = paket.decode("ascii", errors="replace")
        kode, isi = teks[:4], teks[4:]
        if kode == "INFO":
            print("  info:", isi)
            continue
        return kode, isi


def main():
    print("TERMUX_USB_FD =", os.environ.get("TERMUX_USB_FD", "(kosong, jalankan lewat termux-usb)"))

    perangkat, interface = cari_interface_fastboot()
    if perangkat is None:
        print("Perangkat fastboot tidak ditemukan.")
        print("Pastikan hp target masuk mode fastboot, kabel OTG terpasang, dan izin USB sudah diberikan.")
        return 1

    ep_keluar, ep_masuk = buka_interface(perangkat, interface)
    try:
        for perintah in ("getvar:product", "getvar:serialno"):
            kode, isi = kirim_perintah(ep_keluar, ep_masuk, perintah)
            print(f"{perintah} -> {kode}: {isi}")
    finally:
        usb.util.release_interface(perangkat, interface.bInterfaceNumber)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except usb.core.USBError as galat:
        print("Error USB:", galat)
        sys.exit(1)
