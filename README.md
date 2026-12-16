# pullab

CLI untuk melihat sekaligus, di banyak repo GitLab (gitlab.com atau self-hosted):
tag terbaru, commit, versi yang ditulis di pesan commit, serta versi React/Next.js.
Hasilnya tampil sebagai tabel di terminal dan bisa diekspor ke Excel.

## 1. Install

macOS / Linux:
```sh
curl -fsSL https://pullab.rdev.web.id/pullab/install.sh | sh
```

Windows (PowerShell):
```powershell
irm https://pullab.rdev.web.id/pullab/install.ps1 | iex
```

Tidak perlu Python. Installer mengunduh build mandiri (±9 MB) untuk macOS (Apple Silicon/Intel),
Linux (x64/arm64) atau Windows (x64) ke `~/.local/share/pullab` (Windows: `%LOCALAPPDATA%\pullab`)
dan menyediakan perintah `pullab`. Kalau build itu tidak bisa jalan (misalnya glibc Linux terlalu
lama) dan ada Python 3.9+, yang dipasang `pullab.pyz`.

- Update: jalankan lagi perintah install yang sama.
- Build tidak ditandatangani, jadi Windows SmartScreen/antivirus bisa memberi peringatan saat pertama jalan.
- Windows dengan **Smart App Control** aktif memblokir `pullab.exe` karena belum ditandatangani.
  Installer lalu otomatis memakai `pullab.pyz` lewat Python (`py`/`python`, versi 3.9+) dengan
  perintah `pullab` yang sama. Kalau Python belum ada: `winget install Python.Python.3.12`,
  buka terminal baru, lalu jalankan lagi perintah install.
- Cek versi: `pullab --version`.
- Uninstall (macOS/Linux): `rm -rf ~/.local/share/pullab ~/.local/bin/pullab`.
  Windows: hapus folder `%LOCALAPPDATA%\pullab` dan entrinya dari PATH user.

## 2. Siapkan token GitLab

pullab butuh personal access token dengan scope `read_api`:

1. Buka `https://<gitlab-kamu>/-/user_settings/personal_access_tokens`
   (atau avatar kanan atas > Edit profile > Access Tokens).
2. Klik **Add new token**, beri nama misalnya `pullab-cli`, pilih tanggal kedaluwarsa.
3. Centang scope **read_api** saja, lalu **Create personal access token**.
4. Salin token (biasanya diawali `glpat-`). Token hanya tampil sekali.

Panduan yang sama juga muncul otomatis saat pullab pertama kali meminta token.
Pastikan komputer bisa mengakses GitLab tersebut (jaringan/VPN).

## 3. Jalankan

```sh
pullab
```

pullab akan bertanya satu per satu:

1. **URL GitLab** yang mau di-pull. Cakupannya ditentukan oleh URL:
   | URL | Repo yang dicek |
   |---|---|
   | `https://gitlab.com` atau `https://gitlab.perusahaan.com` | semua repo tempat kamu jadi member |
   | `https://gitlab.perusahaan.com/nama-grup/sub-grup` | satu grup, termasuk subgrup |
   | `https://gitlab.perusahaan.com/nama-grup/nama-repo` | satu repo saja |

   `https://` boleh tidak ditulis, dan URL halaman repo yang ditempel langsung dari browser juga diterima.
2. **Token**: tempel token, lalu Enter. Karakternya memang tidak tampil saat ditempel.
3. **Format versi** di pesan commit, contoh `alpha.0.2.230` (angka cocok dengan angka apa pun).
   Beberapa format dipisah koma, misalnya `alpha.0.0.0,v1.0.0`. Untuk regex: `re:<regex>`.
   Enter = `alpha.x.x.x`.
4. **Branch**, contoh `production,prod`: dipakai branch pertama yang ada di tiap repo.
   Enter = commit yang ditunjuk tag terbaru.

