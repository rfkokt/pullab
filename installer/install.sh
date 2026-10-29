#!/bin/sh
# Installer pullab untuk macOS / Linux. Tidak butuh Python.
#   curl -fsSL __BASE_URL__/install.sh | sh
set -eu

BASE_URL="${PULLAB_BASE_URL:-__BASE_URL__}"
INSTALL_DIR="${PULLAB_HOME:-$HOME/.local/share/pullab}"
BIN_DIR="${PULLAB_BIN:-$HOME/.local/bin}"

say() { printf '%s\n' "$*"; }
fail() { printf 'pullab: %s\n' "$*" >&2; exit 1; }

download() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$1" -o "$2"
  elif command -v wget >/dev/null 2>&1; then
    wget -qO "$2" "$1"
  else
    fail "butuh curl atau wget"
  fi
}

case "$(uname -s)" in
  Darwin) os=macos ;;
  Linux) os=linux ;;
  *) os="" ;;
esac
case "$(uname -m)" in
  x86_64 | amd64) arch=x64 ;;
  arm64 | aarch64) arch=arm64 ;;
  *) arch="" ;;
esac

mkdir -p "$INSTALL_DIR" "$BIN_DIR"
rm -f "$BIN_DIR/pullab"
say "Mengunduh pullab dari $BASE_URL ..."

installed=""
if [ -n "$os" ] && [ -n "$arch" ] && command -v tar >/dev/null 2>&1; then
  stage="$INSTALL_DIR/.download"
  rm -rf "$stage"
  mkdir -p "$stage"
  if download "$BASE_URL/pullab-$os-$arch.tar.gz" "$stage/pullab.tar.gz" 2>/dev/null &&
     tar -xzf "$stage/pullab.tar.gz" -C "$stage" 2>/dev/null &&
     # Very old Linux (glibc too old) cannot run it; fall back to Python below.
     # The first run also takes the one-time macOS security scan off the user's first start.
     "$stage/pullab/pullab" --version >/dev/null 2>&1; then
    rm -rf "$INSTALL_DIR/app" "$INSTALL_DIR/pullab.pyz"
    mv "$stage/pullab" "$INSTALL_DIR/app"
    ln -sf "$INSTALL_DIR/app/pullab" "$BIN_DIR/pullab"
    installed=binary
  fi
  rm -rf "$stage"
fi

if [ -z "$installed" ]; then
  PY=""
  for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 &&
       "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
      PY="$candidate"
      break
    fi
  done
  [ -n "$PY" ] || fail "tidak ada binary pullab untuk $(uname -s) $(uname -m), dan Python 3.9+ juga tidak ada."
  say "Binary tidak bisa dipakai di sistem ini, pakai versi Python ($PY)."
  tmp="$INSTALL_DIR/pullab.pyz.download"
  download "$BASE_URL/pullab.pyz" "$tmp" || fail "gagal mengunduh $BASE_URL/pullab.pyz"
  "$PY" -c 'import sys, zipfile; sys.exit(not zipfile.is_zipfile(sys.argv[1]))' "$tmp" ||
    { rm -f "$tmp"; fail "file yang diunduh bukan pullab.pyz yang valid"; }
  mv "$tmp" "$INSTALL_DIR/pullab.pyz"
  rm -rf "$INSTALL_DIR/app"
  cat > "$BIN_DIR/pullab" <<EOF
#!/bin/sh
exec $PY "$INSTALL_DIR/pullab.pyz" "\$@"
EOF
  chmod +x "$BIN_DIR/pullab"
fi

version=$("$BIN_DIR/pullab" --version 2>/dev/null || true)
say "Terinstall: $BIN_DIR/pullab ${version}"

case ":$PATH:" in
  *":$BIN_DIR:"*) say "Jalankan: pullab" ;;
  *)
    case "${SHELL:-}" in
      */zsh) rc="$HOME/.zshrc" ;;
      */bash) rc="$HOME/.bashrc" ;;
      *) rc="$HOME/.profile" ;;
    esac
    say ""
    say "$BIN_DIR belum ada di PATH. Tambahkan dengan:"
    say "  echo 'export PATH=\"$BIN_DIR:\$PATH\"' >> $rc"
    say "lalu buka terminal baru dan jalankan: pullab"
    ;;
esac
say "Uninstall: rm -rf \"$INSTALL_DIR\" \"$BIN_DIR/pullab\""
