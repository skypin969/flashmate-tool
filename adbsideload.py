"""Protokol ADB sideload di atas USB lewat pyusb (port dari AdbSideload.kt, cara biasa).

Cara biasa: blok 64 KB, satu pesan WRTE per potongan sesuai batas hp penerima, dan menunggu OKAY
setelah tiap potongan. Tidak ada autentikasi RSA, karena sideload tidak memintanya.

Perangkat didapat dari termux-usb seperti fbusb.py, jadi modul ini hanya jalan lewat flashmate.py
(mode --worker), bukan langsung. Endpoint dipakai lewat read() dan write() seperti pyusb,
supaya bisa diuji dengan perangkat palsu.
"""

import os
import re
import struct

from i18n import tr
from fbusb import CHUNK, FbError, catat
import usb.core
import usb.util

ADB_CLASS = 0xFF
ADB_SUBCLASS = 0x42
ADB_PROTOCOL = 0x01

CMD_CNXN = 0x4E584E43
CMD_OPEN = 0x4E45504F
CMD_OKAY = 0x59414B4F
CMD_CLSE = 0x45534C43
CMD_WRTE = 0x45545257
CMD_AUTH = 0x48545541

MASK = 0xFFFFFFFF
ADB_VERSION = 0x01000000
HOST_MAX = 256 * 1024
MAX_IN = 256 * 1024
MAX_WRITE = 64 * 1024
DEFAULT_PEER_MAX = 4096
LOCAL_ID = 1
HOST_BANNER = b"host::\x00"

# Ukuran blok sideload, sama dengan adb resmi (64 KB).
SIDE_BLOCK = 64 * 1024

# Batas tunggu dalam milidetik, sama dengan Fastboot.kt. Setelah blok terakhir, hp memverifikasi zip dulu
# dan bisa diam beberapa menit, jadi batas tunggu pesan selama sideload 30 menit.
READ_TIMEOUT = 10000
DATA_TIMEOUT = 60000
SIDE_WAIT_TIMEOUT = 30 * 60 * 1000

PESAN_OTORISASI = "Perangkat meminta otorisasi ADB. Sideload tidak bisa dilanjutkan."
_ANGKA_RE = re.compile(r"[+-]?[0-9]+")


class AdbError(FbError):
    """Gagal di protokol ADB atau saat transfer sideload."""


def _teks_aman(teks, batas):
    """Teks dari deskriptor USB: hanya karakter yang bisa dicetak, dipotong ke batas."""
    return "".join(ch for ch in (teks or "") if ch.isprintable()).strip()[:batas]


def codename_dari(banner):
    """Codename dari teks pesan koneksi, misalnya 'device::ro.product.device=...;...'. Kosong jika tidak terbaca."""
    bagian = banner.split("::", 1)[1] if "::" in banner else banner
    props = bagian.split(";")
    for kunci in ("ro.product.device", "ro.product.name"):
        mentah = ""
        for p in props:
            if p.startswith(kunci + "="):
                mentah = p.split("=", 1)[1]
                break
        nilai = "".join(ch for ch in mentah if ch.isalnum() or ch in "-_")[:32]
        if nilai.strip():
            return nilai
    return ""


