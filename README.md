# Flashmate-Tool

Versi Termux dari Flashmate. Repo ini masih tahap awal.

## Tahap sekarang: tes kecil

Tes ini hanya membaca info dari hp yang masuk mode fastboot. Tidak ada flash atau perubahan apa pun di hp.

Yang dibutuhkan:
- Termux dan Termux:API, dipasang dari sumber yang sama
- hp target dalam mode fastboot
- kabel OTG

Langkah di Termux:

1. Pasang paket, pyusb, lalu ambil repo. Kalau folder `flashmate-tool` sudah pernah dibuat, lewati langkah ini dan jalankan `cd flashmate-tool && git pull` saja.

```
pkg install -y python libusb termux-api && pip install pyusb && git clone https://github.com/skypin969/flashmate-tool.git && cd flashmate-tool
```

2. Lihat daftar perangkat USB. Catat path perangkat, misalnya `/dev/bus/usb/001/002`:

```
termux-usb -l
```

3. Jalankan tes. Ganti path di akhir perintah dengan path dari langkah 2:

```
termux-usb -r -e "python3 $HOME/flashmate-tool/tes_fastboot.py" /dev/bus/usb/001/002
```

Saat popup izin USB muncul, pilih izinkan. Salin seluruh hasil yang tampil di Termux lalu kirim ke sini.
