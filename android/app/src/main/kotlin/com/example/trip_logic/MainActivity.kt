// Lets the app open Google Maps and check the phone's location setting.

package com.example.trip_logic

import android.content.Context
import android.content.ActivityNotFoundException
import android.content.Intent
import android.location.LocationManager
import android.os.Build
import android.net.Uri
import android.provider.Settings
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    // Connects the app with two Android features that Flutter does not offer itself. One opens routes in
    // Google Maps and accepts only its directions links, and the other reads the phone's main location switch.
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "trip_logic/itinerary_navigation")
            .setMethodCallHandler { call, result ->
                if (call.method != "openMaps") {
                    result.notImplemented()
                    return@setMethodCallHandler
                }
                val uri = Uri.parse(call.arguments as? String ?: "")
                if (uri.scheme != "https" || uri.host != "www.google.com" || uri.path != "/maps/dir/") {
                    result.success(false)
                    return@setMethodCallHandler
                }
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, uri).setPackage("com.google.android.apps.maps"))
                    result.success(true)
                } catch (_: ActivityNotFoundException) {
                    result.success(false)
                } catch (_: SecurityException) {
                    result.success(false)
                }
            }
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "trip_logic/device_location")
            .setMethodCallHandler { call, result ->
                if (call.method != "isLocationEnabled") {
                    result.notImplemented()
                    return@setMethodCallHandler
                }
                val manager = getSystemService(Context.LOCATION_SERVICE) as LocationManager
                val enabled = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                    manager.isLocationEnabled
                } else {
                    Settings.Secure.getInt(contentResolver, Settings.Secure.LOCATION_MODE, 0) != 0
                }
                result.success(enabled)
            }
    }
}
