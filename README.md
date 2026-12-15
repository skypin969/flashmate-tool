# Flashmate-Tool

Flashmate-Tool adalah alat untuk flash ROM, flash file .img, sideload ADB, dan kirim file. Alat ini jalan langsung di Termux di hp, tanpa perlu PC.

Menu yang sudah tersedia: FLASH FASTBOOT ROM, FLASH FILE IMG, ADB SIDELOAD, KIRIM FILE, dan FLASH ROM PORT.

## Perintah awal

Jalankan perintah ini di Termux. Perintah ini memilih mirror Termux yang paling cepat, memperbarui paket Termux, memasang alat yang dibutuhkan Flashmate (git, python, libusb, termux-api, curl, pyusb, numpy, serta adb dan fastboot dari termux-adb), mengambil repo, memasang font JetBrains Mono Nerd Font, dan mengatur bar tombol Termux menjadi ↑, ENTER, dan ↓ di baris pertama, dengan CTRL di baris kedua. Saat popup izin penyimpanan muncul, pilih izinkan. Jalankan lagi kapan saja untuk memperbarui repo dan memasang alat yang belum ada. Kalau numpy gagal, pemasangan tetap lanjut dan Flashmate memakai cara yang lebih lambat.

Perintah ini harus dijalankan dalam kondisi ada internet. Pastikan Wi-Fi atau data sudah menyala. Kalau berhenti karena internet putus, nyalakan internet lalu jalankan lagi perintah yang sama.

```
cd ~ && (command -v curl >/dev/null 2>&1 || (printf 'deb https://packages-cf.termux.dev/apt/termux-main stable main\n' > "$PREFIX/etc/apt/sources.list" && pkg update -y && pkg install -y -o Dpkg::Options::=--force-confold -o Dpkg::Options::=--force-confdef curl)) &&
echo 'Mengunduh pemasangan Flashmate...' && curl -fsSL --connect-timeout 10 --max-time 25 --retry 5 --retry-delay 1 -o setup-flashmate.sh https://raw.githubusercontent.com/skypin969/flashmate-tool/main/setup.sh &&
sh setup-flashmate.sh
```

Untuk cek koneksi USB ke hp dalam mode fastboot, jalankan `cd ~ && python3 flashmate-tool/cek_usb.py`.

## Masuk ke menu

Setelah pemasangan selesai, layar menampilkan "Tekan Enter untuk membuka menu." Tekan Enter untuk langsung masuk ke menu. Untuk membuka menu lagi nanti, jalankan perintah ini:

```
cd ~ && python3 flashmate-tool/flashmate.py
```

## Yang dibutuhkan

