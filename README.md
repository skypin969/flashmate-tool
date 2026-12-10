# Flashmate-Tool

Versi Termux dari Flashmate. Repo ini masih tahap awal.

## Tahap sekarang: pasang semua alat dan ambil repo

Tahap ini memasang semua alat yang dibutuhkan tiga menu (FLASH FILE IMG, FLASH FASTBOOT ROM, dan ADB SIDELOAD). Tidak ada pengecekan hp dan tidak ada perubahan apa pun di hp.

Yang dibutuhkan:
- Termux dan Termux:API, dipasang dari sumber yang sama

Jalankan satu perintah ini di Termux:

```
termux-setup-storage ; cd ~ && pkg install -y git python libusb termux-api python-cryptography && pip install pyusb && { if [ -d flashmate-tool ]; then git -C flashmate-tool pull; else git clone https://github.com/skypin969/flashmate-tool.git; fi; }
```

Saat popup izin penyimpanan muncul di awal, pilih izinkan. Setelah itu perintah memasang alat dan mengambil repo.

Alat yang dipasang dan fungsinya:
- git: mengambil dan memperbarui repo
- python: menjalankan kode
- libusb dan pyusb: bicara ke hp lewat USB (fastboot dan ADB)
- termux-api: izin USB (termux-usb) dan pemilih file (termux-storage-get)
- python-cryptography: tanda tangan RSA untuk ADB SIDELOAD
- termux-setup-storage: izin membaca file ROM dan zip dari penyimpanan

Pengecekan hp dalam mode fastboot tidak dijalankan di tahap ini. Pengecekan itu nanti dilakukan di dalam menu, saat menunya dipakai.

Setelah selesai, kirim ke sini hasil terakhir yang tampil di Termux, atau tulis "selesai" jika tidak ada error.
