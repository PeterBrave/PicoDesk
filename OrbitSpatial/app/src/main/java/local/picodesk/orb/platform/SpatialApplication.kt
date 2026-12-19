package local.picodesk.orb.platform

import android.app.Application
import com.pico.spatial.ui.foundation.dsl.launch
import local.picodesk.orb.mainApp

/** Bind the sole shared-space entry point when Android creates this process. */
class SpatialApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        val renderWindow = ::mainApp
        launch(renderWindow)
    }
}
