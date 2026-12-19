package local.picodesk.orb

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.key
import androidx.compose.ui.Modifier
import androidx.compose.ui.viewinterop.AndroidView
import com.pico.spatial.ui.foundation.dsl.DefaultWindowContainer
import com.pico.spatial.ui.foundation.dsl.SpatialAppScope
import com.pico.spatial.ui.foundation.hover.disableSpatialHoverEffect
import local.picodesk.orb.platform.Pairing

// Remain in Shared Space even when a user taps the orb.
fun mainApp(scope: SpatialAppScope) = with(scope) {
    DefaultWindowContainer {
        if (!Pairing.pinned.value) {
            key(Pairing.key.value, Pairing.left.value) {
                Box(Modifier.fillMaxSize().disableSpatialHoverEffect(true)) {
                    AndroidView(
                        factory = { ctx -> OrbView(ctx, Pairing.key.value, false, Pairing.left.value) },
                        modifier = Modifier.fillMaxSize()
                    )
                }
            }
        }
    }
}
