#!/bin/sh
# Pemasangan awal Flashmate-Tool di Termux.
# Dijalankan dari README: sh flashmate-tool/setup.sh
set -e

# Ganti mirror ke Cloudflare karena mirror default di hp ini lambat
printf 'deb https://packages-cf.termux.dev/apt/termux-main stable main\n' > "$PREFIX/etc/apt/sources.list"

pkg update -y
pkg upgrade -y
pkg install -y python libusb termux-api python-cryptography curl unzip
pip install pyusb

if [ ! -f ~/.termux/font.ttf ]; then
  mkdir -p ~/.termux
  curl -fL -o ~/jbm.zip https://github.com/ryanoasis/nerd-fonts/releases/latest/download/JetBrainsMono.zip
  unzip -o -j ~/jbm.zip "JetBrainsMonoNerdFont-Regular.ttf" -d ~/.termux
  mv ~/.termux/JetBrainsMonoNerdFont-Regular.ttf ~/.termux/font.ttf
  rm -f ~/jbm.zip
  termux-reload-settings
fi

echo "Pemasangan selesai."
