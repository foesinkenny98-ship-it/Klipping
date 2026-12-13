# Klipper

Potong video YouTube jadi YouTube Shorts, IG Reels, TikTok, Story, IG Feed, persegi,
atau 16:9, lengkap dengan caption. Lisensi MIT.

## Jalankan di GitHub (tanpa install)
1. Di halaman repo: **Code → Codespaces → Create codespace on main**
2. Tunggu pemasangan selesai (beberapa menit saat pertama kali)
3. Buka tab **PORTS**, klik ikon bola dunia di port **8000**
4. Kalau server tidak jalan, ketik `python app.py` di terminal

Akun GitHub gratis dapat jatah 120 core-jam per bulan (sekitar 60 jam di mesin 2-core).
Setelah selesai, stop codespace di https://github.com/codespaces supaya jatah tidak habis.
Biarkan port tetap **Private**; kalau dibuat Public, siapa pun bisa memakai server kamu.

YouTube sering menolak download dari server seperti Codespaces. Kalau itu terjadi,
pakai pilihan **file video sendiri** (video sendiri bisa diunduh dari YouTube Studio).

## Fitur
- Pilih beberapa bagian video lewat player, render ke beberapa format sekaligus
- Crop (posisi bisa digeser), latar blur, atau bar hitam
- Judul/hook per klip, caption manual, atau ambil subtitle YouTube (ID/EN)
- Atur ukuran, warna, posisi, dan kotak latar caption

## Alternatif: jalankan di komputer sendiri
1. **Python 3.10+** (Windows: centang "Add to PATH" saat instal)
2. **ffmpeg** — Windows: `winget install Gyan.FFmpeg` · macOS: `brew install ffmpeg` · Ubuntu: `sudo apt install ffmpeg`

Deno (dipakai yt-dlp) ikut terpasang lewat `requirements.txt`.

Buka terminal baru setelah instal supaya PATH terbaca.

Lalu:
- Windows: klik dua kali `jalankan.bat`
- macOS/Linux: `./jalankan.sh`

Browser otomatis membuka http://localhost:8000. Hasil video ada di folder `hasil/`.

## Kalau gagal download
YouTube sering berubah. Jalankan ulang skripnya (otomatis update yt-dlp).

## Catatan
- Tidak bisa di-host di GitHub Pages karena butuh Python dan ffmpeg.
- Jangan buka server ke internet tanpa menambah login.
- Pakai hanya untuk video milik sendiri atau yang pemiliknya mengizinkan. Ketentuan
  layanan YouTube membatasi pengunduhan, dan hak cipta tetap berlaku.

## Upload ke GitHub
    git init && git add . && git commit -m "Klipper pertama"
    git branch -M main
    git remote add origin https://github.com/USERNAME/klipper.git
    git push -u origin main
