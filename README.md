# Flashmate-Tool

Versi Termux dari Flashmate. Repo ini masih tahap awal.

## Tahap sekarang: tes kecil

Tes ini hanya membaca info dari hp yang masuk mode fastboot. Tidak ada flash atau perubahan apa pun di hp.

Yang dibutuhkan:
- Termux dan Termux:API, dipasang dari sumber yang sama
- hp target dalam mode fastboot
- kabel OTG
- hanya hp target yang tersambung lewat USB

Jalankan satu perintah ini di Termux. Perintah ini memasang paket, mengambil repo (atau melewatinya kalau sudah ada), lalu menjalankan tes pada perangkat USB pertama yang terbaca:

```
pkg install -y git python libusb termux-api && pip install pyusb && { [ -d flashmate-tool ] || git clone https://github.com/skypin969/flashmate-tool.git; } && cd flashmate-tool && termux-usb -r -e "python3 $HOME/flashmate-tool/tes_fastboot.py" "$(termux-usb -l | grep -o '/dev/bus/usb/[0-9/]*' | head -n 1)"
```

Saat popup izin USB muncul, pilih izinkan. Salin seluruh hasil yang tampil di Termux lalu kirim ke sini.

Kalau tes tidak berjalan, atau ada lebih dari satu perangkat USB yang tersambung, jalankan dua perintah ini satu per satu.

Lihat daftar perangkat USB:

```
termux-usb -l
```

Jalankan tes dengan path dari perintah di atas, misalnya `/dev/bus/usb/001/002`:

```
termux-usb -r -e "python3 $HOME/flashmate-tool/tes_fastboot.py" /dev/bus/usb/001/002
```
