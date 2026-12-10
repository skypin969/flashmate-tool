#!/bin/sh
# Pemasangan awal Flashmate-Tool di Termux, tampil seperti installer.
# Diunduh dan dijalankan dari README: sh setup-flashmate.sh
# Skrip ini mengambil repo sendiri. Output mentah pkg, pip, git, dan curl masuk ke log, tidak tampil di layar.

LOG="$HOME/flashmate-setup.log"
JUMLAH=6
LEBAR=50
ORANYE='\033[1;38;5;208m'
PUTIH='\033[1;37m'
ABU='\033[90m'
HIJAU='\033[1;32m'
MERAH='\033[1;31m'
RESET='\033[0m'
FONT_URL="https://github.com/ryanoasis/nerd-fonts/releases/latest/download/JetBrainsMono.zip"
# Kalau ada pertanyaan tentang file konfigurasi, pakai file yang sudah ada.
# Tanpa ini, pemasangan berhenti menunggu jawaban yang tidak tampil di layar.
OPSI="-o Dpkg::Options::=--force-confold -o Dpkg::Options::=--force-confdef"
export DEBIAN_FRONTEND=noninteractive

# Kursor disembunyikan selama pemasangan supaya tidak berkedip.
# Kursor dimunculkan lagi saat keluar, termasuk saat Ctrl+C atau gagal.
pulihkan_kursor() { printf '\033[?25h'; }
trap pulihkan_kursor EXIT
trap 'exit 1' INT TERM
printf '\033[?25l'

# ulang <jumlah> <teks>: cetak teks sebanyak jumlah yang diminta
ulang() {
  i=0
  while [ "$i" -lt "$1" ]; do
    printf '%s' "$2"
    i=$((i + 1))
  done
}

label() {
  case "$1" in
    1) echo "Ganti mirror ke Cloudflare" ;;
    2) echo "Perbarui paket Termux" ;;
    3) echo "Ambil repo flashmate-tool" ;;
    4) echo "Pasang alat (python, libusb, dll.)" ;;
    5) echo "Pasang pyusb" ;;
    6) echo "Pasang font JetBrainsMono Nerd Font" ;;
  esac
}

# persen_font: persen unduh font dari ukuran file yang sudah ada di disk.
# Kosong jika ukuran total tidak diketahui. Maksimal 99 sampai unduhan selesai.
persen_font() {
  if [ -z "$TOTAL_FONT" ] || [ ! -f "$HOME/jbm.zip" ]; then
    return 0
  fi
  ukuran=$(wc -c < "$HOME/jbm.zip" | tr -d ' ')
  p=$(( ukuran * 100 / TOTAL_FONT ))
  [ "$p" -gt 99 ] && p=99
  echo "$p"
}

# siapkan_pkg <paket...>: daftar berkas yang akan diunduh apt beserta ukurannya.
# Hanya membaca daftar dari apt, tidak mengunduh apa pun.
siapkan_pkg() {
  apt-get --print-uris -y install "$@" 2>/dev/null \
    | sed -n "s/^'[^']*' \([^ ]*\) \([0-9][0-9]*\).*/\1 \2/p" > "$HOME/.flashmate-uris"
  PKG_MULAI=$(wc -l < "$LOG" | tr -d ' ')
  PKG_N=$(wc -l < "$HOME/.flashmate-uris" | tr -d ' ')
  PKG_TOTAL=0
  while read -r nama ukuran; do PKG_TOTAL=$((PKG_TOTAL + ukuran)); done < "$HOME/.flashmate-uris"
}

