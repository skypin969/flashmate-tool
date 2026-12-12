"""Protokol fastboot di atas USB lewat pyusb (port dari Fastboot.kt).

Perangkat didapat dari termux-usb: Termux memberi file descriptor lewat
TERMUX_USB_FD. Karena itu modul ini hanya jalan lewat flashmate.py
(mode --worker), bukan langsung.
"""

import os
import re
import time

from i18n import tr
import usb.core
import usb.util

CHUNK = 16384
READ_TIMEOUT = 10000
DATA_TIMEOUT = 60000
ERASE_TIMEOUT = 120000
FLASH_TIMEOUT = 600000

FASTBOOT_CLASS = 0xFF
FASTBOOT_PROTOCOL = 0x03
# Batas tunggu per perintah saat cek hp (ms). Bootloader biasanya menjawab getvar dalam waktu singkat.
BATAS_CEK_MS = 3000
# Catatan langkah USB untuk diagnosis. Ditambah terus, tidak dihapus.
USB_LOG = os.path.join(os.path.expanduser("~"), ".config", "flashmate-tool", "usb.log")


def catat(langkah, pesan):
    """Mencatat satu langkah ke usb.log. Kalau file tidak bisa ditulis, diabaikan."""
    try:
        os.makedirs(os.path.dirname(USB_LOG), exist_ok=True)
        waktu = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(USB_LOG, "a", encoding="utf-8") as f:
            f.write(f"{waktu} | {langkah:<6} | {pesan}\n")
    except OSError:
        pass


def posisi_log():
    """Ukuran usb.log sekarang. Dipakai untuk melihat apa yang ditulis sejak titik ini."""
    try:
        return os.path.getsize(USB_LOG)
    except OSError:
        return 0


def worker_mulai_sejak(posisi):
    """True kalau sejak posisi itu worker sudah tercatat mulai, yaitu program kita sempat jalan."""
    try:
        with open(USB_LOG, "rb") as f:
            f.seek(posisi)
            return "worker | mulai" in f.read().decode("utf-8", "replace")
    except OSError:
        return False


class FbError(Exception):
    """Gagal berkomunikasi dengan perangkat."""


class FbRejected(FbError):
    """Perangkat menolak perintah (jawaban FAIL)."""


class FbDiam(FbError):
    """Hp tidak membalas dalam batas waktu. Bootloader masih terhubung, tetapi diam."""


class FbResp:
    def __init__(self, code, text="", data_size=0):
        self.code = code
        self.text = text
        self.data_size = data_size


