# Flashmate-Tool

Versi Termux dari Flashmate. Yang sudah dibuat baru menu FLASH FASTBOOT ROM.

## Perintah awal

Jalankan perintah ini di Termux. Perintah ini memperbarui paket Termux, memasang semua alat untuk ketiga menu, mengambil repo, dan memasang font JetBrains Mono Nerd Font. Saat popup izin penyimpanan muncul, pilih izinkan. Jalankan lagi kapan saja untuk memperbarui repo:

```
termux-setup-storage ; cd ~ && pkg update -y && pkg upgrade -y && pkg install -y git python libusb termux-api python-cryptography curl unzip && pip install pyusb && { if [ -d flashmate-tool ]; then git -C flashmate-tool pull; else git clone https://github.com/skypin969/flashmate-tool.git; fi; } && { if [ ! -f ~/.termux/font.ttf ]; then mkdir -p ~/.termux && curl -fL -o ~/jbm.zip https://github.com/ryanoasis/nerd-fonts/releases/latest/download/JetBrainsMono.zip && unzip -o -j ~/jbm.zip "JetBrainsMonoNerdFont-Regular.ttf" -d ~/.termux && mv ~/.termux/JetBrainsMonoNerdFont-Regular.ttf ~/.termux/font.ttf && rm -f ~/jbm.zip && termux-reload-settings; fi; }
```

## Perintah menu

Setelah perintah awal selesai, jalankan perintah ini untuk membuka menu:

```
cd ~ && python3 flashmate-tool/flashmate.py
```

Yang dibutuhkan:
- Termux dan Termux:API, dipasang dari sumber yang sama
- Untuk FLASH FASTBOOT ROM: hp target dalam mode fastboot, kabel OTG, dan hanya hp target yang tersambung lewat USB

## Menu

- 1. FLASH FASTBOOT ROM: pilih folder ROM hasil ekstrak (file diperiksa otomatis), cek hp dalam mode fastboot, lalu JALANKAN. JALANKAN minta ketik FLASH
- 2. FLASH FILE IMG: belum dibuat
- 3. ADB SIDELOAD: belum dibuat
- 4. KIRIM FILE: belum dibuat

## Isi repo

- flashmate.py: menu utama dan mode worker (dijalankan lewat termux-usb)
- fbusb.py: protokol fastboot lewat USB
- romscript.py: membaca flash_all.sh
- verify.py: pemeriksaan CRC dan vbmeta
- romplan.py: rencana dan pelaksanaan flash
- sparse.py: membaca dan memecah gambar sparse

Setelah dicoba di hp, kirim ke sini hasil yang tampil di Termux, atau tulis "selesai" jika tidak ada error.