# persen_pkg: separuh pertama dari unduhan (byte yang sudah ada di cache apt),
# separuh kedua dari paket yang sudah dipasang (baris "Setting up" di log).
# Kosong jika daftar belum ada. Maksimal 99 sampai langkah selesai.
persen_pkg() {
  [ "${PKG_TOTAL:-0}" -gt 0 ] || return 0
  arsip="$PREFIX/var/cache/apt/archives"
  dl=0
  while read -r nama ukuran; do
    if [ -f "$arsip/$nama" ]; then
      s=$(wc -c < "$arsip/$nama" | tr -d ' ')
    elif [ -f "$arsip/partial/$nama" ]; then
      s=$(wc -c < "$arsip/partial/$nama" | tr -d ' ')
    else
      s=0
    fi
    dl=$((dl + ${s:-0}))
  done < "$HOME/.flashmate-uris"
  dl_pct=$((dl * 100 / PKG_TOTAL))
  [ "$dl_pct" -gt 100 ] && dl_pct=100
  pasang=$(tail -n +$((PKG_MULAI + 1)) "$LOG" | grep -c '^Setting up ')
  pasang_pct=0
  [ "${PKG_N:-0}" -gt 0 ] && pasang_pct=$((pasang * 100 / PKG_N))
  [ "$pasang_pct" -gt 100 ] && pasang_pct=100
  p=$(( (dl_pct + pasang_pct) / 2 ))
  [ "$p" -gt 99 ] && p=99
  echo "$p"
}

# gambar <langkah aktif> <mode: jalan|gagal|selesai> [detik]
# Gambar ditulis di atas gambar sebelumnya (kursor ke pojok kiri atas),
# tidak dibersihkan dulu, supaya layar tidak berkedip.
gambar() {
  aktif=$1
  mode=$2
  detik=${3:-0}
  # Persen untuk langkah 3 dan 4 (pasang paket) dan langkah 6 (unduh font).
  # Langkah 2 (perbarui paket) tetap "berjalan" karena apt tidak memberi ukuran totalnya.
  persen=""
  if [ "$mode" = jalan ]; then
    case "$aktif" in
      3|4) persen=$(persen_pkg) ;;
      6) persen=$(persen_font) ;;
    esac
  fi
  frac=${persen:-0}

  printf '\033[H'
  printf "${ORANYE}FLASHMATE${RESET}"
  ulang $((LEBAR - 9 - 10)) " "
  printf "${PUTIH}PEMASANGAN${RESET}\n"
  printf "${ORANYE}"; ulang $LEBAR "━"; printf "${RESET}\n\n"

  i=1
  while [ "$i" -le "$JUMLAH" ]; do
    teks=$(label "$i")
    if [ "$i" -lt "$aktif" ] || { [ "$i" -eq "$aktif" ] && [ "$mode" = selesai ]; }; then
      tanda="${HIJAU}[OK]${RESET}"
      isi="${PUTIH}${teks}${RESET}"
      kanan="${ABU}selesai${RESET}"
      kanan_teks="selesai"
    elif [ "$i" -eq "$aktif" ] && [ "$mode" = gagal ]; then
      tanda="${MERAH}[XX]${RESET}"
      isi="${PUTIH}${teks}${RESET}"
      kanan="${MERAH}GAGAL${RESET}"
      kanan_teks="GAGAL"
    elif [ "$i" -eq "$aktif" ]; then
      tanda="${ORANYE}[>>]${RESET}"
      isi="${PUTIH}${teks}${RESET}"
      if [ -n "$persen" ]; then
        kanan="${ORANYE}${persen}%${RESET}"
        kanan_teks="${persen}%"
      else
        kanan="${ORANYE}berjalan${RESET}"
        kanan_teks="berjalan"
      fi
    else
      tanda="${ABU}[  ]${RESET}"
      isi="${ABU}${teks}${RESET}"
      kanan=""
      kanan_teks=""
    fi
    spasi=$((LEBAR - 5 - ${#teks} - ${#kanan_teks}))
    printf "%b %b%s%b\n" "$tanda" "$isi" "$(ulang $spasi ' ')" "$kanan"
    i=$((i + 1))
  done

  printf "\n"
  if [ "$mode" = selesai ]; then
    pct=100
  else
    pct=$(( ((aktif - 1) * 100 + frac) / JUMLAH ))
  fi
  isi_bar=$(( pct * 40 / 100 ))
  printf '['
  j=0
  while [ "$j" -lt 40 ]; do
    if [ "$j" -lt "$isi_bar" ]; then
      printf "${ORANYE}█${RESET}"
    else
      printf "${ABU}─${RESET}"
    fi
    j=$((j + 1))
  done
  printf "] %3s%%\n\n" "$pct"

  printf "${ABU}"; ulang $LEBAR "─"; printf "${RESET}\n"
  case "$mode" in
    jalan)
      printf "${ABU}Log lengkap: ~/flashmate-setup.log${RESET}\033[K\n"
      printf "${ABU}Sudah berjalan ${detik} detik, jangan tutup Termux.${RESET}\033[K\n" ;;
    gagal)
      printf "${MERAH}Pemasangan gagal. Lihat log di bawah.${RESET}\033[K\n" ;;
    selesai)
      printf "${PUTIH}Pemasangan selesai.${RESET}\033[K\n"
      printf "${ABU}Tekan Enter untuk membuka menu.${RESET}\033[K\n" ;;
  esac
  printf "${ORANYE}"; ulang $LEBAR "━"; printf "${RESET}\n"
  printf '\033[J'
}

