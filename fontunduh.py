#!/usr/bin/env python3
# Mengambil satu file font dari dalam zip di GitHub tanpa mengunduh seluruh zip (sekitar 134 MB).
# Hanya bagian zip yang dibutuhkan yang diminta (HTTP Range), kira-kira 1,5 MB.
# Pemakaian: python3 fontunduh.py <url zip> <nama file di dalam zip> <tujuan> <berkas persen>
# Keluar 0 jika berhasil. Keluar 1 jika gagal (jaringan, zip, atau nama file tidak ada).
import os
import sys
import urllib.request
import zipfile

from i18n import tr

BATAS_WAKTU = 30  # detik per permintaan; kalau koneksi macet selama ini, dianggap gagal


class ZipDariInternet:
    """Dibaca seperti berkas biasa, tetapi tiap bagian diminta dari internet."""

    def __init__(self, url):
        self.url = url
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=BATAS_WAKTU) as r:
            self.ukuran = int(r.headers["Content-Length"])
        self.posisi = 0

    def seekable(self):
        return True

    def seek(self, offset, dari=0):
        if dari == 0:
            self.posisi = offset
        elif dari == 1:
            self.posisi += offset
        else:
            self.posisi = self.ukuran + offset
        return self.posisi

    def tell(self):
        return self.posisi

    def read(self, n=-1):
        akhir = self.ukuran - 1 if n is None or n < 0 else min(self.posisi + n - 1, self.ukuran - 1)
        if self.posisi > akhir:
            return b""
        minta = urllib.request.Request(self.url, headers={"Range": f"bytes={self.posisi}-{akhir}"})
        with urllib.request.urlopen(minta, timeout=BATAS_WAKTU) as r:
            if r.status != 206:
                raise OSError(tr("server tidak mendukung unduhan sebagian"))
            data = r.read()
        self.posisi += len(data)
        return data


def tulis_persen(berkas, p):
    with open(berkas, "w") as f:
        f.write(str(p))


def main():
    url, nama, tujuan, berkas_persen = sys.argv[1:5]
    tmp = tujuan + ".part"
    try:
        z = zipfile.ZipFile(ZipDariInternet(url))
        info = z.getinfo(nama)
        total = info.file_size
        selesai = 0
        tulis_persen(berkas_persen, 0)
        with z.open(info) as sumber, open(tmp, "wb") as keluar:
            while True:
                potong = sumber.read(1048576)
                if not potong:
                    break
                keluar.write(potong)
                selesai += len(potong)
                tulis_persen(berkas_persen, min(99, selesai * 100 // total))
        if selesai != total:
            raise OSError(tr("ukuran font tidak sesuai"))
        os.replace(tmp, tujuan)
    except Exception as e:
        print(tr("gagal: {e}", e=e), file=sys.stderr)
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
