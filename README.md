# PicoDesk

用 Mac 看 PICO Space Pro 的画面、点按应用窗口。装上可选的「Orbit 随行」，还可以在头显里看 Mac 上 Skydive 的回复。

个人实验项目，和 PICO、OpenAI 没有隶属关系。Skydive 在 Mac 上运行。这个仓库只提供连接两端的工具。

[![PICO Space Pro 视野示意，左侧是视频窗口，右侧悬浮着 Skydive 任务状态和快捷按钮](docs/headset-view.png)](docs/headset-view.png)

*左边看视频，右边看 Skydive 正在做什么。此图基于 PICO Space Pro 实机截图，已用 AI 遮挡人像和评论信息，部分小字有重绘。*

## 先试投屏

准备一台 Mac、Python 3.9+、[Android Platform Tools](https://developer.android.com/tools/releases/platform-tools) 和一根 USB 数据线。在 PICO OS 6 打开 USB 调试，只连接一台设备，确认信任这台 Mac。确保终端能找到 `adb`。

```sh
git clone https://github.com/PeterBrave/PicoDesk.git
cd PicoDesk
python3 -B server.py --open
```

浏览器会打开 [本机控制台](http://127.0.0.1:8787/)。第一步无需安装头显 App、编译 Swift、登录 Skydive 或填写 API Key。

- **窗口点按**　先在头显里选中要操作的应用，再在控制台点按、拖动、滚动或输入。中文输入需要额外安装 PICO CLI，可能改变设备剪贴板。
- **头显视野**　显示合成画面。使用系统鼠标相对移动，按空格确认点击。画面中的像素没有直接对应的空间坐标。
- **暂停和退出**　Esc 暂停控制，终端按 Control+C 退出服务。两者都不会替你退出 Skydive。

## 架构图

[![PicoDesk 架构。左侧为 USB 投屏与控制，右侧为可选的 Skydive 回复同步与本地口令。](docs/architecture.svg)](docs/architecture.svg)

蓝色箭头表示基础投屏和操作，绿色箭头表示可选的随行功能。箭头指向数据接收方。Mac 控制台使用 8787，头显随行应用通过 `adb reverse` 访问 Mac 的 8788。两个端口都只监听回环地址。

开启本地口令后，头显麦克风会持续经 USB 把音频送到 Mac 做本地识别，关闭口令可停止采音。正常对话仍使用 Skydive 选择的音频输入。图中展示默认 USB 路径，未画出浏览器可选的投屏窗口共享和独立深度实验。

## 在头显里看回复

先结束上一条本地命令。准备 Xcode、JDK 21、Gradle 8.13、Android SDK 35 和 Build Tools 35.0.0。设置 `JAVA_HOME`、`ANDROID_HOME` 并将 Gradle 和 ADB 加入 PATH。空间应用通过 Maven 解析 PICO Spatial SDK 6.3.4，需要具备相应 SDK 使用权限。详见[依赖说明](THIRD_PARTY.md)。

```sh
./build-mac.sh
gradle -p OrbitSpatial :app:assembleDebug
adb install -r OrbitSpatial/app/build/outputs/apk/debug/app-debug.apk
python3 -B server.py --open --native --captions
```

1. 在 Mac 上使用自己已安装、有访问权限的 Skydive。按系统提示授予相应采集组件屏幕录制权限。要同步任务状态和操作语音菜单，还需为本机构建的 Orbit Voice Bridge 授予辅助功能权限。
2. 头显上允许「Orbit 随行」显示在其他应用上层，然后在控制台打开「悬浮球」。没开悬浮权限时可以使用独立窗口。先用「给我留言」发一句测试文字，再确认「开启回复同步」已打开。
3. 对话文字在悬浮球上方追加，长文可拖动阅读，Mac 气泡消失后会清空。同步优先使用本地 OCR，识别慢时尝试重排字形。没有 Mac 原窗时使用本地的声波图形。
4. **可选语音**　点击「开启本地口令」并允许头显麦克风。说「小花启动」，提示后 12 秒内另说「确认启动」。第一次只申请，第二次才请求开启 Mac 语音。口令需要本机中文识别模型。正常对话使用 Skydive 自己的音频输入。说「小花退出」后应检查 Mac 是否确实已关闭。聆听可能消耗账户用量。

如果已有同包名应用且签名不同，Android 会拒绝覆盖安装。请保留原安装和数据，先用测试设备。首次构建需要从依赖仓库下载组件。仓库不提供签名、APK 或 Skydive 本体。

## 数据与限制

- 服务只绑定本机回环地址。8787 提供控制台，8788 通过 ADB 反向映射给头显。每次启动会生成配对值。只在可信设备和电脑上运行，不要转发到公网。
- 运行服务会查询已授权设备、窗口与焦点，尝试连接系统鼠标。编译 Mac 组件后，启动服务也会读取本机 Skydive 的运行状态和可见任务标题。口令采音默认关闭。投屏、字幕、任务名和手动输入可能含私人信息，勿公开抓包、命令行跟踪、日志或录屏。
- 采集依赖 PICO OS 的命令及 Mac 应用的窗口和菜单结构，版本变化可能影响兼容性。头显端「已连接」只说明配对请求正常。暂停恢复或长时间断开后若只见图标，请在「悬浮球」点「开启回复同步」，无需启动语音。
- 预览帧率和操作回执分别计量。下一帧可能还没有显示应用响应。USB 视野只传二维画面，未测得第三方窗口深度。
- `NativeReply/` 是可单独构建的旧版只读字幕客户端。仅需 JDK、Android SDK 35 和常用命令行工具，运行 `bash NativeReply/build.sh`。每次生成临时签名，不能直接覆盖不同签名的安装。
- [DepthProbe](DepthProbe/README.md) 是独立实验代码，不随应用启动。

## 本地验证

使用 macOS、Swift、Python 和 Node.js，在仓库根目录运行 `./build-mac.sh` 后执行 `./test-local.sh`。测试使用模拟输入、合成字幕及随机本机端口，不需要连接设备。Android 的 `tests/ScrollProof.java` 是单独的调试辅助代码，不在默认测试或安装包内。

[MIT](LICENSE) 适用于本项目自有代码。外部工具、SDK、商标和应用按各自的条款使用。