def _bulk(direction):
    def match(ep):
        return (usb.util.endpoint_direction(ep.bEndpointAddress) == direction
                and usb.util.endpoint_type(ep.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK)
    return match


def _fastboot_interface(dev):
    # set_configuration hanya dikirim kalau perangkat belum punya konfigurasi aktif. Diduga, mengirimnya
    # lagi saat dibuka ulang membuat bootloader berhenti membalas.
    try:
        cfg = dev.get_active_configuration()
    except usb.core.USBError:
        cfg = None
    if cfg is None:
        catat("fb", "set_configuration dikirim")
        try:
            dev.set_configuration()
        except usb.core.USBError:
            pass
        try:
            cfg = dev.get_active_configuration()
        except usb.core.USBError:
            return None
    else:
        catat("fb", "konfigurasi sudah aktif, set_configuration tidak dikirim")
    for intf in cfg:
        if intf.bInterfaceClass == FASTBOOT_CLASS and intf.bInterfaceProtocol == FASTBOOT_PROTOCOL:
            return intf
    return None


def open_fastboot():
    if not os.environ.get("TERMUX_USB_FD"):
        raise FbError(tr("Izin USB tidak ada. Jalankan lewat menu flashmate.py, bukan langsung."))
    try:
        devices = list(usb.core.find(find_all=True))
    except usb.core.NoBackendError as e:
        raise FbError(tr("libusb tidak ditemukan. Pasang paket libusb (lihat README).")) from e
    if not devices:
        raise FbError(tr("pyusb tidak melihat perangkat USB. Cabut dan pasang ulang kabel OTG, lalu coba lagi."))
    catat("fb", f"perangkat USB terlihat: {len(devices)}")
    for dev in devices:
        intf = _fastboot_interface(dev)
        if intf is not None:
            return Fastboot(dev, intf)
    raise FbError(tr("Ada perangkat USB, tetapi bukan mode fastboot. Pastikan hp sudah masuk mode fastboot."))


def nama_usb(dev):
    """Nama produk dari deskriptor USB (iProduct). Kosong kalau hp tidak mengirim nama atau tidak bisa dibaca.
    Hanya membaca; tidak mengirim perintah yang mengubah hp."""
    try:
        if not dev.iProduct:
            return ""
        teks = usb.util.get_string(dev, dev.iProduct) or ""
    except Exception as e:  # noqa: BLE001 - nama hanya tampilan; kegagalan membacanya tidak boleh menghentikan cek
        catat("fb", f"nama produk USB tidak terbaca: {e}")
        return ""
    return "".join(ch for ch in teks if ch.isprintable()).strip()[:40]


class Fastboot:
    """Satu sesi koneksi fastboot. Pakai close() setelah selesai."""

    def __init__(self, dev, intf):
        self.dev = dev
        self.num = intf.bInterfaceNumber
        self.batas_perintah = READ_TIMEOUT
        self.info = []  # baris INFO dari perintah terakhir (dipakai getvar:all)
        self.ep_in = usb.util.find_descriptor(intf, custom_match=_bulk(usb.util.ENDPOINT_IN))
        self.ep_out = usb.util.find_descriptor(intf, custom_match=_bulk(usb.util.ENDPOINT_OUT))
        if self.ep_in is None or self.ep_out is None:
            raise FbError(tr("Interface fastboot tidak punya endpoint bulk."))
        try:
            if dev.is_kernel_driver_active(self.num):
                dev.detach_kernel_driver(self.num)
        except (usb.core.USBError, NotImplementedError):
            pass
        try:
            usb.util.claim_interface(dev, self.num)
        except usb.core.USBError as e:
            catat("fb", f"klaim interface gagal: {e}")
            raise FbError(tr("Gagal mengklaim interface USB: {e}", e=e)) from e
        catat("fb", "klaim interface berhasil")

    def close(self):
        try:
            usb.util.release_interface(self.dev, self.num)
        except usb.core.USBError:
            pass
        usb.util.dispose_resources(self.dev)

    def _write(self, text):
        data = text.encode("ascii")
        if len(data) > 64:
            raise FbError(tr("Perintah terlalu panjang."))
        try:
            self.ep_out.write(data, timeout=READ_TIMEOUT)
        except usb.core.USBTimeoutError as e:
            raise FbDiam(tr("Hp tidak menjawab perintah fastboot.")) from e
        except usb.core.USBError as e:
            raise FbError(tr("Gagal kirim perintah ke perangkat (USB putus?).")) from e

    def _read_resp(self, timeout):
        while True:
            try:
                raw = bytes(self.ep_in.read(64, timeout=timeout))
            except usb.core.USBTimeoutError as e:
                catat("fb", f"tidak dijawab dalam {timeout} ms")
                raise FbDiam(tr("Hp tidak menjawab perintah fastboot.")) from e
            except usb.core.USBError as e:
                raise FbError(tr("Tidak ada respon dari perangkat (timeout atau USB putus).")) from e
            s = raw.decode("ascii", "replace")
            if s.startswith("INFO"):
                self.info.append(s[4:].strip())
                continue
            if s.startswith("OKAY"):
                return FbResp("OKAY", s[4:])
            if s.startswith("FAIL"):
                raise FbRejected(s[4:].strip() or "FAIL")
            if s.startswith("DATA"):
                try:
                    size = int(s[4:12], 16)
                except ValueError as e:
                    raise FbError(tr("Respon DATA tidak valid.")) from e
                return FbResp("DATA", "", size)
            raise FbError(tr("Respon tidak dikenal: {s}", s=s))

    def cmd(self, text, timeout=None):
        if timeout is None:
            timeout = self.batas_perintah
        self.info = []
        catat("fb", f"kirim {text}")
        self._write(text)
        r = self._read_resp(timeout)
        catat("fb", f"jawab {r.code}")
        return r

    def getvar(self, name):
        """Nilai getvar, atau None jika gagal atau tidak didukung."""
        try:
            r = self.cmd(f"getvar:{name}")
        except FbError:
            return None
        return r.text.strip() if r.code == "OKAY" else None

    def erase(self, part):
        self.cmd(f"erase:{part}", ERASE_TIMEOUT)

    def flash(self, part):
        self.cmd(f"flash:{part}", FLASH_TIMEOUT)

    def set_active(self, slot):
        self.cmd(f"set_active:{slot}")

    def oem(self, text):
        self.cmd(f"oem {text}")

    def reboot(self):
        """Bootloader sering memutus USB sebelum membalas, jadi hanya FAIL yang dianggap error."""
        self._write("reboot")
        try:
            raw = bytes(self.ep_in.read(64, timeout=READ_TIMEOUT))
        except usb.core.USBError:
            return
        s = raw.decode("ascii", "replace")
        if s.startswith("FAIL"):
            raise FbError(s[4:].strip() or "FAIL")

    def download(self, size, stream, on_progress=None):
        """Kirim [size] byte dari [stream] dengan perintah download."""
        r = self.cmd(f"download:{size:08x}", DATA_TIMEOUT)
        if r.code != "DATA":
            raise FbError(tr("Bootloader tidak siap menerima data."))
        if r.data_size != size:
            raise FbError(tr("Ukuran data tidak cocok (bootloader {bootloader}, kirim {kirim}).", bootloader=r.data_size, kirim=size))
        sent = 0
        while sent < size:
            want = min(CHUNK, size - sent)
            buf = stream.read(want)
            if len(buf) != want:
                raise FbError(tr("Data sumber habis lebih cepat dari ukurannya."))
            try:
                n = self.ep_out.write(buf, timeout=DATA_TIMEOUT)
            except usb.core.USBError as e:
                raise FbError(tr("Gagal kirim data ke perangkat (USB putus?).")) from e
            if n != want:
                raise FbError(tr("Gagal kirim data ke perangkat ({n} dari {want} byte).", n=n, want=want))
            sent += want
            if on_progress:
                on_progress(sent)
        self._read_resp(DATA_TIMEOUT)


_MAX_DL_RE = re.compile(r"0[xX][0-9a-fA-F]{1,16}")


def parse_max_download(raw):
    """Mengubah jawaban max-download-size jadi byte. Hanya format 0x... yang diterima."""
    s = (raw or "").strip()
    if not _MAX_DL_RE.fullmatch(s):
        return None
    v = int(s[2:], 16)
    return v if v > 0 else None


def read_max_download(fb):
    """Membaca batas kiriman bootloader. Tidak ada nilai cadangan: jika tidak terbaca, flash dibatalkan."""
    try:
        r = fb.cmd("getvar:max-download-size")
        raw = r.text if r.code == "OKAY" else ""
    except FbRejected as e:
        raise FbError(tr(
            "Bootloader menolak max-download-size ({e}). Flash dibatalkan karena batas kiriman tidak diketahui. "
            "Untuk hp ini, coba cara manual lewat fastboot di Termux.", e=e,
        )) from e
    except FbDiam:
        raise
    except FbError as e:
        raise FbError(tr(
            "Perangkat tidak memberi jawaban untuk max-download-size ({e}). "
            "Bisa juga karena USB terputus: hubungkan ulang lalu coba lagi. Flash dibatalkan.", e=e,
        )) from e
    v = parse_max_download(raw)
    if v is None:
        shown = tr("kosong") if not raw.strip() else f'"{raw.strip()}"'
        raise FbError(tr(
            "max-download-size tidak bisa dibaca sebagai 0x... (jawaban: {shown}). "
            "Flash dibatalkan karena batas kiriman tidak diketahui. "
            "Untuk hp ini, coba cara manual lewat fastboot di Termux.", shown=shown,
        ))
    return v
