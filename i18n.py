"""Bahasa tampilan. Mengikuti bahasa perangkat: Indonesia jika bahasa perangkat Indonesia, selain itu English.

Kode tetap menulis teks bahasa Indonesia sebagai kunci. tr() mengganti kunci itu ke English kata per kata
jika bahasa perangkat bukan Indonesia. Kunci yang belum ada di EN tampil bahasa Indonesia.
"""

import os
import re
import subprocess

_bahasa = None


def _getprop(nama):
    try:
        out = subprocess.run(["getprop", nama], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip()


def bahasa():
    """'id' jika bahasa perangkat Indonesia, selain itu 'en'. Dihitung sekali per proses."""
    global _bahasa
    if _bahasa is None:
        _bahasa = "en"
        for nilai in (_getprop("persist.sys.locale"), _getprop("ro.product.locale"),
                      os.environ.get("LC_ALL", ""), os.environ.get("LANG", "")):
            if nilai:
                if re.match(r"(id|in)([-_.@]|$)", nilai, re.IGNORECASE):
                    _bahasa = "id"
                break
    return _bahasa


def tr(teks, **isi):
    if bahasa() == "en":
        teks = EN.get(teks, teks)
    return teks.format(**isi) if isi else teks


EN = {
    # flashmate.py
    "termux-usb tidak ditemukan. Pasang Termux:API dan paket termux-api (lihat README).":
        "termux-usb not found. Install Termux:API and package termux-api (see README).",
    "Hp belum terbaca lewat USB.": "Phone not yet read via USB.",
    "Pastikan hp dalam mode fastboot, kabel OTG terpasang rapat, dan kabelnya bisa mengirim data.":
        "Make sure the phone is in fastboot mode, the OTG cable is firmly plugged in, and the cable can send data.",
    "Pilihan tidak valid.": "Invalid option.",
    "GAGAL: {e}": "FAILED: {e}",
    "Folder paket ROM hasil ekstrak (contoh /sdcard/Download/ROM): ":
        "ROM package folder from extraction (example /sdcard/Download/ROM): ",
    "Folder tidak ditemukan.": "Folder not found.",
    "Tidak ada script flash (flash_all.sh) di folder ini. Pastikan paket sudah diekstrak.":
        "No flash script (flash_all.sh) in this folder. Make sure the package is already extracted.",
    "Script dipilih otomatis: {nama}": "Script selected automatically: {nama}",
    "Memeriksa file (CRC dan vbmeta). Ini bisa lama untuk file besar.":
        "Checking files (CRC and vbmeta). This can take a long time for large files.",
    "GAGAL memeriksa file: {e}": "FAILED to check file: {e}",
    "FLASH DIBLOKIR: ada file korup atau hilang.": "FLASH BLOCKED: there is a corrupt or missing file.",
    "Pemeriksaan selesai. Folder siap dipakai.": "Check finished. Folder ready to use.",
    "Catatan: hasil cek tidak bisa disimpan untuk menu ({e}).":
        "Note: check result cannot be saved for the menu ({e}).",
    "Pilih folder ROM dulu (menu 1).": "Select ROM folder first (menu 1).",
    "Flash tidak bisa dijalankan karena ada file korup atau hilang. Pilih folder ROM lagi.":
        "Flash cannot run because there is a corrupt or missing file. Select ROM folder again.",
    "Flash bisa menghapus data, jadi cadangkan dulu, sebelum melakukan flashing rom. "
    "Selama flashing rom berjalan, hp yang menjalankan Termux tidak boleh mati layarnya, ditutup, "
    "atau ditekan tombolnya.":
        "Flash can erase data, so back up first, before doing rom flashing. "
        "While rom flashing is running, the phone running Termux must not have its screen turned off, "
        "be closed, or have its buttons pressed.",
    "Ketik FLASH untuk flash sungguhan (ketik lain untuk batal): ":
        "Type FLASH for real flash (type anything else to cancel): ",
    "Flash dibatalkan.": "Flash cancelled.",
    "GAGAL": "FAILED",
    "Ukuran": "Size",
    "Alasan": "Reason",
    "Pilih 1 (JALANKAN) untuk coba lagi.": "Choose 1 (RUN) to try again.",
    "Berhasil": "Success",
    "Gagal": "Failed",
    "Kalau partisi ini punya slot A dan B, file hanya ditulis ke slot yang sedang dipakai hp "
    "(contoh: boot_a kalau slot A yang dipakai). Kalau tidak punya slot, file ditulis langsung ke partisi ini.":
        "If this partition has slot A and B, the file is written only to the slot the phone is using "
        "(example: boot_a if slot A is in use). If it has no slots, the file is written directly to this partition.",
    "Isi partisi tujuan akan diganti dengan file ini. Aplikasi tidak memeriksa apakah file ini cocok untuk hp ini, "
    "jadi pastikan filenya benar sebelum lanjut. Kalau file salah, hp bisa gagal menyala, dan aplikasi tidak bisa "
    "mengembalikannya.":
        "The target partition will be replaced with this file. The app does not check whether this file suits this "
        "phone, so make sure the file is correct before continuing. If the file is wrong, the phone may fail to boot, "
        "and the app cannot restore it.",
    "Pilih: ": "Select: ",
    "\nTekan Enter untuk kembali ke menu...": "\nPress Enter to go back to menu...",
    "Pilihan tidak ada.": "Option does not exist.",
    "belum dicek": "not yet checked",
    "Codename": "Codename",
    "Folder": "Folder",
    "Script": "Script",
    "Status": "Status",
    "Serial": "Serial",
    "Batas kiriman hp": "Phone send limit",
    "Antirollback perangkat": "Device antirollback",
    "Status CRC": "CRC status",
    "Sambungkan hp, lalu pilih 1 (CEK FASTBOOT).": "Connect the phone, then choose 1 (CHECK FASTBOOT).",
    "GAGAL: hp dalam mode fastboot tidak ditemukan.": "FAILED: phone not found in fastboot mode.",
    "memeriksa": "checking",
    "Memeriksa file": "Checking files",
    "Keseluruhan": "Overall",
    "Sedang": "In progress",
    "Sudah": "Done",
    "Selesai": "Done",
    "Total": "Total",
    "File": "File",
    "Perangkat": "Device",
    "Mohon tunggu. Jangan tutup Termux.": "Please wait. Do not close Termux.",
    "{ke} dari {total} file": "{ke} of {total} files",
    "Flash ROM": "Flash ROM",
    "{n} dari {m} langkah": "{n} of {m} steps",
    "bagian {a} dari {b}": "part {a} of {b}",
    "menyiapkan": "preparing",
    "CRC pada batas perangkat": "CRC on device limit",
    "Berkas": "File",
    "(bagian) daftar · hp": "(parts) list · phone",
    "Harap tunggu sampai selesai. Jangan tutup Termux.": "Please wait until finished. Do not close Termux.",
    "Cocok": "Match",
    "Korup": "Corrupt",
    "Hilang": "Missing",
    "Tidak bisa dipastikan": "Cannot be verified",
    "DIBLOKIR: file korup/hilang": "BLOCKED: file corrupt/missing",
    "siap": "ready",
    "PILIH FOLDER ROM": "CHOOSE ROM FOLDER",
    "CEK FASTBOOT": "CHECK FASTBOOT",
    "Kembali": "Back",
    "KIRIM FILE": "SEND FILE",
    "Keluar": "Exit",
    "Keluar.": "Exit.",
    "Perintah worker tidak dikenal.": "Worker command not known.",
    "Codename: {kode}": "Codename: {kode}",
    "Serial: {serial}": "Serial: {serial}",
    "Batas kiriman hp: {batas}": "Phone send limit: {batas}",
    "Antirollback perangkat: {anti}": "Device antirollback: {anti}",
    "Status CRC: {status}": "CRC status: {status}",
    "aktif": "active",
    "tidak aktif": "not active",
    "Script flash (flash_all.sh) tidak ditemukan.": "Flash script (flash_all.sh) not found.",
    "Rencana tidak dijalankan karena ada error di atas.": "Plan not run because there is an error above.",
    # fbusb.py
    "Izin USB tidak ada. Jalankan lewat menu flashmate.py, bukan langsung.":
        "USB permission missing. Run through the flashmate.py menu, not directly.",
    "libusb tidak ditemukan. Pasang paket libusb (lihat README).":
        "libusb not found. Install package libusb (see README).",
    "pyusb tidak melihat perangkat USB. Cabut dan pasang ulang kabel OTG, lalu coba lagi.":
        "pyusb does not see a USB device. Unplug and plug in the OTG cable again, then try again.",
    "Ada perangkat USB, tetapi bukan mode fastboot. Pastikan hp sudah masuk mode fastboot.":
        "There is a USB device, but not in fastboot mode. Make sure the phone has entered fastboot mode.",
    "Interface fastboot tidak punya endpoint bulk.": "Fastboot interface has no bulk endpoint.",
    "Gagal mengklaim interface USB: {e}": "Failed to claim USB interface: {e}",
    "Perintah terlalu panjang.": "Command too long.",
    "Gagal kirim perintah ke perangkat (USB putus?).": "Failed to send command to device (USB disconnected?).",
    "Tidak ada respon dari perangkat (timeout atau USB putus).":
        "No response from device (timeout or USB disconnected).",
    "Respon DATA tidak valid.": "DATA response not valid.",
    "Respon tidak dikenal: {s}": "Response not known: {s}",
    "Bootloader tidak siap menerima data.": "Bootloader not ready to receive data.",
    "Ukuran data tidak cocok (bootloader {bootloader}, kirim {kirim}).":
        "Data size does not match (bootloader {bootloader}, send {kirim}).",
    "Data sumber habis lebih cepat dari ukurannya.": "Source data ran out faster than its size.",
    "Gagal kirim data ke perangkat (USB putus?).": "Failed to send data to device (USB disconnected?).",
    "Gagal kirim data ke perangkat ({n} dari {want} byte).":
        "Failed to send data to device ({n} of {want} bytes).",
    "Bootloader menolak max-download-size ({e}). Flash dibatalkan karena batas kiriman tidak diketahui. "
    "Untuk hp ini, coba cara manual lewat fastboot di Termux.":
        "Bootloader rejects max-download-size ({e}). Flash cancelled because the send limit is not known. "
        "For this phone, try the manual way through fastboot in Termux.",
    "Perangkat tidak memberi jawaban untuk max-download-size ({e}). "
    "Bisa juga karena USB terputus: hubungkan ulang lalu coba lagi. Flash dibatalkan.":
        "Device gives no answer for max-download-size ({e}). "
        "It could also be because USB disconnected: connect again, then try again. Flash cancelled.",
    "kosong": "empty",
    "max-download-size tidak bisa dibaca sebagai 0x... (jawaban: {shown}). "
    "Flash dibatalkan karena batas kiriman tidak diketahui. "
    "Untuk hp ini, coba cara manual lewat fastboot di Termux.":
        "max-download-size cannot be read as 0x... (answer: {shown}). "
        "Flash cancelled because the send limit is not known. "
        "For this phone, try the manual way through fastboot in Termux.",
    # romplan.py
    "Script {script} tidak ditemukan": "Script {script} not found",
    "Baris script tidak dikenali: {line}": "Script line not recognized: {line}",
    "Script tidak punya pengecekan codename, flash diblokir": "Script has no codename check, flash blocked",
    "Codename perangkat tidak terbaca, flash diblokir": "Device codename not readable, flash blocked",
    "Codename tidak cocok: paket untuk '{pattern}', perangkat '{product}'":
        "Codename does not match: package for '{pattern}', device '{product}'",
    "Antirollback perangkat ({anti}) lebih tinggi dari paket ({cur}), flash diblokir":
        "Device antirollback ({anti}) higher than package ({cur}), flash blocked",
    "File {file} untuk {part} tidak ada di paket": "File {file} for {part} does not exist in package",
    "Pemotongan file cocok dengan daftar pemeriksa CRC paket (batas perangkat {batas}). "
    "Daftar dikirim, bootloader ikut memeriksa.":
        "File splitting matches the package CRC checker list (device limit {batas}). "
        "List sent, bootloader also checks.",
    "Paket: {rom}": "Package: {rom}",
    "Skrip: {script}": "Script: {script}",
    "Perangkat: {product} (serial {serial})": "Device: {product} (serial {serial})",
    "TIDAK BISA DIJALANKAN:": "CANNOT BE RUN:",
    "CATATAN:": "NOTES:",
    "Langkah ({n}):": "Steps ({n}):",
    "Total file yang dikirim: {total}": "Total file sent: {total}",
    "{label} GAGAL: {e}": "{label} FAILED: {e}",
    "   Gagal, dilewati (script asli juga tidak mengecek langkah ini): {e}":
        "   Failed, skipped (the original script also does not check this step): {e}",
    "Ukuran file untuk {part} tidak terbaca": "File size for {part} not readable",
    "   1 bagian, dikirim apa adanya ({size})": "   1 part, sent as is ({size})",
    "   {n} bagian, batas tiap bagian {batas}": "   {n} parts, limit per part {batas}",
    "   Kirim bagian {i}/{n} ({size})": "   Send part {i}/{n} ({size})",
    "{tag} Partisi {part} bertipe '{t}', tidak dihapus": "{tag} Partition {part} has type '{t}', not erased",
    "{tag} {desc}": "{tag} {desc}",
    "{tag} {desc} (tipe {t})": "{tag} {desc} (type {t})",
    "{tag} {desc} ({ukuran})": "{tag} {desc} ({ukuran})",
    "Semua langkah selesai.": "All steps finished.",
    # romscript.py
    "Hapus partisi {part}": "Erase partition {part}",
    "Hapus partisi {part} (hanya jika tipenya {tipe})": "Erase partition {part} (only if its type is {tipe})",
    " atau ": " or ",
    "Tulis {part} dari {file}": "Write {part} from {file}",
    " (hanya jika CRC aktif)": " (only if CRC is active)",
    "Pilih slot aktif {slot}": "Select active slot {slot}",
    "Perintah oem {cmd}": "Oem command {cmd}",
    "Reboot perangkat": "Reboot device",
    # verify.py
    "batas pemotongan tidak ada di paket (flash_gen_crc_list.py), daftar sparse tidak bisa dibandingkan":
        "split limit is missing from the package (flash_gen_crc_list.py), sparse list cannot be compared",
    "kepala file sparse tidak dikenali": "sparse file header not recognized",
    "ukuran blok sparse tidak wajar": "sparse block size not reasonable",
    "file terpotong": "file truncated",
    "isi chunk tidak sesuai ukurannya": "chunk content does not match its size",
    "chunk sparse tidak valid": "sparse chunk not valid",
    "jenis chunk sparse tidak dikenal": "sparse chunk type not known",
    "pecahan sparse tidak bisa dihitung": "sparse fraction cannot be calculated",
    "jumlah bagian sparse tidak wajar": "sparse part count not reasonable",
    "ukuran file 0": "file size 0",
    "tidak bisa dibaca: {e}": "cannot be read: {e}",
    "{n} bagian": "{n} parts",
    "Checksum.ini; bagian sparse dihitung {g}, di daftar {e}, sama {same}":
        "Checksum.ini; sparse parts counted {g}, in list {e}, same {same}",
    "file tidak ada di paket": "file does not exist in package",
    "cocok": "match",
    "isi tidak sama dengan crclist.txt": "content not same as crclist.txt",
    "bagian {shown} dari {n} tidak sama dengan sparsecrclist.txt":
        "part {shown} of {n} not same as sparsecrclist.txt",
    "cocok (Checksum.ini)": "match (Checksum.ini)",
    "isi tidak sama dengan Checksum.ini": "content not same as Checksum.ini",
    "cocok (vbmeta)": "match (vbmeta)",
    "isi tidak sama dengan vbmeta.img": "content not same as vbmeta.img",
    "paket ini tidak punya daftar pembanding": "this package has no comparison list",
    "tidak bisa dibandingkan dengan daftar paket ini": "cannot be compared with this package's list",
    "tidak ada di daftar pembanding": "not in comparison list",
    "{short} cocok ({how})": "{short} match ({how})",
    "{file} KORUP: {note}": "{file} CORRUPT: {note}",
    "{file} HILANG": "{file} MISSING",
    "Selesai: {ok} cocok, {korup} korup, {hilang} hilang, {pasti} tidak bisa dipastikan":
        "Finished: {ok} match, {korup} corrupt, {hilang} missing, {pasti} cannot be confirmed",
    # sparse.py
    "Header sparse image rusak.": "Sparse image header damaged.",
    "File habis saat membaca chunk sparse.": "File ended while reading sparse chunk.",
    "Ukuran chunk sparse tidak valid.": "Sparse chunk size not valid.",
    "Ukuran chunk FILL tidak valid.": "FILL chunk size not valid.",
    "Tipe chunk tidak dikenal: {ctype}": "Chunk type not known: {ctype}",
    "File habis saat melewati data.": "File ended while skipping data.",
    "max-download-size perangkat terlalu kecil untuk gambar ini.":
        "Device max-download-size too small for this image.",
    # cek_usb.py
    "Cek di dalam termux-usb": "Check inside termux-usb",
    "Izin USB (TERMUX_USB_FD)": "USB permission (TERMUX_USB_FD)",
    "TERMUX_USB_FD kosong. Jalankan skrip tanpa --worker.":
        "TERMUX_USB_FD empty. Run the script without --worker.",
    "izin USB diterima": "USB permission received",
    "pyusb melihat perangkat": "pyusb sees device",
    "pyusb belum terpasang. Jalankan: pip install pyusb": "pyusb not yet installed. Run: pip install pyusb",
    "libusb tidak ditemukan. Pasang paket libusb.": "libusb not found. Install package libusb.",
    "pyusb tidak melihat perangkat. Cabut dan pasang ulang kabel OTG.":
        "pyusb does not see device. Unplug and plug in the OTG cable again.",
    "{n} perangkat terlihat": "{n} devices visible",
    "Interface fastboot": "Fastboot interface",
    "interface fastboot ditemukan": "fastboot interface found",
    "Baca data hp (hanya membaca)": "Read phone data (read only)",
    "data hp terbaca": "phone data read",
    "Batas kiriman: {batas} byte": "Send limit: {batas} byte",
    "Antirollback: {anti}": "Antirollback: {anti}",
    "Cek koneksi USB hp dalam mode fastboot": "Check USB connection of phone in fastboot mode",
    "termux-usb tidak ditemukan. Pasang Termux:API dan paket termux-api.":
        "termux-usb not found. Install Termux:API and package termux-api.",
    "termux-usb ada": "termux-usb present",
    "pyusb terpasang": "pyusb installed",
    "Perangkat USB yang terbaca Termux": "USB devices read by Termux",
    "termux-usb tidak melihat perangkat.": "termux-usb does not see device.",
    "Cek: hp dalam mode fastboot, kabel OTG terpasang rapat, dan kabelnya bisa transfer data.":
        "Check: phone in fastboot mode, OTG cable firmly plugged in, and the cable can transfer data.",
    "Ada lebih dari satu perangkat USB terhubung. Cabut yang lain, sisakan hp, lalu jalankan cek ini lagi.":
        "More than one USB device is connected. Unplug the others, keep only the phone, then run this check again.",
    "perangkat terbaca": "device read",
    "Izin USB": "USB permission",
    "Layar akan minta izin USB. Pilih izinkan.": "Screen will ask for USB permission. Choose allow.",
    "GAGAL: {pesan}": "FAILED: {pesan}",
    "tidak bisa dihitung": "cannot be counted",
    "{file}: daftar paket {expected} bagian, perangkat ini {mine}":
        "{file}: package list {expected} parts, this device {mine}",
    # flashmate.py (menu FLASH FASTBOOT ROM)
    "Dicari di": "Searched in",
    "penyimpanan HP": "phone storage",
    "Folder ROM": "ROM folder",
    "{n} ditemukan": "{n} found",
    "Tidak ada folder ROM di penyimpanan HP. Folder ROM harus berisi folder images dan flash_all.sh. "
    "Ekstrak paket ROM dulu, lalu pilih 1 lagi.":
        "No ROM folder in phone storage. A ROM folder must contain an images folder and flash_all.sh. "
        "Extract the ROM package first, then choose 1 again.",
    "Folder tidak ditemukan. Pilihan folder sebelumnya dihapus. Pilih folder ROM lagi.":
        "Folder not found. The previous folder choice was removed. Choose the ROM folder again.",
    "Akses penyimpanan HP belum ada. Jalankan ulang perintah awal, lalu izinkan akses penyimpanan.":
        "Phone storage access is not set up yet. Run the first command again, then allow storage access.",
    "HP belum dicek. Sambungkan HP dalam mode fastboot, lalu pilih 1 (CEK FASTBOOT).":
        "Phone not checked yet. Connect the phone in fastboot mode, then choose 1 (CHECK FASTBOOT).",
    "Perangkat berbeda dari hasil cek. Flash diblokir. Pilih 1 untuk CEK FASTBOOT lagi, lalu jalankan ulang.":
        "Device differs from the check result. Flash blocked. Choose 1 to CHECK FASTBOOT again, then run again.",
    "JALANKAN dimatikan sampai folder ROM dipilih lagi (menu 1).":
        "RUN is disabled until the ROM folder is chosen again (menu 1).",
    "Lanjutkan flash? (y/n) [n]: ": "Continue flash? (y/n) [n]: ",
    "DIBLOKIR: rencana error": "BLOCKED: plan error",
    "Tekan Enter untuk kembali ke menu...": "Press Enter to go back to menu...",
    "Tekan Enter untuk kembali ke menu utama...": "Press Enter to go back to the main menu...",
    "Ada lebih dari satu perangkat USB terhubung. Cabut yang lain, sisakan hp, lalu pilih 1 lagi.":
        "More than one USB device is connected. Unplug the others, keep only the phone, then choose 1 again.",
    "Sisakan hp saja, lalu pilih 1 (CEK FASTBOOT).": "Keep only the phone, then choose 1 (CHECK FASTBOOT).",
    "GAGAL: izin USB belum diberikan.": "FAILED: USB permission not given.",
    "Pilih 1 (CEK FASTBOOT), lalu tekan Oke pada popup.":
        "Choose 1 (CHECK FASTBOOT), then press OK on the popup.",
    "Cabut dan pasang ulang kabel OTG, pastikan hp dalam mode fastboot, lalu pilih 1 (CEK FASTBOOT).":
        "Unplug and plug back in the OTG cable, make sure the phone is in fastboot mode, then choose 1 (CHECK FASTBOOT).",
    "Menunggu izin USB...": "Waiting for USB permission...",
    "Tekan Oke atau Izinkan pada popup. Batas waktu {d} detik.":
        "Press OK or Allow on the popup. Time limit {d} seconds.",
    "GAGAL: hp tidak menjawab perintah fastboot.": "FAILED: phone did not answer the fastboot command.",
    "Hp masih dalam mode fastboot, tetapi tidak membalas. Pilih 1 untuk coba lagi. Rincian langkah ada di usb.log.":
        "The phone is still in fastboot mode but does not reply. Choose 1 to try again. Step details are in usb.log.",
    "Hp tidak menjawab perintah fastboot.": "The phone did not answer the fastboot command.",
    "Catatan: log tidak bisa dibuat sebagai file ({e}).": "Note: the log could not be created as a file ({e}).",
    "terlalu banyak file dengan nama yang sama": "too many files with the same name",
    "Log disimpan ke: {jalur}": "Log saved to: {jalur}",
    "{label} GAGAL: {e}": "{label} FAILED: {e}",
    "Hp belum selesai di-flash.": "The phone has not finished flashing.",
    "CRC TIDAK DIKIRIM: {daftar}": "CRC NOT SENT: {daftar}",
    "Sebab: jumlah bagian tidak cocok dengan daftar": "Reason: number of parts does not match the list",
    "CRC pada batas perangkat {batas}:": "CRC at device limit {batas}:",
    "{file}  daftar {expected} bagian · hp {mine} bagian": "{file}  list {expected} parts · phone {mine} parts",
    "Flash tetap jalan. Bootloader tidak cek tiap bagian saat flash.":
        "Flash continues. Bootloader does not check each part during flash.",
    "Batas kiriman": "Send limit",
    "Antirollback": "Antirollback",
    "CRC": "CRC",
    "baris": "lines",
    "Pasang ulang kabel OTG dengan rapat, lalu pilih 1 (CEK FASTBOOT).":
        "Plug the OTG cable back in firmly, then choose 1 (CHECK FASTBOOT).",
    "Untuk flash dari awal, buka menu ini lagi: pilih 1 (CEK FASTBOOT), lalu 1 (PILIH FOLDER ROM), lalu 1 (JALANKAN).":
        "To flash from the beginning, open this menu again: choose 1 (CHECK FASTBOOT), then 1 (CHOOSE ROM FOLDER), then 1 (RUN).",
    # ADB SIDELOAD (adbsideload.py dan bagian ADB di flashmate.py)
    "Ada perangkat USB, tetapi belum dalam mode ADB sideload. Di hp pilih Apply update → Apply from ADB, lalu pilih 1 lagi.":
        "There is a USB device, but it is not in ADB sideload mode yet. On the phone choose Apply update → Apply from ADB, then choose 1 again.",
    "Gagal kirim ke perangkat (USB putus?).": "Failed to send to the device (USB disconnected?).",
    "Gagal kirim ke perangkat ({n} dari {m} byte). USB putus?": "Failed to send to the device ({n} of {m} bytes). USB disconnected?",
    "Gagal membaca zip pada blok {index}.": "Failed to read the zip at block {index}.",
    "Interface ADB tidak punya endpoint bulk.": "The ADB interface has no bulk endpoint.",
    "Panjang pesan ADB tidak valid.": "Invalid ADB message length.",
    "Perangkat meminta blok di luar ukuran file.": "The device asked for a block outside the file size.",
    "Perangkat meminta otorisasi ADB. Sideload tidak bisa dilanjutkan.": "The device asks for ADB authorization. Sideload cannot continue.",
    "Perangkat menutup koneksi saat transfer.": "The device closed the connection during transfer.",
    "Perangkat menutup koneksi sebelum transfer selesai.": "The device closed the connection before the transfer finished.",
    "Permintaan blok tidak dikenal: {nilai}": "Unknown block request: {nilai}",
    "Pesan ADB rusak dari perangkat.": "Corrupt ADB message from the device.",
    "Recovery membatalkan sideload.": "Recovery cancelled the sideload.",
    "Recovery menolak sideload. Pastikan hp target di recovery dan sudah memilih Apply from ADB.":
        "Recovery refused the sideload. Make sure the phone is in recovery and Apply from ADB is selected.",
    "Ukuran zip tidak valid (file kosong).": "The zip size is not valid (empty file).",
    "pyusb tidak melihat perangkat USB. Pastikan kabel terpasang, lalu pilih 1 lagi.":
        "pyusb does not see any USB device. Make sure the cable is connected, then choose 1 again.",
    "Ada lebih dari satu perangkat USB terhubung. Sisakan hp saja, lalu pilih 1 lagi.":
        "More than one USB device is connected. Leave only the phone connected, then choose 1 again.",
    "Hp belum terbaca lewat USB. Pastikan hp sudah di recovery dan kabel terpasang, lalu pilih 1 lagi.":
        "The phone is not read over USB yet. Make sure it is in recovery and the cable is connected, then choose 1 again.",
    "izin USB belum diberikan. Pilih 1 (cek ADB sideload), lalu tekan Oke pada popup.":
        "USB permission not given yet. Choose 1 (check ADB sideload), then press Allow on the popup.",
    "proses berhenti sebelum selesai. Pilih 1 untuk coba lagi.": "the process stopped before it finished. Choose 1 to try again.",
    "CEK ADB SIDELOAD": "CHECK ADB SIDELOAD",
    "PILIH FILE ZIP": "PICK ZIP FILE",
    "PILIH ZIP BERIKUTNYA": "PICK NEXT ZIP",
    "JALANKAN": "RUN",
    "KIRIM ZIP": "SEND ZIP",
    "kirim": "send",
    "Perangkat ADB siap. Pilih zip, lalu tekan JALANKAN.": "ADB device is ready. Pick a zip, then press RUN.",
    "Peringatan: file ini tidak terbaca sebagai zip.": "Warning: this file does not look like a zip.",
    "Pilih file zip dulu.": "Pick a zip file first.",
    "Tidak ada file zip di penyimpanan HP. Simpan zip dulu, lalu pilih 1 lagi.":
        "No zip file in phone storage. Save a zip first, then choose 1 again.",
    "File zip": "Zip files",
    "Perangkat ADB": "ADB device",
    "belum dipilih": "not picked yet",
    "belum dikirim": "not sent yet",
    "pengiriman": "sending",
    "Waktu": "Time",
    "Zip Terkirim": "Zip Sent",
    "Selesai dalam": "Finished in",
    "Berhenti setelah": "Stopped after",
    "Langkah di : ": "Steps on : ",
    "perangkat": "device",
    "Proses mengirim file ke {label}": "Sending the file to {label}",
    "Gagal membaca zip: {e}": "Failed to read the zip: {e}",
    "Tanpa MindTheGApps :": "Without MindTheGApps :",
    "Pasang MindTheGApps :": "Install MindTheGApps :",
    "Di sini :": "Here :",
    "Jika ditanya install paket tambahan :": "If asked to install additional packages :",
    "pilih No": "choose No",
    "Lalu :": "Then :",
    "Di recovery pilih: Factory reset, lalu konfirmasi (hanya untuk pemasangan rom pertama)":
        "In recovery choose: Factory reset, then confirm (only for the first rom install)",
    'Selanjutnya pasang kabel, ketuk notifikasi "Mengisi daya perangkat ini", lalu pilih: "pengisian daya terbalik".':
        'Next connect the cable, tap the "Charging this device" notification, then choose: "reverse charging".',
    "Lalu pilih: Apply update → Apply from ADB": "Then choose: Apply update → Apply from ADB",
    "Kembali ke sini, tekan {cek} (setujui popup izin USB jika muncul), lalu {pilih}, lalu {jalankan}, lihat log di bawah.":
        "Come back here, press {cek} (approve the USB popup if it appears), then {pilih}, then {jalankan}, and check the log below.",
    'Ketuk notifikasi "Mengisi daya perangkat ini", lalu pilih: "pengisian daya terbalik"':
        'Tap the "Charging this device" notification, then choose: "reverse charging"',
    "Di {label} (recovery), pilih Apply update → Apply from ADB": "On {label} (recovery), choose Apply update → Apply from ADB",
    "Di sini, tekan {cek} (setujui popup izin USB jika muncul), lalu {pilih}, lalu {jalankan}":
        "Here, press {cek} (approve the USB popup if it appears), then {pilih}, then {jalankan}",
    'Saat di {label} muncul "Install anyway?", pilih Yes': 'When {label} shows "Install anyway?", choose Yes',
    'MindTheGApps sudah terkirim. Pastikan di layar {label} ada tulisan "Install completed with status 0", lalu ikuti langkah di {label} di atas.':
        'MindTheGApps has been sent. Make sure the {label} screen shows "Install completed with status 0", then follow the steps on {label} above.',
    'Zip sudah terkirim. Pastikan di layar {label} ada tulisan "Install completed with status 0", lalu ikuti langkah di {label} di atas.':
        'Zip has been sent. Make sure the {label} screen shows "Install completed with status 0", then follow the steps on {label} above.',
    'menunggu {label} memproses file... Jika di layar {label} muncul "Install anyway?", No atau Yes, pilih Yes. Jika di layar {label} tidak memunculkan "Install anyway?", No atau Yes, tapi di layar {label} langsung muncul tulisan "Install completed with status 0", langsung Reboot system now.':
        'waiting for {label} to process the file... If {label} shows "Install anyway?", No or Yes, choose Yes. If {label} does not show "Install anyway?", No or Yes, but {label} immediately shows "Install completed with status 0", go straight to Reboot system now.',
    'menunggu {label} memproses file... Jika di layar {label} muncul pilihan Yes atau No, pilih No.':
        'waiting for {label} to process the file... If {label} shows a Yes or No choice, choose No.',
    # ---------- FLASH FILE IMG ----------
    'belum diisi': 'not set yet',
    'tidak terbaca': 'not readable',
    'Nama produk USB: {nama}': 'USB product name: {nama}',
    'Flash {b} ke {p} {n}%': 'Flash {b} to {p} {n}%',
    'Detail lengkap: {f}': 'Full details: {f}',
    'HP siap. Isi nama partisi, lalu pilih file .img.': 'Device ready. Enter the partition name, then choose the .img file.',
    'CEK FASTBOOT': 'CHECK FASTBOOT',
    'NAMA PARTISI': 'PARTITION NAME',
    'PILIH FILE .IMG': 'CHOOSE .IMG FILE',
    'tidak ada': 'none',
    'FLASH FILE LAIN': 'FLASH ANOTHER FILE',
    'REBOOT PERANGKAT': 'REBOOT DEVICE',
    'penyimpanan utama': 'main storage',
    'Tidak ada file .img di penyimpanan HP. Simpan file dulu, lalu pilih 3 lagi.': 'No .img file in phone storage. Save a file first, then choose 3 again.',
    'Ketik sendiri': 'Type it yourself',
    'contoh: vbmeta, super, boot_a': 'example: vbmeta, super, boot_a',
    'Nama partisi tidak valid. Pakai huruf kecil, angka, atau garis bawah, contoh: boot': 'Invalid partition name. Use lowercase letters, numbers, or underscore, example: boot',
    'Nama partisi: ': 'Partition name: ',
    'Flash {f} ke partisi {p} di hp {c}?': 'Flash {f} to partition {p} on device {c}?',
    'Isi partisi ini akan diganti dengan file ini.': 'This partition will be replaced with this file.',
    'HP belum dicek. Pilih 1 (CEK FASTBOOT) dulu.': 'Device not checked yet. Choose 1 (CHECK FASTBOOT) first.',
    'Nama partisi belum diisi. Pilih 2 (NAMA PARTISI) dulu.': 'Partition name not set. Choose 2 (PARTITION NAME) first.',
    'File .img belum dipilih. Pilih 3 (PILIH FILE .IMG) dulu.': 'No .img file chosen. Choose 3 (CHOOSE .IMG FILE) first.',
    'File .img tidak ada lagi. Pilih 3 (PILIH FILE .IMG) lagi.': 'The .img file no longer exists. Choose 3 (CHOOSE .IMG FILE) again.',
    'Lanjutkan? (y/n): ': 'Continue? (y/n): ',
    'Perangkat tidak punya slot A/B, nama partisi dipakai apa adanya': 'Device has no A/B slots, partition name used as is',
    'Slot aktif tidak terbaca dari perangkat. Flash dibatalkan.': 'Active slot could not be read from the device. Flash cancelled.',
    'Partisi {p} tidak punya slot, nama dipakai apa adanya': 'Partition {p} has no slot, name used as is',
    'Codename atau serial tidak terbaca. Flash diblokir.': 'Codename or serial could not be read. Flashing is blocked.',
    'Perangkat berbeda dari hasil CEK FASTBOOT. Flash diblokir. Pilih 1 (CEK FASTBOOT) lagi, lalu jalankan ulang.': 'The device differs from the CHECK FASTBOOT result. Flashing is blocked. Choose 1 (CHECK FASTBOOT) again, then run again.',
    'Hp tidak menjawab. Pastikan hp dalam mode fastboot, lalu pilih 1 (CEK FASTBOOT) lagi.': 'The device does not respond. Make sure it is in fastboot mode, then choose 1 (CHECK FASTBOOT) again.',
    'Memeriksa perangkat...': 'Checking device...',
    'Tujuan: {p} (slot aktif: {s})': 'Target: {p} (active slot: {s})',
    'Selesai: {p} sudah ditulis.': 'Done: {p} has been written.',
    'Ukuran partisi {p} tidak terbaca, pengecekan ukuran dilewati': 'Size of partition {p} could not be read, size check skipped',
    'File ({f}) lebih besar dari partisi {p} ({s})': 'File ({f}) is larger than partition {p} ({s})',
    'Ukuran file {f} muat di partisi {p} ({s})': 'The file size {f} fits in partition {p} ({s})',
    'Perintah reboot dikirim.': 'Reboot command sent.',
    'Gagal membaca file: {e}': 'Failed to read file: {e}',
    'Hp belum terbaca lewat USB. Pastikan hp dalam mode fastboot dan kabel terpasang, lalu coba lagi.': 'The device is not read over USB. Make sure it is in fastboot mode and the cable is connected, then try again.',
    'Ada lebih dari satu perangkat USB terhubung. Sisakan hp saja, lalu coba lagi.': 'More than one USB device is connected. Leave only the phone connected, then try again.',
    'izin USB belum diberikan. Coba lagi, lalu tekan Oke pada popup.': 'USB permission has not been granted. Try again, then press Oke on the popup.',
    'proses berhenti sebelum selesai. Coba lagi.': 'the process stopped before it finished. Try again.',
    'Partisi': 'Partition',
    'Slot aktif': 'Active slot',
    'Nama partisi': 'Partition name',
    'Sekarang': 'Current',
    'File .img': '.img file',
    # KIRIM FILE (menu 4, flashmate.py)
    "Belum terhubung": "Not connected",
    "Sebelum pilih 1, di hp penerima:": "Before choosing 1, on the receiving phone:",
    "Aktifkan USB debugging (Opsi pengembang).": "Turn on USB debugging (Developer options).",
    "Sambungkan kabel OTG dari hp penerima ke hp ini, pastikan hp penerima harus dalam mengisi daya.":
        "Connect the OTG cable from the receiving phone to this phone, make sure the receiving phone is charging.",
    'Setelah pilih 1, di hp penerima jika muncul popup "Izinkan debugging USB", pilih Oke.':
        'After choosing 1, on the receiving phone, if the "Allow USB debugging" popup appears, choose Oke.',
    "CEK PERANGKAT ADB": "CHECK ADB DEVICE",
    "Siap": "Ready",
    "Mengirim": "Sending",
    "Kecepatan": "Speed",
    "Kecepatan rata-rata": "Average speed",
    "Jangan cabut kabel OTG sampai layar ini selesai.": "Do not unplug the OTG cable until this screen finishes.",
    "Batal: tekan Ctrl+C.": "Cancel: press Ctrl+C.",
    "File yang ada:": "Files available:",
    "(tidak ada file di folder Download)": "(no files in Download folder)",
    "Ketik 1,3 untuk banyak file, lalu Enter.": "Type 1,3 for several files, then Enter.",
    "Folder Download belum bisa dibaca. Jalankan termux-setup-storage dulu.":
        "Download folder cannot be read yet. Run termux-setup-storage first.",
    "Ketik nama file saja, tanpa folder.": "Type the file name only, without a folder.",
    "File itu tidak ada di folder Download.": "That file is not in the Download folder.",
    "adb belum terpasang. Jalankan setup.sh dulu.": "adb is not installed. Run setup.sh first.",
    "Izinkan USB debugging di hp penerima, lalu cek lagi.": "Allow USB debugging on the receiving phone, then check again.",
    "Izinkan USB debugging di hp penerima, lalu coba lagi.": "Allow USB debugging on the receiving phone, then try again.",
    "Sambungan ke hp penerima putus. Cek kabel OTG, lalu coba lagi.":
        "Connection to the receiving phone was lost. Check the OTG cable, then try again.",
    "Ruang penyimpanan di hp penerima tidak cukup.": "Not enough storage space on the receiving phone.",
    "Pengiriman gagal. Cek kabel OTG dan hp penerima, lalu coba lagi.":
        "Sending failed. Check the OTG cable and the receiving phone, then try again.",
    "Pengiriman dibatalkan.": "Sending cancelled.",
    "File berhasil dikirim": "File sent successfully",
    "Lokasi di hp penerima: {tujuan}": "Location on the receiving phone: {tujuan}",
    "Kirim file berikutnya": "Send next file",
    "{ok} dari {total} file terkirim": "{ok} of {total} files sent",
    # status flash (flashmate.py, _baris_status_ringkas) dan pesan berhenti/batal
    "flash berjalan": "flash running",
    "selesai": "finished",
    "kode": "code",
    "GAGAL: Flashmate berhenti sebelum flash dimulai (kode {kode}).":
        "FAILED: Flashmate stopped before flash started (code {kode}).",
    "GAGAL: Flashmate berhenti sebelum selesai.": "FAILED: Flashmate stopped before finishing.",
    "Flash dibatalkan karena log tidak bisa dibuat.": "Flash cancelled because the log could not be created.",
    # adbsideload.py dan fontunduh.py
    "pustaka libusb tidak siap": "libusb library not ready",
    "fungsi {nama} tidak ada": "function {nama} does not exist",
    "handle perangkat kosong": "device handle is empty",
    "alokasi transfer gagal": "transfer allocation failed",
    "server tidak mendukung unduhan sebagian": "server does not support partial download",
    "ukuran font tidak sesuai": "font size does not match",
    "gagal: {e}": "failed: {e}",
    # FLASH FASTBOOT ROM (flashmate.py, bingkai 40 kolom)
    "Tekan Oke atau Izinkan pada popup.": "Press OK or Allow on the popup.",
    "Batas waktu {d} detik.": "Time limit {d} seconds.",
    "Tidak ada folder ROM di penyimpanan HP. Folder ROM harus berisi folder images dan flash_all.sh. "
    "Ekstrak paket ROM dulu, lalu pilih PILIH FOLDER ROM lagi.":
        "No ROM folder in phone storage. A ROM folder must contain an images folder and flash_all.sh. "
        "Extract the ROM package first, then choose CHOOSE ROM FOLDER again.",
    "Lanjutkan flash?": "Continue flash?",
    "Tidak": "No",
    "Ya": "Yes",
    "Untuk flash dari awal, buka menu ini lagi: pilih CEK FASTBOOT, lalu PILIH FOLDER ROM, lalu JALANKAN.":
        "To flash from the start, open this menu again: choose CHECK FASTBOOT, then CHOOSE ROM FOLDER, then RUN.",
    "Log disimpan ke:": "Log saved to:",
    "Tulisan terlalu besar. Perkecil tulisan dengan cubit, lalu layar akan digambar ulang otomatis.":
        "Text is too big. Pinch to make it smaller, and the screen will redraw by itself.",
}