- [Termux](https://github.com/termux/termux-app) dan [Termux:API](https://github.com/termux/termux-api), dipasang dari sumber yang sama.
- Izin penyimpanan untuk Termux, diminta saat perintah awal.
- Untuk FLASH FASTBOOT ROM, FLASH FILE IMG, dan FLASH ROM PORT: hp target dalam mode fastboot, kabel OTG, dan hanya hp target yang tersambung lewat USB.
- Untuk ADB SIDELOAD: hp target dalam recovery dengan menu Apply from ADB, kabel OTG, dan hanya hp target yang tersambung lewat USB.
- Untuk KIRIM FILE: hp penerima dengan USB debugging aktif (Opsi pengembang), kabel OTG (kabel data) dari hp penerima ke hp ini, dan file yang mau dikirim ada di folder Download hp ini.

## Menu

Pilih menu dengan tombol ↑ dan ↓ di bar Termux, lalu tekan ENTER. Menu tampil 40 kolom. Kalau layar lebih sempit dari 40 kolom, perkecil tulisan Termux dengan cubit sampai menu rapi.

- FLASH FASTBOOT ROM: CEK FASTBOOT untuk memeriksa hp dalam mode fastboot, PILIH FOLDER ROM untuk memilih folder ROM dari penyimpanan HP (folder yang berisi folder images dan flash_all.sh; file diperiksa otomatis), lalu JALANKAN. JALANKAN minta konfirmasi Tidak atau Ya. Kalau flash gagal, log disimpan di ~/.config/flashmate-tool/log/flashmate-log-terakhir.txt. Kalau flash berhasil, log tidak disimpan.
- FLASH FILE IMG: CEK FASTBOOT untuk memeriksa hp dalam mode fastboot, NAMA PARTISI untuk memilih partisi tujuan (boot, init_boot, vendor_boot, recovery, atau ketik sendiri), PILIH FILE .IMG untuk memilih file dari penyimpanan HP. Yang tampil hanya file yang ada langsung di penyimpanan utama, atau langsung di folder pertama, misalnya Download. File di folder yang lebih dalam, misalnya Download/ROM, tidak tampil. Lalu JALANKAN. JALANKAN minta konfirmasi y/n. Untuk slot tertentu, ketik akhiran _a atau _b setelah nama partisi, misalnya boot_a. Tanpa akhiran, file ditulis ke slot aktif. File yang lebih besar dari partisi dibatalkan. Log tampil di layar saja dan tidak disimpan ke file.
- ADB SIDELOAD: CEK ADB SIDELOAD untuk memeriksa hp, PILIH FILE ZIP untuk memilih zip dari penyimpanan HP, lalu JALANKAN untuk mengirim zip. Log tampil di layar saja dan tidak disimpan ke file.
- KIRIM FILE: CEK PERANGKAT ADB untuk memeriksa hp penerima dan meminta izin USB. Setelah hp siap, file di folder Download tampil dengan nomornya. Ketik nomor file lalu Enter, dan file langsung dikirim tanpa tombol JALANKAN. Banyak file bisa dipilih sekaligus dengan memisahkan nomor dengan koma atau spasi, misalnya 1,3. Nama file juga bisa diketik. Ctrl+C membatalkan file yang sedang dikirim, dan file berikutnya dalam daftar tetap dikirim. File masuk ke /sdcard/Download di hp penerima. Log adb disimpan di ~/.config/flashmate-tool/log/kirim-file-log.txt.
- FLASH ROM PORT: CEK FASTBOOT untuk memeriksa hp dalam mode fastboot, PILIH FOLDER ROM untuk memilih folder ROM dari penyimpanan HP (folder yang berisi folder images dan flash_all.sh), lalu JALANKAN. JALANKAN langsung mulai flash tanpa y/n. Langkah flash dibaca dari flash_all.sh yang dipilih. Tidak ada pemeriksaan antirollback, file, dan CRC, jadi pastikan paket port memang untuk hp ini. Script port menghapus data pengguna, jadi cadangkan data dulu. Detail langkah dicatat di ~/.config/flashmate-tool/usb.log.
- Keluar: keluar dari Flashmate.

## Bar tombol

Bar tombol Termux di bawah layar berisi ↑, ENTER, dan ↓ di baris pertama, dengan CTRL di baris kedua, paling kiri. Bar ini dipasang saat perintah awal dijalankan, dan dipasang ulang setiap kali Flashmate dibuka. Untuk Ctrl+C, tekan CTRL di bar, lalu C.

Untuk mengembalikan bar tombol Termux ke bawaan, jalankan perintah ini di Termux:

```
sed -i '/^[[:space:]]*extra-keys[[:space:]]*=/d' ~/.termux/termux.properties && termux-reload-settings
```

Lalu buka Termux lagi, atau pilih NEW SESSION. Bar bawaan akan tampil. Bar ↑ ENTER ↓ dan CTRL dipasang ulang saat Flashmate dibuka.

## Kalau ada masalah

- "adb belum terpasang": jalankan lagi perintah awal di atas, lalu coba lagi. Jangan pasang paket android-tools yang disarankan pesan Termux, karena Flashmate memakai termux-adb.
- Hp penerima tidak terdeteksi: pastikan USB debugging aktif di hp penerima dan kabel OTG (kabel data) terpasang. Tekan CEK PERANGKAT ADB lagi. Kalau popup izin USB muncul, pilih Oke.
- Hp target tidak terbaca (FLASH FASTBOOT ROM, FLASH FILE IMG, atau ADB SIDELOAD): cabut dan pasang ulang kabel OTG, lalu coba lagi.
- Bar tombol belum sesuai: tutup Termux lalu buka lagi. Bar baru terlihat setelah Termux dibuka ulang.
- Langkah izin dan koneksi USB dicatat di ~/.config/flashmate-tool/usb.log. Kalau melapor masalah, sertakan isinya.

## Lapor masalah

Kalau ada masalah yang tidak tertulis di atas, hubungi lewat Telegram: [t.me/Skypin969](https://t.me/Skypin969). Sertakan isi ~/.config/flashmate-tool/usb.log.

## Isi repo

- README.md: panduan ini.
- setup.sh: pemasangan awal, dijalankan lewat perintah awal. Juga memasang bar tombol ↑ ENTER ↓ dan CTRL di Termux.
- flashmate.py: menu utama dan mode worker (dijalankan lewat termux-usb).
- i18n.py: teks Indonesia dan Inggris, mengikuti bahasa hp.
- fbusb.py: protokol fastboot lewat USB.
- adbsideload.py: protokol ADB sideload lewat USB.
- romscript.py: membaca flash_all.sh.
- verify.py: pemeriksaan CRC dan vbmeta.
- romplan.py: rencana dan pelaksanaan flash.
- sparse.py: membaca dan memecah gambar sparse.
- nama_pasar.py: tabel codename Xiaomi ke nama pasar.
- fontunduh.py: mengunduh font saat pemasangan.
- cek_usb.py: cek koneksi USB ke hp dalam mode fastboot, satu langkah tiap kali. Hanya membaca data dari hp.
