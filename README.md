<h1 align="center">PicoDesk</h1>

<p align="center"><strong>让 Mac 上的 Skydive 看见你在 PICO 里看的内容，帮你操作，把回复送回眼前。</strong></p>

<p align="center">
  <a href="https://github.com/PeterBrave/PicoDesk/releases/latest/download/PicoDesk-macOS.zip"><b>下载完整启动包 ↓</b></a>　·　
  <a href="https://github.com/PeterBrave/PicoDesk/releases/latest/download/Orbit.apk">单独下载小花 APK</a>　·　
  <a href="docs/quickstart.md">安装指南</a>　·　
  <a href="docs/guide.md">开发与排障</a>
</p>

[![PICO 实机视野，视频窗口旁悬浮着 Skydive 小花和当前任务](docs/headset-view.png)](docs/headset-view.png)

<p align="center"><sub>PICO Space Pro 实机视野 · 早期版本，已用 AI 遮挡人像与评论，部分文字有重绘</sub></p>

## 戴着头显，试着说一句

> “帮我把这篇攻略往下滑一屏，看看这条路线有多长。”

Skydive 在 Mac 浏览器里看投屏、操作当前应用。**Orbit 随行**悬浮在 PICO 的其他应用上方，显示任务和回复。Mac 回复气泡消失时，头显字幕也会收起。

![小花操作示意，长字幕可以滚动，左键启动语音，中键退出 Skydive，右键重新定位](docs/orbit.svg)

## 装上小花

准备 **PICO Space Pro · PICO OS 6**、Mac、USB 数据线、[ADB](https://developer.android.com/tools/releases/platform-tools)、Python 3.9+ 和 Xcode。Skydive 需在 Mac 上另行开通。

1. 解压[完整启动包](https://github.com/PeterBrave/PicoDesk/releases/latest/download/PicoDesk-macOS.zip)，用 USB 连接一台头显，在头显里确认调试授权。
2. 在解压出的 `PicoDesk` 目录运行以下命令。

   ```sh
   adb -d install -r Orbit.apk
   bash start.command --orbit
   ```

3. 在 [Mac 控制台](http://127.0.0.1:8787/) 点「悬浮球」→「打开悬浮球」。在头显允许悬浮显示，再从控制台「开启回复同步」。看不到 Mac 原窗时，小花显示为上图的声波图标。

[开启 30 FPS USB 视频](docs/quickstart.md#usb-视频)　·　[开启语音口令](docs/quickstart.md#本地口令)　·　[旧版升级](docs/quickstart.md#升级与排障)

## 也可以直接用鼠标和键盘

只用投屏控制，运行 `bash start.command` 即可。选「窗口点按」操作网页、输入网址，或在授权的 USB 视频里点按和滑动焦点应用。

[![Mac 控制台使用合成网页演示窗口点按，右侧为应用切换和输入区](docs/console.png)](docs/console.png)

<p align="center"><sub>Mac 控制台 · 演示数据。实测 USB 视频预览约 30 FPS，画面点按仍可能偏移。<a href="docs/guide.md#实测表现">查看实测</a></sub></p>

## 一根线，两个方向

![PICO 向 Mac 传输画面和可选口令音频，Mac 将控制和回复送回头显](docs/architecture.svg)

### 一起改进

接下来优先降低点按延迟和误点率，再做视频中的光标反馈与断线恢复。欢迎提 [Issue](https://github.com/PeterBrave/PicoDesk/issues/new) 或 [PR / MR](https://github.com/PeterBrave/PicoDesk/compare)，也欢迎补充其他机型的[实测结果](docs/guide.md#参与开发)。

[隐私与权限](docs/quickstart.md#隐私与权限)　·　[MIT](LICENSE)　·　[第三方说明](THIRD_PARTY.md)　·　独立项目，与 PICO、OpenAI 无隶属关系。
