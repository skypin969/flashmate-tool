#!/bin/sh
# Pemasangan awal Flashmate-Tool di Termux, tampil seperti installer.
# Diunduh dan dijalankan dari README: sh setup-flashmate.sh
# Skrip ini mengambil repo sendiri. Output mentah pkg, pip, git, dan curl masuk ke log, tidak tampil di layar.
# Teks layar mengikuti bahasa perangkat: Indonesia jika bahasa perangkat Indonesia, selain itu English.

LOG="$HOME/flashmate-setup.log"
JUMLAH=8
# Berapa berkas paket yang diunduh bersamaan sebelum pkg memasangnya (lihat unduh_paralel).
UNDUH_PARALEL=8
# ukur_lebar: lebar tampilan tetap 40 kolom. Kalau layar HP lebih sempit, tulisan diperkecil lewat cubit Termux.
ukur_lebar() {
  echo 40
}
ORANYE='\033[1;38;5;208m'
PUTIH='\033[1;37m'
ABU='\033[90m'
ORANYE_REDUP='\033[38;5;130m'
BAR_KOSONG='\033[48;5;236m'
HIJAU='\033[1;32m'
MERAH='\033[1;31m'
RESET='\033[0m'
FONT_URL="https://github.com/ryanoasis/nerd-fonts/releases/latest/download/JetBrainsMono.zip"
# Kalau ada pertanyaan tentang file konfigurasi, pakai file yang sudah ada.
# Tanpa ini, pemasangan berhenti menunggu jawaban yang tidak tampil di layar.
OPSI="-o Dpkg::Options::=--force-confold -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-unsafe-io"
export DEBIAN_FRONTEND=noninteractive

# detect_bahasa: aturan yang sama dengan i18n.py di flashmate.py.
# Urutan: persist.sys.locale, ro.product.locale, LC_ALL, LANG. Nilai pertama yang tidak kosong menentukan.
# Awalan id atau in (Android lama) berarti Indonesia. Selain itu English.
detect_bahasa() {
  for nilai in "$(getprop persist.sys.locale 2>/dev/null)" "$(getprop ro.product.locale 2>/dev/null)" "$LC_ALL" "$LANG"; do
    case "$nilai" in
      "") ;;
      id|id[-_.@]*|in|in[-_.@]*) echo id; return ;;
      *) echo en; return ;;
    esac
  done
  echo en
}
BAHASA=$(detect_bahasa)

# t <teks Indonesia> <teks English>: pilih teks sesuai BAHASA
t() {
  if [ "$BAHASA" = id ]; then printf '%s' "$1"; else printf '%s' "$2"; fi
}


# Kursor disembunyikan selama pemasangan supaya tidak berkedip.
# Kursor dimunculkan lagi saat keluar, termasuk saat Ctrl+C atau gagal.
pulihkan_kursor() { printf '\033[?25h'; }
# PENJAGA_PID: proses latar yang menjaga layar akhir (lihat penjaga_selesai). Dihentikan saat keluar.
PENJAGA_PID=""
bersihkan_saat_keluar() {
  [ -n "$PENJAGA_PID" ] && kill "$PENJAGA_PID" 2>/dev/null
  pulihkan_kursor
}
trap bersihkan_saat_keluar EXIT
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
    1) t "Pilih mirror tercepat" "Choose fastest mirror" ;;
    2) t "Perbarui paket Termux" "Update package Termux" ;;
    3) t "repo flashmate-tool" "Repo flashmate-tool" ;;
    4) t "Pasang python & libusb" "Install python & libusb" ;;
    5) t "Pasang numpy" "Install numpy" ;;
    6) t "Pasang pyusb" "Install pyusb" ;;
    7) t "Pasang adb & fastboot" "Install adb & fastboot" ;;
    8) t "Font JetBrainsMono" "JetBrainsMono font" ;;
  esac
}

# persen_font: persen unduh font, dibaca dari berkas yang ditulis fontunduh.py.
# Kosong jika belum ada. Maksimal 99 sampai unduhan selesai.
persen_font() {
  if [ -f "$HOME/.flashmate-persen-font" ]; then
    cat "$HOME/.flashmate-persen-font"
  fi
}

