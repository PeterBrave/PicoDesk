# PicoDesk 快速启动包

[项目主页](https://github.com/PeterBrave/PicoDesk) · [下载与 SHA-256 校验](https://github.com/PeterBrave/PicoDesk/releases/latest) · [从源码构建 Orbit 随行](https://github.com/PeterBrave/PicoDesk/blob/main/docs/guide.md)

先解压 `PicoDesk-macOS.zip`，进入里面有 `start.command` 的文件夹。下文所有命令都在该文件夹的终端里运行。Mac 上可以在终端输入 `cd `，把文件夹拖进去，再按回车。

## 1. 先看到画面

需要 Mac、[Python 3.9 或以上](https://www.python.org/downloads/macos/) 和 [Android Platform Tools](https://developer.android.com/tools/releases/platform-tools)。若还要体验视频点按，推荐 Python 3.12。把解压后的 `platform-tools` 文件夹加入 PATH。若它就在「下载」文件夹，可以在当前终端临时加入路径。

```sh
export PATH="$HOME/Downloads/platform-tools:$PATH"
```

在 PICO 开启开发者模式和 USB 调试。用能传输数据的线把一台头显接到 Mac，在头显确认调试授权。第一次建议逐行运行下面三条命令。

```sh
bash start.command --check
adb devices -l
bash start.command
```

- 单独使用 `--check` 只检查本地运行文件、Python 和 adb 路径，不连接头显。组合其他选项时会先执行对应的依赖安装或编译，再自检并退出。若提示找不到 adb，先确认 `adb version` 可用。
- 设备列表应只有一台状态为 `device` 的 USB 设备。若是 `unauthorized`，戴上头显确认信任。列表包含设备序列号，请勿直接贴到 Issue。
- 保持终端打开。浏览器没有自动打开时，访问 [127.0.0.1:8787](http://127.0.0.1:8787/)。先在头显里打开网页并选中它，在控制台切到「窗口点按」，用鼠标滚动网页。
- 已经有运行中的服务时，先在它的终端按 `Control+C`，再换下面的启动命令。遇到端口冲突请检查 8787 和 8788，别关掉不认识的进程。

## 2. 按需加上 USB 视频

`VideoBridge.apk` 是视频共享组件，需要 Android 14 或更高版本的系统投屏能力。仅在首次安装或更新时执行 `adb` 这一行。

```sh
adb -d install -r VideoBridge.apk
bash start.command --video
```

`--video` 为画面点按准备本地环境。第一次需要网络和 Python 3.9–3.12，会把 NumPy 与 OpenCV 安装在 `.picodesk.venv`，后续继续用相同命令启动。只想看视频时，也可用基础启动命令跳过安装 Python 依赖。

1. 用支持 H.264 WebCodecs 的浏览器打开控制台，点「头显视野」→「USB 视频」。
2. 在头显核对共享范围并确认。每次共享都要手动授权。若系统只提供全屏，请留意可能入镜的通知和其他应用。
3. 回到目标应用，让它保持选中、清晰、正对视野。看到「画面点按 ✓」时可以点按、短拖或滚动。再点一次可以关闭画面点按。
4. 无法匹配时请放大窗口、保持头部稳定或切到「窗口点按」。移动画面和边缘按钮可能误点。重要操作请自己确认。
5. 隐藏控制台标签页、暂停或切到窗口模式会结束共享。也可在头显通知里停止共享。此组件不录音或保存录像。

## 3. 把 Mac 的回复送进头显

`NativeReply.apk` 只显示留言和回复图像。它不含 Orbit 小花、任务状态或语音开关。第一行只在安装或更新时执行。

```sh
adb -d install -r NativeReply.apk
bash start.command --captions
```

`--captions` 在本机用 Xcode 的 Swift 编译器准备回复采集组件，不会自动开启屏幕采集。该组件使用 macOS 14 起提供的截图接口，还需要能运行 Skydive 的系统和账号。只发留言时可用 `bash start.command`，无需 Xcode、Skydive 或屏幕录制权限。

1. 在控制台点「原生字幕」→「打开原生字幕」。在头显点「在原生面板中显示」。如果希望跨应用显示，点「申请悬浮窗权限」，授权后返回，再点「显示悬浮字幕」。
2. 回到 Mac，关闭字幕设置弹窗，用画面下方的「给我留言」测试。能收到文字后，再在 Mac 打开并展开已有权限的 Skydive。
3. 在控制台重新点「原生字幕」→「开启回复同步」，按需给采集组件授予 macOS 屏幕录制权限。若需重启，重启后从控制台重新配对并再次开启。只有 Mac 正在显示的回复才有图像。
4. 在控制台点「停止回复同步」停止采集。在头显重新打开「随行字幕」，点「停止并退出」关闭字幕。断线后若连接已结束，从 Mac 再次点「打开原生字幕」。

## 4. 两个一起用

```sh
bash start.command --video --captions
```

先打开字幕，再发起视频共享。共享期间请保持控制台可见。只在可信电脑上使用，不要将本机端口映射到公网。让 Skydive 操作控制台时，请自己核对目标窗口和结果。

- 若安装报 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`，已有同名应用可能使用了不同签名。保留原安装和数据，使用原来源的更新，或换测试设备。
- 若同时安装 Orbit 和只读字幕，默认优先打开 Orbit。使用快速启动包时，请先结束视频共享，从控制台「全部应用」打开「随行字幕」，再到「悬浮球」面板开启回复同步。要体验完整悬浮球，请按[源码指南](https://github.com/PeterBrave/PicoDesk/blob/main/docs/guide.md)准备 Mac 桥接组件和 PICO Spatial SDK。
- `Esc` 在没有弹窗时暂停控制。`Control+C` 停止服务。请另外确认 Mac 上的 Skydive 已经退出聆听，避免继续消耗用量。
