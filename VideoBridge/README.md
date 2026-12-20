# 可选的 USB 视频发送端

此模块使用 Android 14 及以上版本的 [MediaProjection](https://developer.android.com/media/grow/media-projection) 和 [MediaCodec](https://developer.android.com/reference/android/media/MediaCodec)。它不需要麦克风或存储权限，也不采集音频。分享范围以头显的系统选择器为准。

## 安装已签名版本

[下载快速启动包](https://github.com/PeterBrave/PicoDesk/releases/latest/download/PicoDesk-macOS.zip)，解压后按[快速启动指南](../docs/quickstart.md)安装。发布签名与本地测试签名不同，后续更新请保持相同来源。

## 在 Mac 从源码构建和安装

准备 JDK 17 或 21、Android SDK Platform 35、Build Tools 35.0.0、ADB、zip 和 openssl。按需设置 `JAVA_HOME`、`ANDROID_HOME`。在仓库根目录运行以下命令。安装命令仅适用于已授权且仅连接一台目标设备的情形。

```sh
export VIDEO_BRIDGE_HOME="$HOME/Library/Application Support/PicoDesk/VideoBridge"
bash VideoBridge/build.sh
adb -d install -r "$VIDEO_BRIDGE_HOME/build/VideoBridge.apk"
```

构建脚本先运行离线协议测试，随后编译并验证 APK。未设置 `VIDEO_BRIDGE_HOME` 时，脚本以 `VideoBridge` 目录向上两级作为产物根目录。首次构建会在根目录的 `.private/VideoBridge/` 内生成本地测试签名，之后复用。不要分享、提交或上传该目录。升级时使用相同目录和签名。遇到签名不匹配时，先确认原安装来源并保留原有数据。

## 开始和停止

1. 从 Mac 端 PicoDesk 请求 USB 视频。控制台负责建立端口反向转发，并用一次性配对码打开 `local.picodesk.video/.ProjectionActivity`。只在自己刚刚发起共享时继续。
2. 确认共享，按需允许通知，再在系统中选择内容。仅想分享某个应用时，如果系统只提供整个屏幕，请取消。
3. 从通知点「停止共享」、重新打开「PicoDesk 视频共享」或在 Mac 停止。关闭通知后可用后两种方式。连接断开会结束本次共享，重新发起时要再次授权。

## 兼容性和验证范围

- 头显可能不提供系统共享选择器、单应用选项或最终 XR 合成视野。受保护内容可能显示黑屏。无法共享时可用原有 USB 空间截图或官方投屏。视频帧没有窗口坐标。可选的 Mac 画面点按依靠二维特征匹配，详见[限制与原理](../docs/guide.md#usb-视频与画面点按)。
- 视频使用 H.264，最长边不超过 1440 像素，目标上限 30 帧/秒。实际速度取决于系统、编码器和内容变化。
- 没有新画面约 0.5 秒后，发送端请求编码器[补发上一画面](https://developer.android.com/reference/android/media/MediaFormat#KEY_REPEAT_PREVIOUS_FRAME_AFTER)。系统接口只约定补发一次。首帧成功后若持续静止，发送端每 1.5 秒发送一个独立心跳，接收端可据此保留当前画面。心跳不计入视频帧数，只表明发送端仍在线。接收或解码的帧数可能包含补帧，不能据此推断真实画面更新率或头显渲染帧率。
- 本机离线测试覆盖握手、拒绝响应、关键帧参数集、分片、大小限制、大端帧头、模拟的 60 秒静止和恢复后的时间戳。此测试不连接设备，不证明目标机的系统授权、编码或端到端帧率。

## 接口

控制台通过字符串参数 `ticket` 传入 48 个小写十六进制字符。设备只连接 `127.0.0.1:8788`，向 `/view/video` 发送带 `X-Video-Ticket` 的 POST 请求头。收到 HTTP/1.1 200 响应头后，连接进入自定义二进制流模式，不用分块传输。每包依次为大端 4 字节 AVC 数据长度、1 字节关键帧标志、8 字节大端单调微秒时间戳，以及完整的 Annex B 访问单元。长度上限为 4 MiB，不含 13 字节头。每个 IDR 都带 SPS 和 PPS。接收端关闭连接即停止。

唯一例外是 13 字节全零心跳，长度、标志和时间戳均为零，无载荷。接收端应在读满该头后立即读取下一包，跳过解码和计数。心跳不会改变下一帧视频的时间戳。