# hitung_pkg: dari daftar $HOME/.flashmate-uris, catat posisi log dan total ukuran.
hitung_pkg() {
  PKG_MULAI=$(wc -l < "$LOG" | tr -d ' ')
  PKG_N=$(wc -l < "$HOME/.flashmate-uris" | tr -d ' ')
  PKG_TOTAL=0
  while read -r nama ukuran; do PKG_TOTAL=$((PKG_TOTAL + ukuran)); done < "$HOME/.flashmate-uris"
}

# simpan_daftar <argumen apt>: baca daftar berkas dari apt, tanpa mengunduh apa pun.
# Disimpan dua kali: .flashmate-uris (nama dan ukuran, untuk persen)
# dan .flashmate-url (URL dan nama, untuk unduh_paralel).
simpan_daftar() {
  apt-get --print-uris -y "$@" 2>/dev/null > "$HOME/.flashmate-print"
  sed -n "s/^'[^']*' \([^ ]*\) \([0-9][0-9]*\).*/\1 \2/p" "$HOME/.flashmate-print" > "$HOME/.flashmate-uris"
  sed -n "s/^'\([^']*\)' \([^ ]*\) .*/\1 \2/p" "$HOME/.flashmate-print" > "$HOME/.flashmate-url"
  hitung_pkg
}

# siapkan_pkg <paket...>: daftar berkas untuk "pkg install" paket itu.
siapkan_pkg() {
  simpan_daftar install "$@"
}

# siapkan_upgrade: daftar untuk "pkg upgrade" (semua paket yang punya versi baru).
# Dipanggil setelah "pkg update" selesai, supaya daftarnya sudah terbaru.
siapkan_upgrade() {
  simpan_daftar upgrade
}

