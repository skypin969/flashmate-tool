"""Shim fastboot untuk script flash ROM asli (flash_all.sh).

Script dijalankan dengan bash. Perintah `fastboot` di dalamnya diarahkan ke file shim yang
ditaruh di depan PATH. Shim meneruskan perintah lewat soket Unix ke worker, karena hanya worker
yang memegang koneksi USB. Worker mencetak baris keluaran dalam format fastboot ke log begitu tiap
langkah selesai, tidak menunggu satu perintah penuh. Baris dari script dan dari fastboot dicetak apa adanya ke log.

Aturan gagal:
- Perintah yang gagal dan bukan erase partisi yang di-skip oleh script (langkah tanpa pengecekan)
  menghentikan script. Setelah itu tidak ada perintah lagi yang dikirim ke hp.
- Erase tanpa pengecekan boleh gagal, script melanjutkan sendiri, seperti script asli.
"""

import json
import os
import signal
import socket
import sys
import threading
import time

import sparse
from i18n import tr
from romscript import human

# Kode shim. Ditulis ke file oleh tulis_shim(). Tanpa baris pertama (shebang), yang ditambah saat ditulis.
SHIM_SUMBER = r'''import json
import os
import socket
import sys


def main(argv):
    soket = os.environ.get("FLASHMATE_SOCK", "")
    s = None
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(soket)
        s.sendall((json.dumps({"argv": argv, "cwd": os.getcwd()}) + "\n").encode("utf-8"))
        data = b""
        while True:
            potongan = s.recv(65536)
            if not potongan:
                break
            data += potongan
        balasan = json.loads(data.decode("utf-8", "replace"))
    except (OSError, ValueError):
        sys.stdout.write("FAILED (Flashmate tidak bisa dihubungi)\n")
        sys.stdout.flush()
        if s is not None:
            s.close()
        return 1
    # Baris dicetak dulu, baru soket ditutup. Worker menghentikan script setelah soket tertutup,
    # jadi baris FAILED tidak boleh hilang karena script keburu dihentikan.
    for baris in balasan.get("lines", []):
        sys.stdout.write(baris + "\n")
    sys.stdout.flush()
    s.close()
    return int(balasan.get("kode", 1))


sys.exit(main(sys.argv[1:]))
'''


def tulis_shim(folder_run):
    """Menulis file shim 'fastboot' ke folder_run dan mengembalikan jalurnya."""
    jalur = os.path.join(folder_run, "fastboot")
    with open(jalur, "w", encoding="utf-8") as f:
        f.write("#!" + sys.executable + "\n" + SHIM_SUMBER)
    os.chmod(jalur, 0o755)
    return jalur


class _Gagal(Exception):
    """Perintah fastboot gagal dan barisnya sudah dicatat."""


class _KeluaranLangsung(list):
    """Daftar baris yang langsung diteruskan ke cetak begitu baris ditambah. Baris tidak disimpan untuk
    dikirim balik, jadi log terus bergerak walaupun satu perintah lama (misalnya flash super) belum selesai."""

    def __init__(self, cetak):
        super().__init__()
        self._cetak = cetak

    def append(self, teks):
        self._cetak(teks)


def _baca_baris(conn):
    data = b""
    while not data.endswith(b"\n"):
        potongan = conn.recv(4096)
        if not potongan:
            break
        data += potongan
    return data.decode("utf-8", "replace")


def _kirim(conn, baris, kode):
    try:
        conn.sendall((json.dumps({"lines": baris, "kode": kode}) + "\n").encode("utf-8"))
        conn.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def _tunggu_tutup(conn):
    """Menunggu shim menutup koneksi, yaitu setelah ia mencetak balasan. Baru setelah itu script dihentikan."""
    try:
        conn.settimeout(15)
        while conn.recv(256):
            pass
    except OSError:
        pass


