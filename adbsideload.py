"""Protokol ADB sideload di atas USB lewat pyusb (port dari AdbSideload.kt, cara biasa).

Jalur cepat: blok 256 KB (kalau hp menolak, ulang dengan 64 KB). Satu pesan WRTE per potongan sesuai batas hp penerima, dan menunggu OKAY
setelah tiap potongan. Tidak ada autentikasi RSA, karena sideload tidak memintanya.

Perangkat didapat dari termux-usb seperti fbusb.py, jadi modul ini hanya jalan lewat flashmate.py
(mode --worker), bukan langsung. Endpoint dipakai lewat read() dan write() seperti pyusb,
supaya bisa diuji dengan perangkat palsu.
"""

import ctypes
import os
import re
import struct
import time
from concurrent.futures import ThreadPoolExecutor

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

# Ukuran blok sideload, sama dengan adb resmi (64 KB). Dipakai kalau hp menolak blok besar.
SIDE_BLOCK = 64 * 1024
# Jalur cepat Termux: blok 256 KB. Lebih sedikit permintaan bolak-balik per MB daripada 64 KB.
SIDE_BLOCK_CEPAT = 256 * 1024
# Blok 1 MB dicoba dulu (lebih sedikit permintaan lagi). Kalau hp menolak, dicoba 256 KB, lalu 64 KB.
SIDE_BLOCK_1MB = 1024 * 1024
SIDE_BLOK_COBA = (SIDE_BLOCK_1MB, SIDE_BLOCK_CEPAT, SIDE_BLOCK)
# Potongan USB untuk data sideload: 16 KB per panggilan tulis, sama dengan Android. Kalau USB menolak, turun ke CHUNK.
ADB_USB_CHUNK = 16 * 1024
# Jalur async: batas jumlah transfer bulk keluar yang berjalan sekaligus, sama dengan Android. Satu pesan 256 KB
# jadi sekitar 17 potongan, sehingga yang berjalan sekaligus biasanya sekitar 17. Nilai status "belum selesai" juga di sini.
LIBUSB_TRANSFER_BULK = 2
ASYNC_DEPTH = 64
ASYNC_BELUM = 99
ASYNC_SELESAI_OK = 0

# Batas tunggu dalam milidetik, sama dengan Fastboot.kt. Setelah blok terakhir, hp memverifikasi zip dulu
# dan bisa diam beberapa menit, jadi batas tunggu pesan selama sideload 30 menit.
READ_TIMEOUT = 10000
DATA_TIMEOUT = 60000
SIDE_WAIT_TIMEOUT = 30 * 60 * 1000

PESAN_OTORISASI = "Perangkat meminta otorisasi ADB. Sideload tidak bisa dilanjutkan."
_ANGKA_RE = re.compile(r"[+-]?[0-9]+")


class AdbError(FbError):
    """Gagal di protokol ADB atau saat transfer sideload."""


class AdbTolak(AdbError):
    """Hp (recovery) menolak membuka sideload dengan ukuran blok yang diminta."""


class ErrorUsbTulis(AdbError):
    """Gagal menulis ke USB lewat jalur async. Sideload diulang sekali dari awal dengan jalur biasa."""


class OpsLibusb:
    """Pembungkus tipis pustaka libusb (dari pyusb) untuk transfer bulk keluar yang asinkron.
    Dibuat hanya kalau pyusb memakai libusb dan fungsi yang dibutuhkan ada. Kalau tidak, error dilempar
    dan sideload memakai jalur biasa."""

    def __init__(self, dev):
        import usb.backend.libusb1 as lb
        lib = lb._lib
        if lib is None or not isinstance(dev._ctx.backend, lb._LibUSB):
            raise AdbError(tr("pustaka libusb tidak siap"))
        for nama in ("libusb_alloc_transfer", "libusb_free_transfer", "libusb_submit_transfer",
                     "libusb_handle_events", "libusb_cancel_transfer"):
            if not hasattr(lib, nama):
                raise AdbError(tr("fungsi {nama} tidak ada", nama=nama))
        self.lib = lib
        self.handle = dev._ctx.managed_open().handle.value
        if not self.handle:
            raise AdbError(tr("handle perangkat kosong"))

    def alloc(self):
        t = self.lib.libusb_alloc_transfer(0)
        if not t:
            raise AdbError(tr("alokasi transfer gagal"))
        return t

    def isi(self, t, ep, data, timeout_ms):
        """Mengisi transfer. Buffer data disalin dan dikembalikan; pemanggil harus menyimpannya sampai transfer selesai."""
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        s = t.contents
        s.dev_handle = self.handle
        s.flags = 0
        s.endpoint = ep
        s.type = LIBUSB_TRANSFER_BULK
        s.timeout = timeout_ms
        s.status = ASYNC_BELUM
        s.actual_length = 0
        s.length = len(data)
        # callback tidak diisi: libusb_alloc_transfer sudah mengosongkan struktur (NULL), dan status tetap dibaca manual.
        s.num_iso_packets = 0
        s.buffer = ctypes.addressof(buf)
        return buf

    def kirim(self, t):
        return self.lib.libusb_submit_transfer(t)

    def acara(self):
        return self.lib.libusb_handle_events(None)

    def status(self, t):
        s = t.contents
        return int(s.status), int(s.actual_length)

    def batal(self, t):
        self.lib.libusb_cancel_transfer(t)

    def bebaskan(self, t):
        self.lib.libusb_free_transfer(t)


