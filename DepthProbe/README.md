# 真实环境深度示例

独立的 Kotlin 源文件，不在 OrbitSpatial 默认构建中。仅在获准使用 SpatialML 的测试项目中集成，先确认设备能力、权限及适用条款。

需要 Android 35、Kotlin 协程、PICO Spatial SDK 6.3.4 的 `com.pico.spatial.ml:securemr` 和 `com.pico.spatial.ml:readback`。测试应用需声明并请求 `com.picovr.permission.SPATIAL_DATA`。仅在用户主动开始、应用处于前台并获得许可后，从生命周期协程调用 `DepthProbe.sample`，失焦时取消。示例本身没有启动入口，也不保存或上传数据。

[深度接口](https://developer.picoxr.com/spatial-api/6.3.4/spatialml/securemr/com.pico.spatial.ml.securemr/-pipeline/get-depth-map.html)输出 128 行 × 160 列浮点读数，单位米。按 `rawMeters[y * WIDTH + x]` 读取，提交和返回时间均为本地时间，不能作为传感器曝光时间。正有限值只用于初筛。此代码无法提供虚拟应用窗口的距离或视频内容的深度。只做过编译验证。
