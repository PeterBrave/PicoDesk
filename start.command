#!/bin/bash
# PicoDesk for macOS. No automatic APK installs, recording or voice activation.
set -eu
cd "$(dirname "$0")"
export PATH="${PATH}:/opt/homebrew/bin:/usr/local/bin:$HOME/Library/Android/sdk/platform-tools"
die() { printf 'PicoDesk · %s\n' "$*" >&2; exit 1; }
video=0
captions=0
orbit=0
check=0
for flag in "$@"; do
    case "$flag" in
        --video) video=1 ;;
        --captions) captions=1 ;;
        --orbit) orbit=1 ;;
        --check) check=1 ;;
        *) die '用法为 bash start.command [--orbit] [--video] [--captions] [--check]' ;;
    esac
done

[[ "$(command -v adb || true)" = /* ]] ||
    die '找不到 adb。安装 Android Platform Tools，将 platform-tools 加入 PATH 后重试。'
py=python3
envdir=.picodesk.venv
if ((video)); then
    if [[ ! -x "$envdir/bin/python" ]]; then
        for candidate in python3 python3.12 python3.11 python3.10 python3.9 /usr/bin/python3; do
            if "$candidate" -c 'import sys; sys.exit(not (3,9) <= sys.version_info < (3,13))' 2>/dev/null; then
                "$candidate" -m venv "$envdir" || die '无法创建本地 Python 环境。请确认此目录可写且 Python 包含 venv。'
                break
            fi
        done
    fi
    py="$envdir/bin/python"
    [[ -x "$py" ]] || die '视频点按需要 Python 3.9 至 3.12。也可先用 bash start.command 投屏。'
    if ! "$py" -B -c 'import spatialmap; raise SystemExit(not spatialmap.available)'; then
        echo '正在为视频点按安装 NumPy 和 OpenCV，仅写入项目内的虚拟环境。'
        "$py" -m pip install --only-binary=:all: -r requirements-video.txt ||
            die '视觉依赖安装失败。检查网络和 Python 版本，或先用 bash start.command 观看视频。'
        "$py" -B -c 'import spatialmap; raise SystemExit(not spatialmap.available)' ||
            die '无法加载视频点按组件。请检查 Python 环境和处理器架构。'
    fi
fi
"$py" -c 'import sys; sys.exit(sys.version_info < (3,9))' 2>/dev/null ||
    die '请安装 Python 3.9 或更高版本，确保在终端能运行 python3。'
if ((orbit)); then
    echo '检查 Orbit 随行组件。首次使用会在本机编译，口令与屏幕采集须手动开启。'
    bash build-mac.sh --orbit || die '请检查 Xcode 与 macOS SDK。只需基本投屏时可运行 bash start.command。'
elif ((captions)) && [[ ! -x SkydiveCapture || SkydiveCapture.swift -nt SkydiveCapture ]]; then
    echo '正在本机编译只读回复采集组件。请在控制台手动开启回复同步。'
    xcrun swiftc -O -parse-as-library SkydiveCapture.swift -o SkydiveCapture ||
        die '编译失败。请检查 Xcode 和 macOS SDK。投屏与留言可用 bash start.command。'
fi
if ((check)); then
    "$py" -B - <<'PY'
from pathlib import Path
import server
for name in ('index.html', 'cast.js', 'orbvideo.js', 'fastview.js', 'pointer.js'):
    if not Path(name).is_file():
        raise SystemExit(f'缺少 {name}，请完整解压 PicoDesk。')
print('控制台文件、Python 和 adb 路径检查通过，未连接头显。')
print('视频点按依赖', '就绪' if server.spatialmap.available else '可选，请加 --video')
print('回复采集组件', '就绪' if Path('SkydiveCapture').is_file() else '可选，请加 --captions')
print('Orbit 随行组件', '就绪' if all(Path(name).is_file() for name in (
    'OrbText','OrbGlyph','SkyStatus','SkyWindow','SkydiveCapture',
    'Orbit Voice Bridge.app/Contents/MacOS/Orbit Voice Bridge')) else '可选，请加 --orbit')
PY
    exit 0
fi
exec "$py" -B server.py --open