class PenulisAsync:
    """Mengirim data ke endpoint bulk keluar dalam beberapa potongan sekaligus (sampai ASYNC_DEPTH).
    Potongan selesai dibaca urut dari depan. Kalau ada yang gagal, sisa transfer dibatalkan dan
    ErrorUsbTulis dilempar. total menghitung byte yang benar-benar sampai, untuk catatan."""

    def __init__(self, ops, ep, potong=ADB_USB_CHUNK, kedalaman=ASYNC_DEPTH, batas_ms=DATA_TIMEOUT):
        self.ops = ops
        self.ep = ep
        self.potong = potong
        self.kedalaman = kedalaman
        self.batas_ms = batas_ms
        self.total = 0
        # Transfer yang masih berjalan setelah batal dan tidak selesai ditunggu. Buffer-nya tetap disimpan
        # supaya libusb tidak menulis ke memori yang sudah dilepas Python. Hanya terjadi saat gagal.
        self.yatim = []

    def kirim(self, data):
        antrean = []   # (transfer, buffer, panjang), urut kirim
        i = 0
        try:
            while i < len(data) or antrean:
                while i < len(data) and len(antrean) < self.kedalaman:
                    n = min(self.potong, len(data) - i)
                    t = self.ops.alloc()
                    buf = self.ops.isi(t, self.ep, data[i:i + n], self.batas_ms)
                    if self.ops.kirim(t) != 0:
                        self.ops.bebaskan(t)
                        raise ErrorUsbTulis(tr("Gagal kirim ke perangkat (USB putus?)."))
                    antrean.append((t, buf, n))
                    i += n
                if self.ops.acara() != 0:
                    raise ErrorUsbTulis(tr("Gagal kirim ke perangkat (USB putus?)."))
                while antrean:
                    t, _buf, n = antrean[0]
                    status, aktual = self.ops.status(t)
                    if status == ASYNC_BELUM:
                        break
                    antrean.pop(0)
                    self.ops.bebaskan(t)
                    if status != ASYNC_SELESAI_OK or aktual != n:
                        self.total += aktual
                        catat("adb", f"transfer async gagal: status {status}, {aktual} dari {n} byte")
                        raise ErrorUsbTulis(tr("Gagal kirim ke perangkat (USB putus?)."))
                    self.total += n
        except ErrorUsbTulis:
            self._bersihkan(antrean)
            raise
        except BaseException:
            self._bersihkan(antrean)
            raise

    def _bersihkan(self, antrean):
        """Transfer yang masih berjalan dibatalkan lalu ditunggu. Yang sudah selesai dibebaskan; yang belum,
        disimpan di self.yatim. Byte dari transfer yang sempat sampai ikut dihitung di total."""
        if not antrean:
            return
        for t, _buf, _n in antrean:
            if self.ops.status(t)[0] == ASYNC_BELUM:
                self.ops.batal(t)
        for _ in range(200):
            if all(self.ops.status(t)[0] != ASYNC_BELUM for t, _buf, _n in antrean):
                break
            if self.ops.acara() != 0:
                break
        for t, buf, _n in antrean:
            status, aktual = self.ops.status(t)
            self.total += aktual
            if status == ASYNC_BELUM:
                self.yatim.append((t, buf))
            else:
                self.ops.bebaskan(t)
        antrean.clear()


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


def _waktu_kosong():
    """Waktu per tahap kirim sideload (detik) dan jumlah blok. Dicatat ke usb.log saat sideload selesai atau gagal."""
    return {"permintaan": 0.0, "tulis": 0.0, "okay": 0.0, "baca": 0.0, "blok": 0}


def _teks_waktu(w):
    return (f"waktu kirim: blok {w['blok']}, tunggu permintaan {w['permintaan']:.1f} s, "
            f"tulis USB {w['tulis']:.1f} s, tunggu OKAY {w['okay']:.1f} s, baca file {w['baca']:.1f} s")


