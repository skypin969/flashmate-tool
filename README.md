# Flashmate-Tool

Versi Termux dari Flashmate. Yang sudah dibuat menu FLASH FASTBOOT ROM, FLASH FILE IMG, dan ADB SIDELOAD.

## Perintah awal

Jalankan perintah ini di Termux. Perintah ini memperbarui paket Termux, memasang alat yang dibutuhkan Flashmate (git, python, libusb, termux-api, curl, dan pyusb), mengambil repo, dan memasang font JetBrains Mono Nerd Font. Saat popup izin penyimpanan muncul, pilih izinkan. Jalankan lagi kapan saja untuk memperbarui repo:

```
cd ~ && curl -fsSL -o setup-flashmate.sh https://raw.githubusercontent.com/skypin969/flashmate-tool/main/setup.sh && sh setup-flashmate.sh
```

## Masuk ke menu

Setelah pemasangan selesai, layar menampilkan "Tekan Enter untuk membuka menu." Tekan Enter untuk langsung masuk ke menu. Untuk membuka menu lagi nanti, jalankan perintah ini:

```
cd ~ && python3 flashmate-tool/flashmate.py
```

Yang dibutuhkan:
- Termux dan Termux:API, dipasang dari sumber yang sama
- Untuk FLASH FASTBOOT ROM: hp target dalam mode fastboot, kabel OTG, dan hanya hp target yang tersambung lewat USB
- Untuk ADB SIDELOAD: hp target dalam recovery dengan menu Apply from ADB, kabel OTG, dan hanya hp target yang tersambung lewat USB

## Menu

- 1. FLASH FASTBOOT ROM: pilih folder ROM dari daftar folder di penyimpanan HP (folder yang berisi folder images dan flash_all.sh; file diperiksa otomatis), cek hp dalam mode fastboot, lalu JALANKAN. JALANKAN minta konfirmasi y/n
- 2. FLASH FILE IMG: CEK HP untuk memeriksa hp dalam mode fastboot, NAMA PARTISI untuk memilih partisi tujuan (boot, init_boot, vendor_boot, recovery, atau ketik sendiri), PILIH FILE .IMG untuk memilih file dari penyimpanan HP (hanya file di penyimpanan utama dan di dalam folder teratas; folder yang lebih dalam tidak ditampilkan), lalu JALANKAN. JALANKAN minta konfirmasi y/n. Partisi yang punya slot ditulis ke slot aktif, dan file yang lebih besar dari partisi dibatalkan. Log tampil di layar saja dan tidak disimpan ke file
- 3. ADB SIDELOAD: CEK ADB SIDELOAD untuk memeriksa hp, PILIH FILE ZIP untuk memilih zip dari penyimpanan HP, lalu JALANKAN untuk mengirim zip. Log tampil di layar saja dan tidak disimpan ke file
- 4. KIRIM FILE: belum dibuat

## Isi repo

- cek_usb.py: cek koneksi USB ke hp dalam mode fastboot, satu langkah tiap kali. Hanya membaca data dari hp. Jalankan perintah ini:

```
cd ~ && python3 flashmate-tool/cek_usb.py
```
- flashmate.py: menu utama dan mode worker (dijalankan lewat termux-usb)
- fbusb.py: protokol fastboot lewat USB
- romscript.py: membaca flash_all.sh
- verify.py: pemeriksaan CRC dan vbmeta
- romplan.py: rencana dan pelaksanaan flash
- sparse.py: membaca dan memecah gambar sparse

Setelah dicoba di hp, kirim ke sini hasil yang tampil di Termux, atau tulis "selesai" jika tidak ada error.
