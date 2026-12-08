#!/bin/sh
set -eu

system=$(uname -s)
arch=$(uname -m)
case "$system/$arch" in
    Darwin/arm64) asset=mofish-macos-arm64.tar.gz ;;
    Linux/x86_64) asset=mofish-linux-x64.tar.gz ;;
    *) echo "暂未提供 $system/$arch 安装包，请使用 uv tool install git+https://github.com/U2yyy/MoFish.git" >&2
       exit 1 ;;
esac

release=https://github.com/U2yyy/MoFish/releases
version=${MOFISH_VERSION:-latest}
case "$version" in
    latest) url="$release/latest/download/$asset" ;;
    *)      url="$release/download/$version/$asset" ;;
esac

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' 0
trap 'exit 1' HUP INT TERM
INSTALL_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/mofish"
curl -fsSL "$url" -o "$tmp/$asset"
tar -xzf "$tmp/$asset" -C "$tmp"
mkdir -p "$INSTALL_DIR"
if [ -d "$tmp/mofish" ]; then
    rm -rf "$APP_DIR"
    mkdir -p "$(dirname "$APP_DIR")"
    mv "$tmp/mofish" "$APP_DIR"
    chmod +x "$APP_DIR/mofish"
    if [ "$system" = Darwin ]; then
        xattr -dr com.apple.quarantine "$APP_DIR" 2>/dev/null || true
    fi
    ln -sfn "$APP_DIR/mofish" "$INSTALL_DIR/mofish"
else
    chmod +x "$tmp/mofish"
    mv -f "$tmp/mofish" "$INSTALL_DIR/mofish"
    if [ "$system" = Darwin ]; then
        xattr -d com.apple.quarantine "$INSTALL_DIR/mofish" 2>/dev/null || true
    fi
fi

case ":$PATH:" in
    *":$INSTALL_DIR:"*) echo "已安装，运行 mofish 即可。" ;;
    *)
        path_line='export PATH="$HOME/.local/bin:$PATH"'
        case "${SHELL:-}" in
            zsh|*/zsh) rc="$HOME/.zshrc" ;;
            bash|*/bash) rc="$HOME/.bashrc" ;;
            *) echo "已安装。请将 $INSTALL_DIR 加入 PATH 后运行 mofish。"; exit 0 ;;
        esac
        grep -Fqx "$path_line" "$rc" 2>/dev/null || printf '\n%s\n' "$path_line" >> "$rc"
        echo "已安装。新开终端或运行 source \"$rc\" 后即可使用 mofish。"
        ;;
esac
