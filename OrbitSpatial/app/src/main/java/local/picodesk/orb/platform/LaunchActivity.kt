package local.picodesk.orb.platform

import android.content.Intent
import android.os.Bundle
import android.provider.Settings
import androidx.compose.runtime.mutableStateOf
import com.pico.spatial.ui.platform.stub.SpatialLaunchActivity
import local.picodesk.orb.PinService
import local.picodesk.orb.OrbFeed
import android.content.pm.PackageManager
import android.Manifest

internal object Pairing {
    val key = mutableStateOf("")
    val pinned = mutableStateOf(false)
    val left = mutableStateOf(false)
}

class LaunchActivity : SpatialLaunchActivity() {
    private var requestPin=false
    private var voice=false
    private var asking=false
    private fun accept(source: Intent?) {
        val token=source?.getStringExtra("viewkey")
        source?.removeExtra("viewkey")
        if(token?.matches(Regex("[0-9a-f]{48}"))==true) {
            Pairing.key.value=token
            OrbFeed.control=source.getStringExtra("commandkey")?.takeIf { it.matches(Regex("[0-9a-f]{48}")) } ?: ""
            source.removeExtra("commandkey")
            voice=source.getStringExtra("voice")=="yes" && OrbFeed.control.isNotEmpty()
            Pairing.left.value=source.getStringExtra("side")=="left"
            requestPin=source.getStringExtra("presentation")=="pin" && Settings.canDrawOverlays(this)
        } else {
            requestPin=Pairing.key.value.isNotEmpty() && Settings.canDrawOverlays(this) && Pairing.pinned.value
            voice=PinService.mic!=null
        }
        Pairing.pinned.value=requestPin
        if(!requestPin)stopService(Intent(this,PinService::class.java))
    }
    override fun onCreate(savedInstanceState: Bundle?) {
        accept(intent)
        super.onCreate(savedInstanceState)
    }
    override fun onNewIntent(intent: Intent) {
        accept(intent)
        super.onNewIntent(intent)
        setIntent(intent)
        if(hasWindowFocus())launchPinned()
    }
    override fun onResume(){
        super.onResume()
        launchPinned()
    }
    @Deprecated("Android permission callback")
    override fun onRequestPermissionsResult(code:Int, permissions:Array<out String>, results:IntArray) {
        super.onRequestPermissionsResult(code,permissions,results)
        if(code==786){
            asking=false
            voice=results.firstOrNull()==PackageManager.PERMISSION_GRANTED
            window.decorView.post { if(hasWindowFocus())launchPinned() }
        }
    }
    override fun onWindowFocusChanged(focused:Boolean) {
        super.onWindowFocusChanged(focused)
        if(focused && !asking && requestPin)launchPinned()
    }
    private fun launchPinned(){
        if(!requestPin || asking)return
        if(voice && checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED){
            asking=true
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO),786)
            return
        }
        requestPin=false
        try {
            val ready=object: android.os.ResultReceiver(android.os.Handler(mainLooper)){
                override fun onReceiveResult(resultCode:Int,resultData:Bundle?) {
                    if(isFinishing||isDestroyed)return
                    if(resultCode==1)finishAndRemoveTask()
                    else Pairing.pinned.value=false
                }
            }
            startForegroundService(Intent(this,PinService::class.java)
                .putExtra("viewkey",Pairing.key.value).putExtra("ready",ready)
                .putExtra("left",Pairing.left.value).putExtra("voice",voice))
        }catch(_:Exception){Pairing.pinned.value=false}
    }
}