# unduh_paralel: ambil berkas dari daftar .flashmate-url beberapa sekaligus (UNDUH_PARALEL),
# lalu taruh di folder cache apt. Setelah itu pkg memasangnya dari cache, tanpa mengunduh lagi.
# Berkas ditulis ke partial dengan nama yang sama seperti apt, lalu dipindah kalau sudah utuh.
# Tidak menghentikan pemasangan: kalau curl tidak ada atau ada yang gagal, apt mengunduh sisanya sendiri.
unduh_paralel() {
  command -v curl >/dev/null 2>&1 || return 0
  [ -s "$HOME/.flashmate-url" ] || return 0
  FM_ARSIP="$PREFIX/var/cache/apt/archives"
  export FM_ARSIP
  mkdir -p "$FM_ARSIP/partial"
  echo "[$(date +%H:%M:%S)] unduh paralel mulai: $PKG_N berkas, $PKG_TOTAL byte" >> "$LOG"
  mulai_unduh=$(date +%s)
  xargs -P "$UNDUH_PARALEL" -n 2 sh -c '
    if [ ! -f "$FM_ARSIP/$2" ]; then
      curl -fsSL -C - --retry 5 --retry-delay 1 --connect-timeout 10 --speed-limit 10000 --speed-time 15 -o "$FM_ARSIP/partial/$2" "$1" \
        && mv "$FM_ARSIP/partial/$2" "$FM_ARSIP/$2"
    fi' sh < "$HOME/.flashmate-url" >> "$LOG" 2>&1
  echo "[$(date +%H:%M:%S)] unduh paralel selesai ($(( $(date +%s) - mulai_unduh )) detik)" >> "$LOG"
  return 0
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

# BARIS_MAKS: jumlah baris yang muat di layar (0 = tanpa batas, kalau tinggi layar tidak terbaca).
# Baris yang melewati batas tidak ditulis, jadi kalau keyboard muncul bingkai dipotong dari bawah
# dan bagian atasnya tetap tampil. Saat keyboard ditutup, gambar berikutnya menulis bingkai utuh lagi.
BARIS_MAKS=0
BARIS_TERTULIS=0

# cetak_baris <isi>: tulis satu baris bingkai dalam satu kali tulis. Baris dihapus dan diisi ulang bersamaan,
# jadi tidak pernah tampil kosong sesaat saat layar digambar ulang.
cetak_baris() {
  BARIS_TERTULIS=$((BARIS_TERTULIS + 1))
  if [ "$BARIS_MAKS" -gt 0 ] && [ "$BARIS_TERTULIS" -gt "$BARIS_MAKS" ]; then
    return 0
  fi
  printf '\033[K%b\n' "$1"
}

# layar_ukuran: "baris kolom" dari terminal. Kosong kalau tidak ada terminal.
layar_ukuran() {
  { stty size </dev/tty; } 2>/dev/null
}

# layar_cukup: bingkai muat kalau kolomnya sama dengan lebar bingkai atau lebih. Tinggi tidak diperiksa:
# bingkai yang lebih tinggi dari layar dipotong dari bawah (lihat BARIS_MAKS). Tanpa terminal, selalu cukup.
layar_cukup() {
  u=$(layar_ukuran)
  [ -n "$u" ] || return 0
  [ "${u#* }" -ge "$(ukur_lebar)" ]
}

PESAN_UKURAN=""

# gambar_pesan_sempit: layar terlalu kecil untuk bingkai, jadi yang tampil hanya pesan.
# Pesan digambar ulang hanya kalau ukuran layar berubah, supaya tidak berkedip.
gambar_pesan_sempit() {
  u=$(layar_ukuran)
  [ "$u" = "$PESAN_UKURAN" ] && return 0
  PESAN_UKURAN=$u
  lebar_pesan=$(( ${u#* } - 1 ))
  [ "$lebar_pesan" -ge 8 ] || lebar_pesan=8
  pesan=$(t "Tulisan terlalu besar. Perkecil tulisan dengan cubit, lalu layar akan digambar ulang otomatis." \
    "Text is too big. Pinch to make it smaller, and the screen will redraw by itself.")
  printf '\033[H\033[J'
  printf '%s\n' "$pesan" | fold -s -w "$lebar_pesan" 2>/dev/null || printf '%s\n' "$pesan"
}

# gambar <langkah aktif> <mode: jalan|gagal|selesai> [detik]
# Layar dibingkai seperti menu utama Flashmate, lebar LEBAR kolom. Gambar ditulis di atas gambar sebelumnya
# (kursor ke pojok kiri atas), tidak dibersihkan dulu, supaya layar tidak berkedip.
# Setiap langkah tampil dengan penanda di kiri: [OK] selesai, [>>] berjalan, [  ] belum, [XX] gagal, [!!] dilewati.
# Tulisan di kanan: [OK] memakai "selesai", [>>] memakai persen langkah, [  ] kosong. Tulisan hanya dipasang kalau muat.
# Kalau lebar layar kurang dari 40 kolom (lihat layar_cukup), bingkai tidak digambar dan yang tampil hanya pesan.
# Kalau hanya tinggi yang kurang (misalnya keyboard muncul), bingkai dipotong dari bawah.
gambar() {
  aktif=$1
  mode=$2
  detik=${3:-0}
  if ! layar_cukup; then
    gambar_pesan_sempit
    return 0
  fi
  PESAN_UKURAN=""
  LEBAR=$(ukur_lebar)
  dalam=$((LEBAR - 2))
  # Dua baris dibiarkan di bawah isi: satu kosong, satu untuk garis oranye di baris paling bawah layar,
  # tepat di atas bar tombol Termux. Kalau layar terlalu pendek untuk itu, garis tidak digambar.
  u=$(layar_ukuran)
  tinggi=${u% *}
  kolom=${u#* }
  GARIS_AKTIF=0
  if [ -n "$tinggi" ] && [ "$tinggi" -gt 0 ] 2>/dev/null; then
    if [ "$tinggi" -ge 4 ]; then
      BARIS_MAKS=$(( tinggi - 2 ))
      GARIS_AKTIF=1
    else
      BARIS_MAKS=$tinggi
    fi
  else
    BARIS_MAKS=0
  fi
  BARIS_TERTULIS=0
  # Persen untuk langkah 2 (upgrade paket), 3, 4, dan 5 (pasang paket), dan 8 (unduh font).
  # Langkah 2 tetap "berjalan" selama "pkg update" mengambil daftar paket (PKG_TOTAL masih 0).
  persen=""
  if [ "$mode" = jalan ]; then
    case "$aktif" in
      2|3|4|5) persen=$(persen_pkg) ;;
      8) persen=$(persen_font) ;;
    esac
  fi
  frac=${persen:-0}
  judul_kanan=$(t PEMASANGAN INSTALLATION)

  printf '\033[H'
  cetak_baris "${ORANYE}╭$(ulang $dalam '─')╮${RESET}"
  cetak_baris "${ORANYE}│${RESET} ${ORANYE}FLASHMATE${RESET}$(ulang $((dalam - 11 - ${#judul_kanan})) ' ')${PUTIH}${judul_kanan}${RESET} ${ORANYE}│${RESET}"
  cetak_baris "${ORANYE}├$(ulang $dalam '─')┤${RESET}"

  i=1
  while [ "$i" -le "$JUMLAH" ]; do
    teks=$(label "$i")
    # Tulisan di kanan: [OK] = selesai, [>>] = persen langkah (kalau ada), [  ] = kosong.
    kanan=""
    kanan_warna=""
    if { [ "$i" -eq 5 ] && [ "${NUMPY_DILEWATI:-0}" = 1 ]; } || { [ "$i" -eq 8 ] && [ "${FONT_DILEWATI:-0}" = 1 ]; }; then
      tanda="${ORANYE}[!!]${RESET}"
      isi="${PUTIH}${teks}${RESET}"
    elif [ "$i" -lt "$aktif" ] || { [ "$i" -eq "$aktif" ] && [ "$mode" = selesai ]; }; then
      tanda="${HIJAU}[OK]${RESET}"
      isi="${PUTIH}${teks}${RESET}"
      kanan=$(t "selesai" "done")
      kanan_warna=$HIJAU
    elif [ "$i" -eq "$aktif" ] && [ "$mode" = gagal ]; then
      tanda="${MERAH}[XX]${RESET}"
      isi="${PUTIH}${teks}${RESET}"
    elif [ "$i" -eq "$aktif" ]; then
      tanda="${ORANYE}[>>]${RESET}"
      isi="${PUTIH}${teks}${RESET}"
      if [ "$mode" = jalan ] && [ -n "$persen" ]; then
        kanan="${persen}%"
        kanan_warna=$ORANYE
      fi
    else
      tanda="${ORANYE_REDUP}[  ]${RESET}"
      isi="${ORANYE_REDUP}${teks}${RESET}"
    fi
    # Tulisan kanan hanya dipasang kalau muat: satu spasi di kiri, satu spasi di kanan sebelum bingkai.
    if [ -n "$kanan" ] && [ $((dalam - 7 - ${#teks} - ${#kanan})) -ge 1 ]; then
      pad=$((dalam - 7 - ${#teks} - ${#kanan}))
      cetak_baris "${ORANYE}│${RESET} ${tanda} ${isi}$(ulang $pad ' ')${kanan_warna}${kanan}${RESET} ${ORANYE}│${RESET}"
    else
      pad=$((dalam - 6 - ${#teks}))
      cetak_baris "${ORANYE}│${RESET} ${tanda} ${isi}$(ulang $pad ' ')${ORANYE}│${RESET}"
    fi
    i=$((i + 1))
  done

  cetak_baris "${ORANYE}├$(ulang $dalam '─')┤${RESET}"

  if [ "$mode" = selesai ]; then
    pct=100
  else
    pct=$(( ((aktif - 1) * 100 + frac) / JUMLAH ))
  fi
  lbl_pct=$(t "Keseluruhan" "Overall")
  pct_teks="${pct}%"
  spasi_pct=$((dalam - 2 - ${#lbl_pct} - ${#pct_teks}))
  barlebar=$((dalam - 2))
  isi_bar=$(( pct * barlebar / 100 ))
  bar=""
  j=0
  while [ "$j" -lt "$barlebar" ]; do
    if [ "$j" -lt "$isi_bar" ]; then
      bar="${bar}${ORANYE}█${RESET}"
    else
      bar="${bar}${ABU}░${RESET}"
    fi
    j=$((j + 1))
  done
  cetak_baris "${ORANYE}│${RESET} ${ORANYE_REDUP}${lbl_pct}${RESET}$(ulang $spasi_pct ' ')${PUTIH}${pct_teks}${RESET} ${ORANYE}│${RESET}"
  cetak_baris "${ORANYE}│${RESET} ${bar} ${ORANYE}│${RESET}"

  case "$mode" in
    jalan)
      if [ "$aktif" -eq 8 ] && [ -s "$HOME/.flashmate-coba" ]; then
        n=$(cat "$HOME/.flashmate-coba")
        baris_frame "$(t "Koneksi putus, coba $n/$FONT_COBA" "Connection lost, retry $n/$FONT_COBA")" "$ORANYE_REDUP"
      fi
      if [ "$BAHASA" = id ]; then
        baris_frame "Berjalan ${detik} detik" "$ORANYE_REDUP"
        baris_frame "Jangan tutup Termux." "$ORANYE_REDUP"
      else
        baris_frame "Running ${detik} s" "$ORANYE_REDUP"
        baris_frame "Do not close Termux." "$ORANYE_REDUP"
      fi ;;
    gagal)
      baris_frame "$(t "Pemasangan gagal." "Installation failed.")" "$MERAH" ;;
    selesai)
      if [ "${NUMPY_DILEWATI:-0}" = 1 ] && [ "${FONT_DILEWATI:-0}" = 1 ]; then
        baris_frame "$(t "Selesai, numpy & font dilewati." "Finished, numpy & font skipped.")" "$PUTIH"
        baris_frame "$(t "Jalankan perintah awal lagi." "Run the first command again.")" "$ORANYE_REDUP"
      elif [ "${NUMPY_DILEWATI:-0}" = 1 ]; then
        baris_frame "$(t "Selesai, numpy dilewati." "Finished, numpy skipped.")" "$PUTIH"
        baris_frame "$(t "Jalankan perintah awal lagi." "Run the first command again.")" "$ORANYE_REDUP"
      elif [ "${FONT_DILEWATI:-0}" = 1 ]; then
        baris_frame "$(t "Selesai, font dilewati." "Finished, font skipped.")" "$PUTIH"
        baris_frame "$(t "Jalankan perintah awal lagi." "Run the first command again.")" "$ORANYE_REDUP"
      else
        baris_frame "$(t "Pemasangan selesai." "Installation finished.")" "$PUTIH"
      fi
      baris_frame "$(t "Tombol baru: geser dari kiri," "New keys: swipe from the left,")" "$PUTIH"
      baris_frame "$(t "lalu pilih NEW SESSION." "then choose NEW SESSION.")" "$PUTIH"
      baris_frame "$(t "Tekan Enter untuk membuka menu." "Press Enter to open menu.")" "$ORANYE_REDUP" ;;
  esac
  cetak_baris "${ORANYE}╰$(ulang $dalam '─')╯${RESET}"
  printf '\033[J'
  if [ "$GARIS_AKTIF" = 1 ]; then
    printf '\033[%d;1H\033[K%b' "$tinggi" "${ORANYE}$(ulang "$kolom" '─')${RESET}"
    printf '\033[%d;1H' $((tinggi - 1))
  fi
}

# baris_frame <teks> <warna>: satu baris teks di dalam bingkai, rata kiri dengan satu spasi.
baris_frame() {
  pad=$((dalam - 1 - ${#1}))
  cetak_baris "${ORANYE}│${RESET} ${2}${1}${RESET}$(ulang $pad ' ')${ORANYE}│${RESET}"
}

# jalankan <langkah> <fungsi>: jalankan fungsi di latar, layar diperbarui tiap detik
jalankan() {
  mulai=$(date +%s)
  echo "[$(date +%H:%M:%S)] langkah $1 mulai" >> "$LOG"
  "$2" >> "$LOG" 2>&1 &
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    gambar "$1" jalan $(( $(date +%s) - mulai ))
    sleep 1
  done
  wait "$pid"
  st=$?
  if [ "$st" -eq 0 ]; then hasil=selesai; else hasil=gagal; fi
  echo "[$(date +%H:%M:%S)] langkah $1 $hasil ($(( $(date +%s) - mulai )) detik)" >> "$LOG"
  return "$st"
}

gagal() {
  gambar "$1" gagal 0
  echo
  echo " $(t "8 baris terakhir dari log:" "8 last lines from log:")"
  tail -n 8 "$LOG" | cut -c1-$((LEBAR - 1)) | sed 's/^/ /'
  echo " $(t "Log lengkap: ~/flashmate-setup.log" "Full log: ~/flashmate-setup.log")"
  exit 1
}

# langkah_mirror: uji beberapa mirror Termux secara paralel, pakai yang paling cepat menjawab.
# Kalau semuanya gagal, pakai Cloudflare.
langkah_mirror() {
  hasil=$({
    for m in \
        https://packages-cf.termux.dev/apt/termux-main \
        https://packages.termux.dev/apt/termux-main \
        https://mirrors.utermux.dev/termux/termux-main \
        https://termux.3san.dev/termux/termux-main; do
      ( w=$(curl -fsS -o /dev/null -m 8 -w '%{time_total}' "$m/dists/stable/InRelease") && echo "$w $m" ) &
    done
    wait
  } | sort -n | head -n 1 | cut -d' ' -f2)
  [ -n "$hasil" ] || hasil=https://packages-cf.termux.dev/apt/termux-main
  printf 'deb %s stable main\n' "$hasil" > "$PREFIX/etc/apt/sources.list"
  # Catat pilihan di tempat yang dibaca pkg, supaya pkg tidak menguji ulang semua mirror.
  # Symlink dihapus dulu, supaya berkas grup mirror yang ditunjuknya tidak ikut tertimpa.
  rm -f "$PREFIX/etc/termux/chosen_mirrors"
  # WEIGHT wajib berupa angka, kalau tidak pkg mengabaikan mirror ini.
  printf 'WEIGHT=10\nMAIN="%s"\n' "$hasil" > "$PREFIX/etc/termux/chosen_mirrors"
}

langkah_index() {
  pkg update -y
}

langkah_upgrade() {
  unduh_paralel
  pkg upgrade -y $OPSI
}

# langkah_repo: ambil atau perbarui repo. Folder ini hanya berisi kode, pengaturan ada di ~/.config.
# Kalau folder ada tapi bukan repo git, folder itu dipindah ke flashmate-tool-lama-<waktu> dulu (tidak dihapus).
# Kalau "git pull" gagal (misalnya berkas lama di folder bentrok dengan isi GitHub),
# folder disamakan persis dengan GitHub lewat "git reset --hard origin/main".
langkah_repo() {
  unduh_paralel
  pkg install -y $OPSI git || return 1
  if [ -d "$HOME/flashmate-tool" ] && [ ! -d "$HOME/flashmate-tool/.git" ]; then
    mv "$HOME/flashmate-tool" "$HOME/flashmate-tool-lama-$(date +%s)" || return 1
  fi
  if [ -d "$HOME/flashmate-tool/.git" ]; then
    git -C "$HOME/flashmate-tool" pull && return 0
    git -C "$HOME/flashmate-tool" fetch origin && \
      git -C "$HOME/flashmate-tool" reset --hard origin/main
  else
    for coba in 1 2 3 4; do
      timeout 60 git clone https://github.com/skypin969/flashmate-tool.git "$HOME/flashmate-tool" && return 0
      if [ -d "$HOME/flashmate-tool" ]; then mv "$HOME/flashmate-tool" "$HOME/flashmate-tool-lama-$(date +%s)"; fi
      sleep 2
    done
    return 1
  fi
}

langkah_alat() {
  unduh_paralel
  pkg install -y $OPSI python libusb termux-api curl
}

# langkah_numpy: pustaka hitung cepat untuk verify.py. Kalau gagal, langkah ini dilewati (lihat jalankan_numpy).
langkah_numpy() {
  unduh_paralel
  pkg install -y $OPSI python-numpy
}

# jalankan_numpy: kalau numpy gagal, pemasangan tetap lanjut. Program memakai cara lama (lebih lambat).
jalankan_numpy() {
  if ! jalankan 5 langkah_numpy; then
    NUMPY_DILEWATI=1
  fi
}

langkah_pyusb() {
  pip install pyusb
}

# langkah_adb: adb dan fastboot dari repo termux-adb (nohajc), sama seperti SKYTOOL. Dipakai menu KIRIM FILE.
langkah_adb() {
  if [ ! -f "$PREFIX/etc/apt/sources.list.d/termux-adb.list" ]; then
    mkdir -p "$PREFIX/etc/apt/sources.list.d" || return 1
    echo "deb https://nohajc.github.io termux extras" > "$PREFIX/etc/apt/sources.list.d/termux-adb.list"
    mkdir -p "$PREFIX/etc/apt/trusted.gpg.d" || return 1
    curl -fsSL -o "$PREFIX/etc/apt/trusted.gpg.d/nohajc.gpg" https://nohajc.github.io/nohajc.gpg || return 1
    yes | apt update
  fi
  apt-get install -y $OPSI termux-adb || return 1
  ln -sf "$PREFIX/bin/termux-fastboot" "$PREFIX/bin/fastboot"
  ln -sf "$PREFIX/bin/termux-adb" "$PREFIX/bin/adb"
}

# langkah_font: ambil satu file font dari zip lewat fontunduh.py (sekitar 1,5 MB, bukan 134 MB).
# Dicoba sampai FONT_COBA kali. Kalau semua gagal, fungsi ini gagal dan font dilewati.
FONT_COBA=5
FONT_NAMA_ZIP="JetBrainsMonoNerdFont-Regular.ttf"
langkah_font() {
  if [ -f "$HOME/.termux/font.ttf" ]; then
    echo "$(t "Font sudah ada, dilewati." "Font already exists, skipped.")"
    return 0
  fi
  mkdir -p "$HOME/.termux" || return 1
  # Sisa zip dari cara lama (134 MB) dihapus supaya ruang penyimpanan tidak terpakai.
  rm -f "$HOME/jbm.zip" "$HOME/.flashmate-coba"
  coba=1
  while [ "$coba" -le "$FONT_COBA" ]; do
    if [ "$coba" -gt 1 ]; then
      echo "$coba" > "$HOME/.flashmate-coba"
      sleep 3
    fi
    if python3 "$HOME/flashmate-tool/fontunduh.py" "$FONT_URL" "$FONT_NAMA_ZIP" \
         "$HOME/.termux/font.ttf" "$HOME/.flashmate-persen-font"; then
      # Tidak ada termux-reload-settings di sini: font dimuat ulang oleh "am" di langkah_bar.
      # Reload di tengah pemasangan bisa membuat jendela Termux dibuat ulang dan layar berhenti.
      rm -f "$HOME/.flashmate-coba" "$HOME/.flashmate-persen-font"
      return 0
    fi
    coba=$((coba + 1))
  done
  rm -f "$HOME/.flashmate-coba" "$HOME/.flashmate-persen-font"
  return 1
}

# jalankan_font: unduh font di langkah 8, setelah langkah adb dan sebelum langkah bar.
# Kalau semua percobaan gagal, font dilewati dan pemasangan tetap dianggap selesai.
jalankan_font() {
  if ! jalankan 8 langkah_font; then
    FONT_DILEWATI=1
  fi
}

# langkah_bar: bar tombol Termux berisi ↑, ENTER, dan ↓ di baris pertama, CTRL di baris kedua. Sama dengan BAR_TOMBOL_EXTRA_KEYS di flashmate.py.
langkah_bar() {
  mkdir -p "$HOME/.termux" || return 1
  f="$HOME/.termux/termux.properties"
  touch "$f" || return 1
  grep -v '^[[:space:]]*extra-keys[[:space:]]*=' "$f" > "$f.tmp" || true
  echo "extra-keys = [[{key: '', display: ''},{key: UP},{key: '', display: ''},{key: ENTER, display: ENTER},{key: '', display: ''},{key: DOWN},{key: '', display: ''}],['CTRL',{key: '', display: ''},{key: '', display: ''},{key: '', display: ''},{key: '', display: ''},{key: '', display: ''},{key: BKSP, display: HAPUS}]]" >> "$f.tmp"
  mv "$f.tmp" "$f"
  # Diagnosa: catat hasil reload dan baris extra-keys ke log, supaya terlihat apakah Termux menerima perintah ini.
  termux-reload-settings >> "$LOG" 2>&1
  echo "bar: termux-reload-settings kode $?" >> "$LOG"
  grep '^extra-keys' "$f" >> "$LOG" 2>&1
  # Tidak ada restart Termux di sini. Bar baru tampil setelah pengguna menutup dan membuka Termux lagi.
}

# penjaga_selesai: dijalankan di latar saat layar akhir tampil, sampai Enter ditekan. Ukuran layar dicek tiap
# 0,3 detik. Kalau berubah (misalnya dicubit), layar akhir digambar ulang tanpa perlu menekan tombol.
penjaga_selesai() {
  ukuran_awal=$(layar_ukuran)
  while :; do
    sleep 0.3 2>/dev/null || sleep 1
    u=$(layar_ukuran)
    if [ "$u" != "$ukuran_awal" ]; then
      ukuran_awal=$u
      gambar 9 selesai
    fi
  done
}

: > "$LOG"
# Pesan error dari perintah yang dijalankan layar (wc, tr, date, dll.) masuk ke log, bukan ke layar.
# Saat "pkg upgrade" mengganti library Termux, perintah itu bisa gagal sesaat dan pesannya merusak tampilan.
exec 2>>"$LOG"
# Izin penyimpanan diminta hanya jika folder ~/storage belum ada.
# Tanpa pengecekan ini, termux-setup-storage menanyakan y/n di tengah layar.
# Popup izin langsung muncul setelah perintah awal dijalankan, tanpa layar penjelasan dan tanpa Enter.
if [ ! -d "$HOME/storage" ]; then
  termux-setup-storage >/dev/null 2>&1
fi
printf '\033[H\033[2J\033[3J'
gambar 1 jalan 0
jalankan 1 langkah_mirror || gagal 1
PKG_TOTAL=0
jalankan 2 langkah_index || gagal 2
siapkan_upgrade
jalankan 2 langkah_upgrade || gagal 2
PKG_TOTAL=0
gambar 3 jalan 0
siapkan_pkg git
jalankan 3 langkah_repo || gagal 3
PKG_TOTAL=0
gambar 4 jalan 0
siapkan_pkg python libusb termux-api curl
jalankan 4 langkah_alat || gagal 4
PKG_TOTAL=0
gambar 5 jalan 0
siapkan_pkg python-numpy
jalankan_numpy
jalankan 6 langkah_pyusb || gagal 6
jalankan 7 langkah_adb || gagal 7
jalankan_font
langkah_bar
gambar 9 selesai
# Layar akhir dijaga sampai Enter ditekan: kalau ukurannya berubah, layar digambar ulang.
penjaga_selesai &
PENJAGA_PID=$!
# Reload bar diulang setelah layar selesai muncul, supaya bar baru tampil tanpa menutup Termux.
for i in 1 2 3; do
  sleep 1
  termux-reload-settings >> "$LOG" 2>&1
  echo "bar: reload ulang $i kode $?" >> "$LOG"
done
read -r _
kill "$PENJAGA_PID" 2>/dev/null
wait "$PENJAGA_PID" 2>/dev/null
PENJAGA_PID=""
exec python3 "$HOME/flashmate-tool/flashmate.py"