# jalankan <langkah> <fungsi>: jalankan fungsi di latar, layar diperbarui tiap detik
jalankan() {
  mulai=$(date +%s)
  "$2" >> "$LOG" 2>&1 &
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    gambar "$1" jalan $(( $(date +%s) - mulai ))
    sleep 1
  done
  wait "$pid"
}

gagal() {
  gambar "$1" gagal 0
  echo
  echo "8 baris terakhir dari log:"
  tail -n 8 "$LOG" | cut -c1-50
  echo "Log lengkap: ~/flashmate-setup.log"
  exit 1
}

langkah_mirror() {
  printf 'deb https://packages-cf.termux.dev/apt/termux-main stable main\n' > "$PREFIX/etc/apt/sources.list"
}

langkah_update() {
  pkg update -y && pkg upgrade -y $OPSI
}

langkah_repo() {
  pkg install -y $OPSI git || return 1
  if [ -d "$HOME/flashmate-tool" ]; then
    git -C "$HOME/flashmate-tool" pull
  else
    git clone https://github.com/skypin969/flashmate-tool.git "$HOME/flashmate-tool"
  fi
}

langkah_alat() {
  pkg install -y $OPSI python libusb termux-api python-cryptography curl unzip
}

langkah_pyusb() {
  pip install pyusb
}

langkah_font() {
  if [ -f "$HOME/.termux/font.ttf" ]; then
    echo "Font sudah ada, dilewati."
    return 0
  fi
  mkdir -p "$HOME/.termux" && \
  curl -fL -o "$HOME/jbm.zip" "$FONT_URL" && \
  unzip -o -j "$HOME/jbm.zip" "JetBrainsMonoNerdFont-Regular.ttf" -d "$HOME/.termux" && \
  mv "$HOME/.termux/JetBrainsMonoNerdFont-Regular.ttf" "$HOME/.termux/font.ttf" && \
  rm -f "$HOME/jbm.zip" && \
  termux-reload-settings
}

# jalankan_font: ukuran font diambil dulu dari header HTTP supaya persen bisa dihitung
jalankan_font() {
  TOTAL_FONT=""
  if [ ! -f "$HOME/.termux/font.ttf" ]; then
    TOTAL_FONT=$(curl -sIL "$FONT_URL" 2>/dev/null | tr -d '\r' | grep -i '^content-length:' | tail -n 1 | tr -dc '0-9')
  fi
  jalankan 6 langkah_font
}

: > "$LOG"
# Izin penyimpanan diminta hanya jika folder ~/storage belum ada.
# Tanpa pengecekan ini, termux-setup-storage menanyakan y/n di tengah layar.
if [ ! -d "$HOME/storage" ]; then termux-setup-storage >/dev/null 2>&1; fi
printf '\033[H\033[2J\033[3J'
gambar 1 jalan 0
jalankan 1 langkah_mirror || gagal 1
jalankan 2 langkah_update || gagal 2
PKG_TOTAL=0
gambar 3 jalan 0
siapkan_pkg git
jalankan 3 langkah_repo || gagal 3
PKG_TOTAL=0
gambar 4 jalan 0
siapkan_pkg python libusb termux-api python-cryptography curl unzip
jalankan 4 langkah_alat || gagal 4
jalankan 5 langkah_pyusb || gagal 5
jalankan_font || gagal 6
gambar 7 selesai
pulihkan_kursor
read -r _
exec python3 "$HOME/flashmate-tool/flashmate.py"
