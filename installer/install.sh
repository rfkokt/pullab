#!/bin/sh
# Installer pullab untuk macOS / Linux.
#   curl -fsSL __BASE_URL__/install.sh | sh
set -eu

BASE_URL="${PULLAB_BASE_URL:-__BASE_URL__}"
INSTALL_DIR="${PULLAB_HOME:-$HOME/.local/share/pullab}"
BIN_DIR="${PULLAB_BIN:-$HOME/.local/bin}"

say() { printf '%s\n' "$*"; }
fail() { printf 'pullab: %s\n' "$*" >&2; exit 1; }

PY=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 &&
     "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    PY="$candidate"
    break
  fi
done
[ -n "$PY" ] || fail "butuh Python 3.9+. Install dulu: https://www.python.org/downloads/"

mkdir -p "$INSTALL_DIR" "$BIN_DIR"
tmp="$INSTALL_DIR/pullab.pyz.download"
say "Mengunduh pullab dari $BASE_URL ..."
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$BASE_URL/pullab.pyz" -o "$tmp" || fail "gagal mengunduh $BASE_URL/pullab.pyz"
elif command -v wget >/dev/null 2>&1; then
  wget -qO "$tmp" "$BASE_URL/pullab.pyz" || fail "gagal mengunduh $BASE_URL/pullab.pyz"
else
  fail "butuh curl atau wget"
fi
"$PY" -c 'import sys, zipfile; sys.exit(not zipfile.is_zipfile(sys.argv[1]))' "$tmp" ||
  { rm -f "$tmp"; fail "file yang diunduh bukan pullab.pyz yang valid"; }
mv "$tmp" "$INSTALL_DIR/pullab.pyz"

cat > "$BIN_DIR/pullab" <<EOF
#!/bin/sh
exec $PY "$INSTALL_DIR/pullab.pyz" "\$@"
EOF
chmod +x "$BIN_DIR/pullab"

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
