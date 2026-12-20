# 安装 PicoDesk

[项目主页](https://github.com/PeterBrave/PicoDesk) · [下载启动包](https://github.com/PeterBrave/PicoDesk/releases/latest/download/PicoDesk-macOS.zip) · [版本与 SHA-256](https://github.com/PeterBrave/PicoDesk/releases/latest)

请下载 **PicoDesk-macOS.zip**。它包含 Mac 控制台、Swift 源码和三个已签名 APK。GitHub 自动生成的 Source code 不含 APK。安装小花只需要 `Orbit.apk`，无需 Android Studio、Gradle 或 PICO Spatial SDK。

| 需要什么 | 首次安装 | 每次启动 |
| --- | --- | --- |
| 单窗口控制和普通视野 | 无需安装 APK | `bash start.command` |
| 悬浮小花、任务、回复和语音按钮 | `Orbit.apk` | `bash start.command --orbit` |
| 小花和视频点按同时使用 | `Orbit.apk` 和 `VideoBridge.apk` | `bash start.command --orbit --video` |
| 仅用只读面板接收回复 | `NativeReply.apk` | `bash start.command --captions` |

## 准备 Mac 和头显

- 目标设备为 PICO Space Pro（PICO OS 6）。本次的 Orbit 1.5 面向 Android API 35 及以上，使用 Android 系统悬浮窗和普通窗口。PICO 原生共享空间窗口仍可从[源码版](https://github.com/PeterBrave/PicoDesk/blob/main/docs/guide.md)构建。
- Mac 安装 [Python](https://www.python.org/downloads/macos/) 3.9+ 和 [Android Platform Tools](https://developer.android.com/tools/releases/platform-tools)，把 `platform-tools` 加入 PATH。视频点按推荐 Python 3.12。小花集成需要 Xcode 和已安装且有权限的 Skydive。开发机使用 macOS 27.3、Xcode 27.3。
- PICO 开启开发者模式和 USB 调试。只连接一台头显，用能传数据的线连接 Mac，在头显确认信任。请勿公开设备序列号。

在终端输入 `cd `，把解压出的 PicoDesk 文件夹拖进去，按回车。以下命令都在该目录执行。

```sh
bash start.command --check
adb devices -l
```

自检只检查本地文件、Python 和 adb 路径。设备列表应显示一台状态为 `device` 的 USB 设备。若是 `unauthorized`，戴上头显确认授权。若 adb 不在 PATH，且工具就在「下载」文件夹，可运行 `export PATH="$HOME/Downloads/platform-tools:$PATH"` 再试。

## 悬浮小花

```sh
adb -d install -r Orbit.apk
bash start.command --orbit
```

第一行只在安装或升级时执行。第二行首次使用 Xcode 在本机编译 Mac 组件。可加 `--check` 在准备后退出，不启动服务或录音。保留终端窗口，浏览器未自动打开时访问 [127.0.0.1:8787](http://127.0.0.1:8787/)。

1. **配对**　在控制台点「悬浮球」→「打开悬浮球」。只从头显桌面打开 Orbit 时会看到说明页，配对由 Mac 发起。
2. **悬浮**　点「打开悬浮权限设置」，允许 Orbit 随行显示在其他应用上层。返回后若没有自动悬浮，再从 Mac 点「打开悬浮球」。系统不提供悬浮权限时，用控制台的「可拖动窗口」打开普通 Android 窗口。
3. **试留言**　关掉 Mac 上的设置弹窗，在预览下方「给我留言」发一句短文字。小花上方出现文字就表示配对成功。
4. **看回复**　在 Mac 打开并展开 Skydive，控制台点「悬浮球」→「开启回复同步」。按系统提示授权屏幕录制。若需重启，重启后重新配对并检查同步开关。回复优先用本机 OCR，长文可以直接上下拖动。
5. **看小花**　同步开启且能读到 Mac 的小花原窗时，头显会镜像它。没有可见原窗时显示 Orbit 的声波图标。按钮从左到右是申请或确认启动语音、退出 Mac 上的 Skydive、重新定位。普通窗口的右键回到字幕顶部。

如果只想隐藏小花，用控制台「关闭悬浮球」，或在头显打开 Orbit 后点「停止随行并关闭」。**小花中间的 × 会请求退出 Mac 上的 Skydive。**

## USB 视频

先用 `Control+C` 停止旧控制台。安装视频组件后，可和小花同时使用。

```sh
adb -d install -r VideoBridge.apk
bash start.command --orbit --video
```

仅需视频点按时运行 `bash start.command --video`。首次需要网络和 Python 3.9–3.12，脚本在项目内的 `.picodesk.venv` 安装 NumPy 与 OpenCV。只看视频可跳过 `--video`，仍需安装 VideoBridge。

1. 用支持 H.264 WebCodecs 的浏览器打开控制台。先配对小花，再点「头显视野」→「USB 视频」。
2. 每次在头显确认共享范围。共享整个屏幕时，其他窗口和通知也可能入镜。系统需要提供 Android 14+ 的投屏能力。
3. 在 PICO 选中目标应用，放大窗口，尽量正对并保持头部稳定。出现「画面点按 ✓」后可点击、短拖或滚动，再点一次关闭直点。移动目标和边缘按钮易偏移，重要操作请在头显亲自确认。
4. 隐藏控制台标签页、暂停或切到「窗口点按」会结束共享。也可从头显通知停止。

## 本地口令

口令默认关闭。正常对话用 Skydive 自己选择的音频输入。口令另需支持 SpeechAnalyzer 的工具链和本机中文识别模型。若该组件编译失败，仍可用小花和字幕。

1. 在 Mac「隐私与安全性」→「辅助功能」中授权本机构建的 `Orbit Voice Bridge.app`，用于读取状态和操作语音菜单。
2. 用悬浮模式，点「开启本地口令」。在头显确认「开启口令」并授予麦克风权限。选择「仅看字幕」不会采音。重新打开带口令的悬浮层时可能需再次确认。
3. 说「小花启动」，看到提示后 12 秒内再说「确认启动」。说「小花退出」请求退出。确认 Skydive 实际已退出，避免持续消耗用量。

## 升级与排障

- **已有旧版**　请解压到新目录，保留旧版和数据。旧版只读字幕和 Orbit 可以共存，控制台优先打开 Orbit。若遇 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`，原有安装使用了不同签名。请用原签名更新或改用测试设备，勿直接卸载。
- **从 0.1 升级**　旧 ZIP 没有完整的小花组件。请换用本版启动包。只需只读字幕时，可执行 `adb -d install -r NativeReply.apk` 和 `bash start.command --captions`。从「原生字幕」→「打开原生字幕」配对，授权后返回并点「显示悬浮字幕」。同时装了 Orbit 时，可从「全部应用」选择「随行字幕」。
- **端口占用**　先停止自己已启动的控制台。若仍冲突，检查 8787 和 8788。重启后从 Mac 重新配对。
- **字幕消失**　先试留言，再看 Mac 上是否有可见回复、是否已授予屏幕录制权限和开启回复同步。详见[进阶排障](https://github.com/PeterBrave/PicoDesk/blob/main/docs/guide.md)。

## 隐私与权限

- 控制台只监听本机回环地址，浏览器使用 8787，视频和随行经 USB 的 ADB 反向映射使用 8788。只信任自己的设备，勿转发到公网。
- 装好 Mac 桥接组件后，服务启动会查询 Skydive 状态及可见任务名。回复采集需手动开启。窗口点按时操作缩略图默认打开，可在悬浮球设置关闭。USB 投屏不录音、不保存录像。
- 本地口令开启时，头显麦克风音频持续经 USB 送到 Mac 识别，关闭口令可停止采音。Skydive 本身的屏幕访问、语音处理和账户用量由其客户端管理。
- 无弹窗时 `Esc` 暂停控制。`Control+C` 停止服务。两者均不会退出 Skydive。分享问题时请去除画面、字幕、配对码、序列号、日志中的个人信息和签名材料。
