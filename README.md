# PicoDesk

**让 Mac 上的 Skydive 看见你的 PICO，也能帮你点按、滑动和输入。**

用一根 USB 数据线，把 PICO Space Pro 的视野送到 Mac 浏览器。你和 Skydive 都能操作这个控制台。装上字幕客户端，戴着头显就能看到回复。

**[下载 Mac 快速启动包](https://github.com/PeterBrave/PicoDesk/releases/latest/download/PicoDesk-macOS.zip)**　·　[版本与校验值](https://github.com/PeterBrave/PicoDesk/releases/latest)　·　[安装指南](docs/quickstart.md)　·　[进阶与排障](docs/guide.md)　·　[参与开发](#一起改进-picodesk)

[![PICO Space Pro 实机视野。左侧是视频窗口，右侧的 Orbit 随行正在显示 Skydive 任务和控制按钮。](docs/headset-view.png)](docs/headset-view.png)

*边看视频，边看 Skydive 正在做什么。右侧小花是可选的 [Orbit 随行](docs/guide.md#编译与使用-orbit-随行)，需从源码构建。实机截图已用 AI 遮挡人像与评论信息，部分小字有重绘。*

## 戴着头显，可以拿它做什么？

| 想做的事 | 试试这样用 |
| --- | --- |
| 看教程时腾出双手 | 把视频窗口放在眼前，让 Skydive 在 Mac 的预览里点暂停，或把教程列表往下滑一屏。 |
| 用键盘输入长网址 | 在 PICO 浏览器里点一下搜索框，用 Mac 键盘发一段网址。输入中文还需要 PICO CLI。 |
| 请别人帮忙找设置 | 佩戴者留在当前界面，旁边的人从 Mac 看你正在看的菜单，帮你指出或点开目标选项。 |
| 不摘头显看回复 | 用只读字幕看 Skydive 的回复或 Mac 发来的留言。想同时看任务、聆听状态和操作位置，可以再装 Orbit 随行。 |

**Skydive 运行在 Mac 上。** 它通过屏幕读取和操作浏览器，PicoDesk 负责把画面送过来、把操作送回去。基础投屏和手动控制可以单独用，无需 Skydive 账号、API Key 或头显网页。

## 第一次运行

准备一台 Mac、Python 3.9+、[Android Platform Tools](https://developer.android.com/tools/releases/platform-tools) 和 USB 数据线。请确保终端能找到 `adb`。当前实测设备为 **PICO Space Pro · PICO OS 6**。

1. 解压 [PicoDesk-macOS.zip](https://github.com/PeterBrave/PicoDesk/releases/latest/download/PicoDesk-macOS.zip)。在 PICO 开启 USB 调试，只接这一台头显，在头显里确认信任这台 Mac。
2. 在解压出的 `PicoDesk` 文件夹里打开终端，运行下面两行。第一行应列出一台状态为 `device` 的设备。

   ```sh
   adb devices -l
   bash start.command
   ```

3. [控制台](http://127.0.0.1:8787/) 会自动打开。先在头显打开一个能上下滚动的网页，选中这个窗口，再在 Mac 点「窗口点按」并滚动一屏。两边同步滚动，说明投屏和输入都通了。

想试语音控制，打开已有权限的 Mac 端 Skydive，保持控制台可见，试着说下面这句话。

> 请只操作 PicoDesk 控制台。把当前网页往下滚动一屏，读出新出现的第一个小标题，然后停下。

用 `Esc` 暂停控制，在终端按 `Control+C` 停止服务。**两者都不会退出 Skydive**，结束使用后请单独确认聆听已关闭。

## 想要更流畅的视野，或在头显里看回复？

快速启动包里的两个 APK 可以按需安装。先停掉旧控制台，在同一文件夹执行对应命令。不要把 GitHub 自动生成的 Source code 当成带 APK 的启动包。

| 想用的功能 | 首次安装到 PICO | 在 Mac 启动 |
| --- | --- | --- |
| 单窗口操作、普通头显视野 | 无需安装 | `bash start.command` |
| USB 视频与画面点按 | `adb -d install -r VideoBridge.apk` | `bash start.command --video` |
| 只读留言与 Skydive 回复 | `adb -d install -r NativeReply.apk` | `bash start.command --captions` |
| 悬浮小花、任务、语音口令 | [自行构建 Orbit 随行](docs/guide.md#编译与使用-orbit-随行) | 需要完整源码和 Mac 桥接组件 |

视频点按需要 Python 3.9–3.12，首次会在项目内安装 NumPy 和 OpenCV。点「头显视野」→「USB 视频」并在头显确认。看到「画面点按 ✓」后，可在视频里点按焦点应用。

同步 Skydive 回复时，启动脚本会用 Xcode 在 Mac 编译采集组件。点「原生字幕」→「打开原生字幕」，在头显选择显示方式后开启回复同步。只发留言无需编译。

**视频和字幕可以同时开。** 运行 `bash start.command --video --captions`，先打开字幕，再开始共享。[完整安装步骤](docs/quickstart.md)

## 目前做到了哪一步？

- [x] **Mac 控制台**　查看头显视野和应用窗口，启动应用，发送点按、拖动、滚轮、文字与遥控按键。
- [x] **USB 视频**　头显编码 H.264，Mac 浏览器解码。可直接操作视频中的焦点应用，匹配失败时拒绝点击。
- [x] **双向反馈**　Mac 可以发留言、同步回复。Orbit 随行可在其他应用上方显示长字幕、任务与聆听状态。窗口点按模式还能短暂显示目标窗口和操作位置。
- [x] **控制与恢复**　可选本地语音口令采用两步启动。暂停或短暂断线后，已开启的字幕可在本次配对恢复后继续同步。

**实机表现**　PICO Space Pro 的 USB 视频预览约 30 帧/秒。视频点按仍有偏差，操作小按钮时优先用「窗口点按」。

<details>
<summary>展开查看帧率、准确率和点按延迟的实测数据</summary>

| 观察项 | 结果 | 测量范围 |
| --- | --- | --- |
| 普通头显视野 | 2.6、3.4 帧/秒 | 开启视频共享前，浏览器两段各 10 秒的绘制次数 |
| USB 视频 | 约 30 帧/秒 | 1440 × 752，操作期间连续两段各 10 秒，各绘制 300 帧 |
| 视频点按 | 8 次中 5 次命中圆靶 | 独立测试应用记录实际落点，另 3 次落在靶外 |
| 点按回执 | 中位数 715 毫秒 | 从浏览器处理松手到收到指令回执，不含 Skydive 理解指令或应用显示结果的时间 |

视频可能含补帧，两个预览模式的采集范围和分辨率也有差异。**30 帧/秒只描述 Mac 预览，不能用来推算点击延迟或头显刷新率。** 目前用二维图像匹配估算位置，转头、遮挡和动态画面都可能造成偏差。

</details>

## 接下来想做什么？

按当前体验问题排序，欢迎认领其中一小块。

| 优先级 | 方向 | 怎么判断有进步 |
| --- | --- | --- |
| P0 | 让视频点按更快、更准 | 固定一组目标，记录命中、误点、拒绝率以及按下到应用可见变化的中位数和 P95。优先减少截图和匹配等待。 |
| P1 | 减少断线后的手动操作 | 覆盖拔插 USB、设备休眠、权限失效和控制台重启，明确显示哪一步需要重新授权。 |
| P1 | 改善头显里的操作反馈 | 尝试让视频模式也能显示操作位置，区分准备点、已发送和已看到结果。 |
| 探索 | 真实空间与更多设备 | 在明确授权的设备上验证 [环境深度实验](DepthProbe/README.md)，单独研究虚拟窗口位姿。收集不同系统版本的兼容性反馈。 |

**当前没有第三方窗口的三维坐标、距离或眼动数据。** 深度实验仅做过编译验证，不会随控制台启动。

## 一起改进 PicoDesk

欢迎提 [Issue](https://github.com/PeterBrave/PicoDesk/issues/new) 或直接发 [Pull Request（MR）](https://github.com/PeterBrave/PicoDesk/compare)。复现一个误点、补一条机型实测、修一句安装说明都很有用。

1. Fork 仓库，从 `main` 新建分支。建议一次解决一个问题。
2. 说明改动前后的现象、设备和系统版本、操作模式及验证方法。性能优化请附相同条件下的前后数据，并写清楚计时起止点。
3. 完整本地测试可运行 `./build-mac.sh` 和 `./test-local.sh`。只改文档可直接说明核对过的步骤。详见[开发与排障指南](docs/guide.md)。

<details>
<summary>查看架构和代码入口</summary>

[![PicoDesk 架构图，左侧是 USB 投屏和控制，右侧是可选的 Skydive 回复同步与语音口令。](docs/architecture.svg)](docs/architecture.svg)

- [控制台](index.html) 和 [本地服务](server.py) 负责预览、配对与输入派发。
- [视频发送端](VideoBridge/README.md)、[视频接收](usbvideo.py) 和 [画面定位](spatialmap.py) 负责视频与坐标转换。
- [只读字幕](NativeReply)、[Orbit 随行](OrbitSpatial) 与 [Mac 状态和口令](sky.py) 负责头显侧反馈。

</details>

## 隐私与许可

控制台只监听 Mac 的 `127.0.0.1`，使用 8787 和 8788。请只授权可信电脑，不要把端口暴露到公网。USB 视频不录音、不保存录像。开启 Orbit 本地口令后，PICO 麦克风会持续通过 USB 把音频送到 Mac 本地识别。Skydive 的屏幕访问、对话和账户用量由你使用的客户端管理。

涉及支付、删除或发送的操作请在头显里亲自确认。请勿在 Issue 或 PR 上传未经脱敏的画面、字幕、设备序列号、配对码、日志、密钥或签名文件。

个人实验项目，与 PICO、OpenAI 无隶属关系。[MIT](LICENSE) 覆盖自有代码，外部应用和 SDK 见[第三方说明](THIRD_PARTY.md)。