def _ambil_blok(berikut, baca_blok, offset, n):
    """Mengambil blok untuk offset tertentu. Kalau blok itu sudah dibaca di latar belakang, hasilnya dipakai.
    Kalau tidak, semua pembacaan latar belakang ditunggu dulu (supaya file tidak dibaca dua kali bersamaan),
    lalu blok dibaca langsung."""
    if offset in berikut:
        return berikut.pop(offset).result()
    for fut in berikut.values():
        try:
            fut.result()
        except Exception:  # noqa: BLE001 - hasilnya dibuang, pembacaan langsung di bawah yang dipakai
            pass
    berikut.clear()
    return baca_blok(offset, n)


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
        # Ukuran satu panggilan tulis USB untuk data. Dinaikkan saat sideload, turun ke CHUNK kalau USB menolak.
        self.potong_data = CHUNK
        # Penulis async untuk data WRTE. None = jalur biasa.
        self.penulis = None
        # Waktu per tahap untuk usb.log. Diatur ulang setiap sideload dimulai.
        self.waktu = _waktu_kosong()

    def close(self):
        if self.dev is None:
            return
        try:
            usb.util.release_interface(self.dev, self.num)
        except usb.core.USBError:
            pass
        usb.util.dispose_resources(self.dev)

    # ----- pesan ADB: header 24 byte (perintah, arg0, arg1, panjang, checksum, magic) lalu data -----

    def _tulis_usb(self, potongan):
        try:
            n = self.ep_out.write(potongan, timeout=DATA_TIMEOUT)
        except usb.core.USBError as e:
            catat("adb", f"kirim gagal: {e}")
            raise ErrorUsbTulis(tr("Gagal kirim ke perangkat (USB putus?).")) from e
        if n != len(potongan):
            raise ErrorUsbTulis(tr("Gagal kirim ke perangkat ({n} dari {m} byte). USB putus?",
                                   n=n, m=len(potongan)))

    def _kirim_bytes(self, buf):
        i = 0
        while i < len(buf):
            potongan = buf[i:i + self.potong_data]
            try:
                self._tulis_usb(potongan)
            except AdbError as e:
                # Potongan besar ditolak USB (bukan timeout): turun ke CHUNK dan coba lagi dari posisi ini.
                penyebab = e.__cause__
                if (self.potong_data <= CHUNK or not isinstance(penyebab, usb.core.USBError)
                        or isinstance(penyebab, usb.core.USBTimeoutError)):
                    raise
                catat("adb", f"potongan {self.potong_data} ditolak USB, pakai {CHUNK}")
                self.potong_data = CHUNK
                continue
            i += len(potongan)

    def _tulis(self, cmd, arg0, arg1, data=b""):
        checksum = sum(data) & MASK
        header = struct.pack("<6I", cmd, arg0 & MASK, arg1 & MASK, len(data), checksum, cmd ^ MASK)
        if self.penulis is not None and cmd == CMD_WRTE:
            # Jalur async: header dan data dikirim sebagai satu aliran lewat beberapa transfer sekaligus.
            self.penulis.kirim(header + data)
            return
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

    def _buka_layanan(self, size, blok=SIDE_BLOCK):
        layanan = f"sideload-host:{size}:{blok}".encode("ascii") + b"\x00"
        self._tulis(CMD_OPEN, LOCAL_ID, 0, layanan)
        while True:
            cmd, arg0, arg1, _data = self._baca_pesan(READ_TIMEOUT)
            if cmd == CMD_OKAY and arg1 == LOCAL_ID:
                return arg0
            if cmd == CMD_CLSE:
                raise AdbTolak(tr(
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

    def _kirim_blok(self, remote, data, max_write=MAX_WRITE):
        """Satu blok dikirim per potongan sebesar batas hp penerima, dan tiap potongan menunggu OKAY."""
        potongan = min(self.peer_max, max_write)
        off = 0
        while off < len(data):
            n = min(potongan, len(data) - off)
            t_tulis = time.monotonic()
            self._tulis(CMD_WRTE, LOCAL_ID, remote, data[off:off + n])
            t_okay = time.monotonic()
            self._tunggu_okay()
            t_habis = time.monotonic()
            self.waktu["tulis"] += t_okay - t_tulis
            self.waktu["okay"] += t_habis - t_okay
            off += n

    def _buat_penulis(self):
        """Jalur async kalau bisa dibuat. Kalau tidak, None dan sideload memakai jalur biasa."""
        try:
            return PenulisAsync(OpsLibusb(self.dev), self.ep_out.bEndpointAddress)
        except Exception as e:  # noqa: BLE001 - apa pun alasannya, jalur biasa tetap dipakai
            catat("adb", f"jalur async tidak dipakai: {e}")
            return None

    def sideload(self, size, baca_blok, on_progress, on_semua_terkirim=None):
        """Mengirim file berukuran size byte ke recovery.
        baca_blok(offset, n) mengembalikan n byte mulai dari offset. on_progress(terkirim) dipanggil tiap blok selesai.
        on_semua_terkirim() dipanggil sekali saat semua blok unik sudah terkirim (sebelum hp memeriksa zip).
        Kalau jalur async gagal menulis ke USB, sideload diulang sekali dari awal dengan jalur biasa (yang sudah
        dipakai sebelum async ada). Melempar AdbError jika gagal. Kalau connect belum dipanggil, fungsi ini memanggilnya."""
        if size <= 0:
            raise AdbError(tr("Ukuran zip tidak valid (file kosong)."))
        if not self.connected:
            self.connect()
        penulis = self._buat_penulis()
        if penulis is None:
            return self._sideload_sekali(size, baca_blok, on_progress, None, on_semua_terkirim)
        try:
            return self._sideload_sekali(size, baca_blok, on_progress, penulis, on_semua_terkirim)
        except ErrorUsbTulis as e:
            catat("adb", f"jalur async gagal, diulang dengan jalur biasa: {e}")
            self.connect()
            return self._sideload_sekali(size, baca_blok, on_progress, None, on_semua_terkirim)

    def _sideload_sekali(self, size, baca_blok, on_progress, penulis, on_semua_terkirim=None):
        self.penulis = penulis
        self.waktu = _waktu_kosong()
        pengambil = ThreadPoolExecutor(max_workers=1)
        berikut = {}   # offset -> Future: blok berikutnya yang sudah dibaca di latar belakang
        try:
            # Ukuran blok dicoba dari yang terbesar. Kalau hp menolak, koneksi dibuka ulang dengan ukuran berikutnya.
            for i, blok in enumerate(SIDE_BLOK_COBA):
                try:
                    remote = self._buka_layanan(size, blok)
                    break
                except AdbTolak:
                    if i == len(SIDE_BLOK_COBA) - 1:
                        raise
                    catat("adb", f"blok {blok} ditolak, coba {SIDE_BLOK_COBA[i + 1]}")
                    self.connect()
            jumlah_blok = -(-size // blok)   # pembulatan ke atas: jumlah blok yang harus terkirim
            sudah_terkirim = set()           # nomor blok yang sudah terkirim, tanpa hitung ulang
            catat("adb", f"sideload dibuka, ukuran {size}, blok {blok}, jumlah blok {jumlah_blok}, async {penulis is not None}")
            self.potong_data = ADB_USB_CHUNK
            while True:
                t_minta = time.monotonic()
                cmd, _arg0, _arg1, data = self._pesan(SIDE_WAIT_TIMEOUT)
                self.waktu["permintaan"] += time.monotonic() - t_minta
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
                    offset = index * blok
                    if index < 0 or offset >= size:
                        raise AdbError(tr("Perangkat meminta blok di luar ukuran file."))
                    n = min(blok, size - offset)
                    t_baca = time.monotonic()
                    isi = _ambil_blok(berikut, baca_blok, offset, n)
                    self.waktu["baca"] += time.monotonic() - t_baca
                    if len(isi) != n:
                        raise AdbError(tr("Gagal membaca zip pada blok {index}.", index=index))
                    # Blok berikutnya dibaca di latar belakang selagi blok ini dikirim, sama dengan Android.
                    berikut_off = offset + n
                    if berikut_off < size:
                        berikut = {berikut_off: pengambil.submit(baca_blok, berikut_off, min(blok, size - berikut_off))}
                    self._kirim_blok(remote, isi, max_write=blok)
                    self.waktu["blok"] += 1
                    # Log HP pernah menunjukkan blok terakhir (akhir zip) diminta lebih dulu, jadi yang dihitung
                    # adalah jumlah blok unik yang sudah terkirim, bukan blok terakhir yang pertama kali diminta.
                    sudah_terkirim.add(index)
                    if len(sudah_terkirim) == jumlah_blok:
                        catat("adb", "semua blok terkirim, menunggu hp memeriksa zip")
                        if on_semua_terkirim is not None:
                            on_semua_terkirim()
                    on_progress(offset + n)
                elif cmd == CMD_CLSE:
                    raise AdbError(tr("Perangkat menutup koneksi sebelum transfer selesai."))
                elif cmd == CMD_AUTH:
                    raise AdbError(tr(PESAN_OTORISASI))
        finally:
            self.penulis = None
            pengambil.shutdown(wait=True)
            catat("adb", _teks_waktu(self.waktu))