def _bulk(arah):
    def cocok(ep):
        return (usb.util.endpoint_direction(ep.bEndpointAddress) == arah
                and usb.util.endpoint_type(ep.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK)
    return cocok


def _interface_adb(dev):
    """Interface ADB sideload: kelas 0xFF, subkelas 0x42, protokol 0x01. Konfigurasi hanya diatur kalau belum aktif."""
    try:
        cfg = dev.get_active_configuration()
    except usb.core.USBError:
        cfg = None
    if cfg is None:
        catat("adb", "set_configuration dikirim")
        try:
            dev.set_configuration()
        except usb.core.USBError:
            pass
        try:
            cfg = dev.get_active_configuration()
        except usb.core.USBError:
            return None
    for intf in cfg:
        if (intf.bInterfaceClass == ADB_CLASS and intf.bInterfaceSubClass == ADB_SUBCLASS
                and intf.bInterfaceProtocol == ADB_PROTOCOL):
            return intf
    return None


def open_adb():
    """Membuka perangkat ADB sideload dari termux-usb. Melempar AdbError jika tidak ada yang cocok."""
    if not os.environ.get("TERMUX_USB_FD"):
        raise AdbError(tr("Izin USB tidak ada. Jalankan lewat menu flashmate.py, bukan langsung."))
    try:
        devices = list(usb.core.find(find_all=True))
    except usb.core.NoBackendError as e:
        raise AdbError(tr("libusb tidak ditemukan. Pasang paket libusb (lihat README).")) from e
    if not devices:
        raise AdbError(tr("pyusb tidak melihat perangkat USB. Pastikan kabel terpasang, lalu pilih 1 lagi."))
    catat("adb", f"perangkat USB terlihat: {len(devices)}")
    for dev in devices:
        intf = _interface_adb(dev)
        if intf is not None:
            return _buka(dev, intf)
    raise AdbError(tr(
        "Ada perangkat USB, tetapi belum dalam mode ADB sideload. "
        "Di hp pilih Apply update → Apply from ADB, lalu pilih 1 lagi."
    ))


def _buka(dev, intf):
    ep_in = usb.util.find_descriptor(intf, custom_match=_bulk(usb.util.ENDPOINT_IN))
    ep_out = usb.util.find_descriptor(intf, custom_match=_bulk(usb.util.ENDPOINT_OUT))
    if ep_in is None or ep_out is None:
        raise AdbError(tr("Interface ADB tidak punya endpoint bulk."))
    num = intf.bInterfaceNumber
    try:
        if dev.is_kernel_driver_active(num):
            dev.detach_kernel_driver(num)
    except (usb.core.USBError, NotImplementedError):
        pass
    try:
        usb.util.claim_interface(dev, num)
    except usb.core.USBError as e:
        catat("adb", f"klaim interface gagal: {e}")
        raise AdbError(tr("Gagal mengklaim interface USB: {e}", e=e)) from e
    catat("adb", "klaim interface berhasil")
    return AdbDevice(ep_in, ep_out, dev, num)


class AdbDevice:
    """Satu sesi ADB sideload. Pakai close() setelah selesai."""

    def __init__(self, ep_in, ep_out, dev=None, num=None):
        self.ep_in = ep_in
        self.ep_out = ep_out
        self.dev = dev
        self.num = num
        self.peer_max = DEFAULT_PEER_MAX
        self.codename = ""
        self.connected = False
        # Pesan WRTE dari hp yang datang saat kita menunggu OKAY. Dibaca lagi lewat _pesan().
        self.antre = []

    def close(self):
        if self.dev is None:
            return
        try:
            usb.util.release_interface(self.dev, self.num)
        except usb.core.USBError:
            pass
        usb.util.dispose_resources(self.dev)

    # ----- pesan ADB: header 24 byte (perintah, arg0, arg1, panjang, checksum, magic) lalu data -----

    def _kirim_bytes(self, buf):
        for i in range(0, len(buf), CHUNK):
            potongan = buf[i:i + CHUNK]
            try:
                n = self.ep_out.write(potongan, timeout=DATA_TIMEOUT)
            except usb.core.USBError as e:
                catat("adb", f"kirim gagal: {e}")
                raise AdbError(tr("Gagal kirim ke perangkat (USB putus?).")) from e
            if n != len(potongan):
                raise AdbError(tr("Gagal kirim ke perangkat ({n} dari {m} byte). USB putus?",
                                  n=n, m=len(potongan)))

    def _tulis(self, cmd, arg0, arg1, data=b""):
        checksum = sum(data) & MASK
        header = struct.pack("<6I", cmd, arg0 & MASK, arg1 & MASK, len(data), checksum, cmd ^ MASK)
        self._kirim_bytes(header)
        if data:
            self._kirim_bytes(data)

    def _baca_pas(self, n, timeout):
        hasil = bytearray()
        while len(hasil) < n:
            try:
                potongan = bytes(self.ep_in.read(min(CHUNK, n - len(hasil)), timeout=timeout))
            except usb.core.USBError as e:
                catat("adb", f"baca gagal: {e}")
                raise AdbError(tr("Tidak ada respon dari perangkat (timeout atau USB putus).")) from e
            hasil += potongan
        return bytes(hasil)

    def _baca_pesan(self, timeout):
        header = self._baca_pas(24, timeout)
        cmd, arg0, arg1, panjang, checksum, magic = struct.unpack("<6I", header)
        if magic != (cmd ^ MASK):
            raise AdbError(tr("Pesan ADB rusak dari perangkat."))
        if panjang > MAX_IN:
            raise AdbError(tr("Panjang pesan ADB tidak valid."))
        data = self._baca_pas(panjang, timeout) if panjang else b""
        return cmd, arg0, arg1, data

    def _pesan(self, timeout):
        if self.antre:
            return self.antre.pop(0)
        return self._baca_pesan(timeout)

    def identitas_usb(self):
        """Nama produk dan serial dari deskriptor USB. Hanya membaca. Kosong kalau tidak terbaca."""
        nama = serial = ""
        try:
            if self.dev is not None and self.dev.iProduct:
                nama = usb.util.get_string(self.dev, self.dev.iProduct) or ""
            if self.dev is not None and self.dev.iSerialNumber:
                serial = usb.util.get_string(self.dev, self.dev.iSerialNumber) or ""
        except (usb.core.USBError, ValueError, AttributeError, NotImplementedError) as e:
            catat("adb", f"nama/serial USB tidak terbaca: {e}")
        return _teks_aman(nama, 40), _teks_aman(serial, 32)

    # ----- jabat tangan dan sideload -----

    def connect(self):
        """Jabat tangan awal: kirim CNXN, tunggu balasan. Mengembalikan codename dari balasan (bisa kosong)."""
        self.antre.clear()
        self._tulis(CMD_CNXN, ADB_VERSION, HOST_MAX, HOST_BANNER)
        while True:
            cmd, _arg0, arg1, data = self._pesan(READ_TIMEOUT)
            if cmd == CMD_CNXN:
                self.peer_max = arg1 if arg1 > 0 else DEFAULT_PEER_MAX
                self.codename = codename_dari(data.decode("ascii", "replace"))
                self.connected = True
                catat("adb", f"CNXN dari perangkat, codename '{self.codename}', peer_max {self.peer_max}")
                return self.codename
            if cmd == CMD_AUTH:
                raise AdbError(tr(PESAN_OTORISASI))

    def _buka_layanan(self, size):
        layanan = f"sideload-host:{size}:{SIDE_BLOCK}".encode("ascii") + b"\x00"
        self._tulis(CMD_OPEN, LOCAL_ID, 0, layanan)
        while True:
            cmd, arg0, arg1, _data = self._baca_pesan(READ_TIMEOUT)
            if cmd == CMD_OKAY and arg1 == LOCAL_ID:
                return arg0
            if cmd == CMD_CLSE:
                raise AdbError(tr(
                    "Recovery menolak sideload. Pastikan hp target di recovery dan sudah memilih Apply from ADB."
                ))

    def _tunggu_okay(self):
        while True:
            cmd, arg0, arg1, data = self._baca_pesan(DATA_TIMEOUT)
            if cmd == CMD_OKAY:
                return
            if cmd == CMD_WRTE:
                self.antre.append((cmd, arg0, arg1, data))
            elif cmd == CMD_CLSE:
                raise AdbError(tr("Perangkat menutup koneksi saat transfer."))

    def _kirim_blok(self, remote, data):
        """Satu blok dikirim per potongan sebesar batas hp penerima, dan tiap potongan menunggu OKAY."""
        potongan = min(self.peer_max, MAX_WRITE)
        off = 0
        while off < len(data):
            n = min(potongan, len(data) - off)
            self._tulis(CMD_WRTE, LOCAL_ID, remote, data[off:off + n])
            self._tunggu_okay()
            off += n

    def sideload(self, size, baca_blok, on_progress):
        """Mengirim file berukuran size byte ke recovery.
        baca_blok(offset, n) mengembalikan n byte mulai dari offset. on_progress(terkirim) dipanggil tiap blok selesai.
        Melempar AdbError jika gagal. Kalau connect belum dipanggil, fungsi ini memanggilnya sendiri."""
        if size <= 0:
            raise AdbError(tr("Ukuran zip tidak valid (file kosong)."))
        if not self.connected:
            self.connect()
        remote = self._buka_layanan(size)
        catat("adb", f"sideload dibuka, ukuran {size}")
        while True:
            cmd, _arg0, _arg1, data = self._pesan(SIDE_WAIT_TIMEOUT)
            if cmd == CMD_WRTE:
                # Setiap pesan dari hp harus dibalas OKAY
                self._tulis(CMD_OKAY, LOCAL_ID, remote)
                teks = data.decode("ascii", "replace").strip("\x00 \n\r")
                if teks == "DONEDONE":
                    self._tulis(CMD_CLSE, LOCAL_ID, remote)
                    catat("adb", "DONEDONE diterima")
                    return
                if teks == "FAILFAIL":
                    raise AdbError(tr("Recovery membatalkan sideload."))
                if not _ANGKA_RE.fullmatch(teks):
                    raise AdbError(tr("Permintaan blok tidak dikenal: {nilai}", nilai=teks))
                index = int(teks)
                offset = index * SIDE_BLOCK
                if index < 0 or offset >= size:
                    raise AdbError(tr("Perangkat meminta blok di luar ukuran file."))
                n = min(SIDE_BLOCK, size - offset)
                blok = baca_blok(offset, n)
                if len(blok) != n:
                    raise AdbError(tr("Gagal membaca zip pada blok {index}.", index=index))
                self._kirim_blok(remote, blok)
                on_progress(offset + n)
            elif cmd == CMD_CLSE:
                raise AdbError(tr("Perangkat menutup koneksi sebelum transfer selesai."))
            elif cmd == CMD_AUTH:
                raise AdbError(tr(PESAN_OTORISASI))