class ShimServer:
    """Melayani perintah fastboot dari shim. Semua akses ke hp lewat fb dilakukan di satu thread ini."""

    def __init__(self, fb, max_dl, boleh_gagal, sock_path, dilewati=(), cetak=None):
        self.fb = fb
        # Dipanggil untuk setiap baris keluaran fastboot begitu baris itu jadi. Kalau None, baris dikirim balik lewat soket.
        self.cetak = cetak
        self.max_dl = max_dl
        self.boleh_gagal = set(boleh_gagal)
        # Partisi langkah "hanya jika CRC" yang tidak dikirim karena daftar CRC tidak cocok dengan batas perangkat
        self.dilewati = set(dilewati)
        self.sock_path = sock_path
        self.proses = None
        self.fatal = False
        self.alasan = None
        self.selesai = False
        self._soket = None

    def mulai(self):
        if os.path.exists(self.sock_path):
            os.remove(self.sock_path)
        self._soket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._soket.bind(self.sock_path)
        self._soket.listen(4)
        threading.Thread(target=self._layani, daemon=True).start()

    def berhenti(self):
        self.selesai = True
        if self._soket is not None:
            try:
                self._soket.close()
            except OSError:
                pass
        try:
            os.remove(self.sock_path)
        except OSError:
            pass

    def _layani(self):
        while not self.selesai:
            try:
                conn, _ = self._soket.accept()
            except OSError:
                return
            with conn:
                try:
                    req = json.loads(_baca_baris(conn))
                    argv, cwd = req["argv"], req["cwd"]
                except (OSError, ValueError, KeyError, TypeError):
                    _kirim(conn, [], 1)
                    continue
                if self.fatal:
                    # Script sudah dihentikan karena error. Tidak ada perintah lagi yang dikirim ke hp.
                    _kirim(conn, [], 1)
                    continue
                baris, kode, fatal = self._proses(argv, cwd)
                if fatal:
                    self.fatal = True
                _kirim(conn, baris, kode)
                if fatal:
                    _tunggu_tutup(conn)
                    self._bunuh()

    def _bunuh(self):
        for _ in range(100):
            if self.proses is not None:
                break
            time.sleep(0.05)
        if self.proses is None or self.proses.poll() is not None:
            return
        try:
            os.killpg(self.proses.pid, signal.SIGKILL)
        except OSError:
            pass

    def _fatal(self, cmd, args):
        if cmd == "getvar":
            return False
        if cmd == "erase":
            return not (args and args[0] in self.boleh_gagal)
        return True

    def _op(self, kiri, fungsi, baris):
        """Satu operasi ke hp. Hasilnya dicatat dalam format fastboot: kiri, lalu OKAY dengan waktu, atau FAILED."""
        t0 = time.monotonic()
        try:
            hasil = fungsi()
        except Exception as e:
            baris.append(f"{kiri:<36}FAILED ({e})")
            raise _Gagal(str(e)) from e
        baris.append(f"{kiri:<36}OKAY [{time.monotonic() - t0:7.3f}s]")
        return hasil

    def _flash(self, part, file, cwd, baris):
        path = os.path.join(cwd, file)
        try:
            size = os.path.getsize(path)
            m = sparse.scan(path)
        except OSError as e:
            raise FileNotFoundError(tr("file {file} tidak terbaca", file=file)) from e
        if size <= 0:
            raise ValueError(tr("file {file} kosong", file=file))
        if not m.is_sparse and size <= self.max_dl:
            with open(path, "rb") as f:
                self._op(f"Sending '{part}' ({size // 1024} KB)",
                         lambda: self.fb.download(size, f), baris)
            self._op(f"Writing '{part}'", lambda: self.fb.flash(part), baris)
            return
        bagian = sparse.plan_parts(m, self.max_dl)
        with open(path, "rb") as fh:
            for i, p in enumerate(bagian, 1):
                kiri = f"Sending sparse '{part}' {i}/{len(bagian)} ({p.size // 1024} KB)"
                self._op(kiri, lambda p=p: self.fb.download(p.size, sparse.PartReader(p, fh)), baris)
                self._op(f"Writing '{part}'", lambda: self.fb.flash(part), baris)

    def _jalankan(self, cmd, args, cwd, baris):
        fb = self.fb
        if cmd == "getvar":
            nama = args[0] if args else ""
            t0 = time.monotonic()
            nilai = fb.getvar(nama)
            if nilai is None:
                raise ValueError(tr("getvar {nama} tidak didukung", nama=nama))
            baris.append(f"{nama}: {nilai}")
            baris.append(f"Finished. Total time: {time.monotonic() - t0:.3f}s")
            return
        if cmd == "erase":
            part = args[0]
            self._op(f"Erasing '{part}'", lambda: fb.erase(part), baris)
            return
        if cmd == "flash":
            if args[0] in self.dilewati:
                # Tidak dikirim, dan tidak dihitung gagal: script lanjut, sama seperti langkah yang tidak dicek.
                baris.append(tr("Dilewati Flashmate: '{part}' (daftar CRC tidak cocok dengan batas perangkat {batas})",
                                part=args[0], batas=human(self.max_dl)))
                return
            self._flash(args[0], args[1], cwd, baris)
            return
        if cmd == "set_active":
            slot = args[0]
            self._op(f"Setting current slot to '{slot}'", lambda: fb.set_active(slot), baris)
            return
        if cmd == "oem":
            teks = " ".join(args)
            self._op("...", lambda: fb.oem(teks), baris)
            return
        if cmd == "reboot":
            self._op("Rebooting", fb.reboot, baris)
            return
        raise ValueError(tr("perintah belum didukung Flashmate: {cmd}", cmd=cmd))

    def _baris_baru(self):
        if self.cetak is None:
            return []
        return _KeluaranLangsung(self.cetak)

    def _proses(self, argv, cwd):
        """Mengembalikan (baris, kode, fatal). Baris sudah dalam format fastboot."""
        baris = self._baris_baru()
        args = list(argv)
        while len(args) >= 2 and args[0] == "-s":
            # -s SERIAL diabaikan: hanya satu perangkat yang terhubung ke Flashmate
            args = args[2:]
        if not args:
            baris.append("FAILED (tidak ada perintah)")
            self.alasan = tr("GAGAL: perintah fastboot kosong.")
            return baris, 1, True
        cmd, sisa = args[0], args[1:]
        try:
            self._jalankan(cmd, sisa, cwd, baris)
            return baris, 0, False
        except _Gagal as g:
            pesan = str(g)
        except Exception as e:
            pesan = str(e) or e.__class__.__name__
            baris.append(f"FAILED ({pesan})")
        fatal = self._fatal(cmd, sisa)
        if fatal:
            self.alasan = tr("GAGAL: {e}", e=pesan)
        return baris, 1, fatal
