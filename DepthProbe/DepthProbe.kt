package local.picodesk.depth

import android.content.Context
import android.content.pm.PackageManager
import android.os.SystemClock
import com.pico.spatial.ml.securemr.SpatialMLInstance
import com.pico.spatial.ml.securemr.SpatialMLSession
import com.pico.spatial.ml.securemr.Tensor
import com.pico.spatial.ml.readback.readbackContentSuspend
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout

/** Standalone integration probe. No activity, runtime prompts, transport or disk writes.
 * Permission and explicit user initiation are the host's responsibility.
 * Do not use either local timestamp as the physical exposure time.
 */
object DepthProbe {
    const val PERMISSION = "com.picovr.permission.SPATIAL_DATA"
    const val WIDTH = 160
    const val HEIGHT = 128

    data class Sample(
        val sequence: Int,
        val submittedNs: Long,
        val returnedNs: Long,
        val rawMeters: FloatArray,
        val positiveFinite: Int
    )

    private fun checkPermission(context: Context) {
        check(context.checkSelfPermission(PERMISSION) == PackageManager.PERMISSION_GRANTED) {
            "SPATIAL_DATA permission required"
        }
    }

    // Call only once at a time, in a lifecycle-bound coroutine. A callback gets
    // its own copy. Zero/NaN/infinite readings are never filled from the RGB image.
    suspend fun sample(context: Context, count: Int = 10, onFrame: (Sample) -> Unit) {
        require(count in 1..30)
        val app = context.applicationContext
        checkPermission(app)
        withTimeout(15_000L) {
            val instance = withContext(Dispatchers.Main.immediate) { SpatialMLInstance.create(app) }
            while (!instance.ready) delay(50)
            withContext(Dispatchers.IO) {
                checkPermission(app)
                val session = instance.createSession(SpatialMLSession.InitInfo(
                    WIDTH, HEIGHT, 0, 0, 0, SpatialMLSession.ContainerType.DISABLED))
                    ?: error("SpatialML depth session unavailable")
                val output = session.newGlobalTensor(Tensor.MultiDimensionalInitInfo(
                    Tensor.DataType.FLOAT32, intArrayOf(HEIGHT, WIDTH)))
                val pipeline = session.newPipeline()
                val slot = pipeline.newPlaceholderLike(output)
                pipeline.getDepthMap(slot)
                val bindings = mapOf(slot to output)
                var request = SystemClock.elapsedRealtimeNanos()
                pipeline.submit(bindings, null, null)
                val content = output.readbackContentSuspend()
                try {
                    repeat(count) { i ->
                        if (i > 0) {
                            delay(100)
                            checkPermission(app)
                            request = SystemClock.elapsedRealtimeNanos()
                            pipeline.submit(bindings, null, null)
                            content.updateSuspend()
                        }
                        val returned = SystemClock.elapsedRealtimeNanos()
                        currentCoroutineContext().ensureActive()
                        checkPermission(app)
                        val values = FloatArray(WIDTH * HEIGHT) { k -> content[k].toFloat() }
                        val positive = values.count { it.isFinite() && it > 0f }
                        check(positive > 0) { "No finite positive samples. Depth unavailable." }
                        onFrame(Sample(i, request, returned, values, positive))
                    }
                } finally {
                    content.close()
                }
            }
        }
    }
}
