# Flashmate-Tool

Versi Termux dari Flashmate. Repo ini masih tahap awal.

## Tahap sekarang: pasang alat dan ambil repo

Tahap ini hanya memasang alat dan mengambil repo. Tidak ada pengecekan hp dan tidak ada perubahan apa pun di hp.

Yang dibutuhkan:
- Termux dan Termux:API, dipasang dari sumber yang sama

Jalankan satu perintah ini di Termux:

```
pkg install -y git python libusb termux-api && pip install pyusb && { [ -d flashmate-tool ] || git clone https://github.com/skypin969/flashmate-tool.git; }
```

Pengecekan hp dalam mode fastboot tidak dijalankan di tahap ini. Pengecekan itu nanti dilakukan di dalam menu, saat menunya dipakai.

Setelah selesai, kirim ke sini hasil terakhir yang tampil di Termux, atau tulis "selesai" jika tidak ada error.
