package com.example.trip_logic

import android.content.Context
import android.location.LocationManager
import android.os.Build
import android.provider.Settings
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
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