Setelah data diambil, tabel tampil dan kamu ditawari:
- **Export ke Excel?** (y/N), lalu nama file (Enter = nama default).
- **Simpan URL** dan **simpan token** supaya run berikutnya tidak perlu input ulang.

### Jawab pertanyaan lewat opsi

URL, format versi, branch, dan file Excel bisa langsung diberikan sebagai opsi, jadi pertanyaannya dilewati:

```sh
pullab -u https://gitlab.perusahaan.com/nama-grup -f "alpha.0.0.0" -b production,prod -o laporan.xlsx
```

Untuk output teks dipisah tab (mudah ditempel ke spreadsheet), tambahkan `--tsv`.
`-f ""` dan `-b ""` berarti pakai default tanpa ditanya.

pullab tetap harus dijalankan di terminal interaktif, karena token dan pilihan simpan ditanyakan di sana.

## Riwayat commit per orang

Untuk mengambil semua commit milikmu di rentang tanggal tertentu, dari semua branch:

```sh
pullab --commits -u https://gitlab.perusahaan.com/nama-grup --since 2026-11-01 --until 2026-12-15 -o commit-saya.xlsx
```

- Tanpa `--author`, yang diambil adalah commit pemilik token (cocok nama, username, atau email di profil GitLab).
- Kalau nama/email di git lokal beda dengan profil GitLab, commit-nya tidak ikut. Author yang terlewat
  ditampilkan di akhir; ulangi dengan `--author "rifki,purwa"` (potongan nama/email, pisahkan koma).
- Merge commit tidak ikut, kecuali dengan `--merges`. Commit hasil rebase/cherry-pick dihitung sekali.
- `--since` dan `--until` memfilter tanggal commit masuk; kolom Tanggal menampilkan tanggal commit ditulis.

## Membaca hasil

Kolom tabel:

| Kolom | Isi |
|---|---|
| REPO | path repo |
| TAG | tag yang paling baru diperbarui |
| BRANCH | branch yang dipakai (kalau opsi branch diisi) |
| COMMIT | commit dari tag terbaru, atau HEAD branch pertama yang ada |
| VERSI DARI PESAN | versi yang cocok dengan format, diambil dari pesan commit |
| REACT / NEXT.JS | dari `package.json` di root; versi pasti dari `package-lock.json` kalau ada |
| PESAN COMMIT | baris pertama pesan commit |

Di bawah tabel ada daftar URL repo, tag, dan commit. Di akhir ada ringkasan jumlah repo
dan berapa yang gagal dibaca.

Catatan: ini membaca isi GitLab, bukan mendeteksi versi yang sedang ter-deploy.

## URL dan token tersimpan

Kalau ada URL tersimpan, pullab membuka menu di awal:
```
URL GitLab tersimpan:
  1) https://gitlab.perusahaan.com/nama-grup
  t) Tambah URL baru
  h) Hapus URL tersimpan
  k) Keluar
```
Pilih nomor untuk memakai URL itu. Kalau ada token tersimpan untuk host tersebut, muncul menu:
pakai token tersimpan, input token baru, atau logout.

- URL disimpan di `config.json` di `~/.config/pullab-cli` (Windows: `%APPDATA%\pullab-cli`).
- Token disimpan per host GitLab di macOS Keychain, Windows DPAPI, atau Linux Secret Service
  (`secret-tool`). Tanpa `secret-tool`, token hanya disimpan sebagai file biasa (izin 600)
  kalau kamu setuju.
- Token tersimpan yang ditolak GitLab (401, misalnya kedaluwarsa) otomatis dihapus dan kamu diminta token baru.

## Semua opsi

