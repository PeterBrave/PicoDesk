# 依赖与权利范围

[MIT](LICENSE) 只覆盖仓库中的自有源码和文档。快速启动包提供 Orbit、VideoBridge 和 NativeReply 三个 Android 应用。发布的 APK 只使用本项目代码、资源和 Android 平台接口。未附 PICO Spatial SDK、Skydive 本体或独立商标素材。README 中的脱敏示意图仅用于展示使用场景。

| 组件 | 如何使用 | 适用范围 |
| --- | --- | --- |
| Mac 与网页 | Python 标准库、本机浏览器、Xcode 和系统框架。Node.js 仅用于测试 | 基础投屏无需安装 PyPI 或 npm 包。视频点按的可选依赖见下文 |
| 可选 Spatial 版构建 | JDK 21、Gradle 8.13、AGP 8.13.2、Kotlin 与 Compose 插件 2.1.20、SDK 35 | 开发者自行安装，未附 Gradle Wrapper、JDK 或 Android 工具 |
| 可选 USB 视频 | Android 系统 MediaProjection、MediaCodec 和浏览器 WebCodecs | 使用设备和浏览器已有实现，未附编解码工具、SDK 或厂商应用 |
| AndroidX 与 Kotlin | 具体版本见 [Gradle 配置](https://github.com/PeterBrave/PicoDesk/blob/main/OrbitSpatial/app/build.gradle.kts)，实际版本由依赖解析决定 | 直接使用的 AndroidX 库及 Kotlin 标准库声明 [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0)，再分发成品还需处理传递依赖和相应声明 |
| PICO Spatial SDK | 通过 BOM 6.3.4 从厂商仓库解析。空间应用使用 Core、UI、Sense、Tracking。深度示例另需 SpatialML | 权利属于 PICO 及相应权利人。按 [SDK 条款](https://developer.picoxr.com/document/distribute/sdk-license-terms/) 和实际组件随附的许可及保密协议使用。仅在选择 Spatial 源码构建或独立深度实验时使用 |
| Skydive 与 PICO 软件 | 通过本机系统接口交互。各自独立安装并授权 | 名称用于说明兼容性，项目不提供第三方应用、账户、授权、提取图标或服务额度 |

可运行 `gradle -p OrbitSpatial :app:dependencies --configuration debugRuntimeClasspath` 查看本机构建使用的依赖树。打包发布应用前应核对最终组件、许可证与通知。源码许可不替代这些义务。

可选的视频点按依赖 NumPy 和 OpenCV 的 Python 无界面发行包，版本见 requirements-video.txt。各自及其内置组件的许可见安装包中的 LICENSE 与第三方声明，未把二进制依赖加入源码。

## Orbit 的两个构建目标

- **OrbitAndroid** 对应 GitHub Release 的 `Orbit.apk`。构建时显式选择自有的 Java 类和 Android 资源，不解析 Gradle 的空间依赖。它提供系统悬浮窗与普通 Android 窗口。
- **OrbitSpatial** 使用 PICO Spatial SDK 提供的共享空间容器。此目标提供源码构建步骤。仓库的 MIT 许可不覆盖 PICO 组件。

[中文 SDK 许可协议](https://lf3-static.bytednsdoc.com/obj/eden-cn/6810eh7nuvojps/terms/pico-sdk-data-terms.html)第三条第 1、4 款涉及面向 PICO 用户的应用分销、地区与权利声明。第 5 款涉及再许可和开源限制，第 6 款另有测试 SDK 约定。[英文 SDK 条款](https://sf16-va.tiktokcdn.com/obj/eden-va2/6810eh7nuvojps/terms/pico-sdk-terms-global.html)第 1–3 条区分面向 PICO 设备的目标代码应用与 SDK 副本。具体版本和地区请按适用协议核对。这些公开材料不足以确认含 6.3.4 运行库的构建在全球公开下载渠道的全部授权范围。