| Opsi | Fungsi |
|---|---|
| `-u <url>` | URL GitLab, boleh sampai grup/repo |
| `-f "<contoh>"` | format versi, contoh `"alpha.0.2.230,v1.0.0"`, atau `"re:<regex>"` |
| `-b production,prod` | urutan prioritas branch; kosong = commit dari tag terbaru |
| `-o laporan.xlsx` | langsung simpan ke Excel tanpa ditanya |
| `--tsv` | cetak sebagai teks dipisah tab |
| `--commits` | mode riwayat commit per orang |
| `--since`, `--until` | rentang tanggal `YYYY-MM-DD` untuk `--commits` |
| `--author "a,b"` | author untuk `--commits`; kosong = pemilik token |
| `--merges` | ikutkan merge commit di `--commits` |
| `--new-url` | lewati menu URL tersimpan, input URL baru |
| `--list-urls` | tampilkan URL tersimpan lalu keluar |
| `--forget-url` | hapus semua URL tersimpan; dengan `-u <url>` hanya URL itu |
| `--new-token` | abaikan token tersimpan, input token baru |
| `--logout` | hapus token tersimpan untuk host ini (pakai `-u <url>` untuk host lain) |
| `--version` | tampilkan versi |
| `-h`, `--help` | bantuan |

## Masalah umum

| Pesan | Penyebab |
|---|---|
| `GitLab tidak dapat diakses. Periksa jaringan/VPN.` | GitLab tidak terjangkau dari komputer ini |
| `GitLab HTTP 401/403. Periksa token dan scope read_api.` | token salah, kedaluwarsa, atau scope-nya bukan `read_api` |
| `Grup/repo "..." tidak ditemukan atau token tidak punya akses.` | path salah atau kamu bukan member grup/repo itu |
| `Respons bukan dari GitLab API. Periksa URL GitLab.` | URL bukan alamat GitLab |
| `Jalankan di terminal interaktif untuk input token tersembunyi.` | pullab dijalankan tanpa terminal interaktif (misalnya dari script/cron atau input di-pipe) |

## Install dari source (pipx)

Butuh Python 3.9+, tanpa dependensi pip. Jalankan dari folder repo ini.

macOS:
```sh
brew install pipx && pipx ensurepath
pipx install .
```

Linux:
```sh
python3 -m pip install --user pipx && python3 -m pipx ensurepath   # atau: sudo apt install pipx
pipx install .
```

Windows (PowerShell):
```powershell
py -3 -m pip install --user pipx; py -3 -m pipx ensurepath
pipx install .
```

Buka terminal baru setelah `ensurepath`. Update setelah kode berubah: `pipx install --force .`
Uninstall: `pipx uninstall pullab`. Tanpa install: `python3 -m pullab` dari folder ini.

Test:
```sh
python3 -m unittest -v
```

## Untuk maintainer: rilis

Installer di-host di VPS `vps-oracle` pada `https://pullab.rdev.web.id/pullab/`: Cloudflare Tunnel
(container `cloudflared`) di depan container Docker `pullab-dist` (caddy, mount read-only
`/srv/pullab`), yang juga listen di alamat Tailscale `100.72.189.59:8390`.

Rilis versi baru: naikkan versi di `pullab/__init__.py` dan `pyproject.toml`, push tag `vX.Y.Z`;
`.github/workflows/release.yml` membuat build semua OS dan GitHub release. Lalu salin ke VPS:
```sh
rm -rf dist && python3 build.py --base-url https://pullab.rdev.web.id/pullab
gh release download vX.Y.Z -R rfkokt/pullab -D dist -p 'pullab-*'
ssh vps-oracle mkdir -p /tmp/pullab-dist && scp dist/* vps-oracle:/tmp/pullab-dist/ && ssh vps-oracle 'sudo install -m 644 /tmp/pullab-dist/* /srv/pullab/ && rm -r /tmp/pullab-dist'
```
Container: `docker run -d --name pullab-dist --restart unless-stopped -p 100.72.189.59:8390:80 -v /srv/pullab:/srv/pullab:ro caddy:2-alpine caddy file-server --root /srv --listen :80`
Offline-kan: `ssh vps-oracle 'docker rm -f pullab-dist'`
