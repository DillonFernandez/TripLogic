// Configures how the Android app is built and signed, and stops a release build without an upload key
// instead of signing it with a debug key.

import java.util.Properties

// The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
plugins {
    id("com.android.application")
    id("com.google.gms.google-services")
    id("dev.flutter.flutter-gradle-plugin")
}

val localVerification = providers.gradleProperty("tripLogicLocalVerification").orNull == "true"
val uploadProperties = rootProject.file("key.properties")
val signing = Properties()
if (!localVerification && uploadProperties.isFile) {
    uploadProperties.inputStream().use { signing.load(it) }
}

// TODO: Specify your own unique Application ID (https://developer.android.com/studio/build/application-id.html).
// You can update the version values in defaultConfig to match your application needs.
// For more information, see: https://flutter.dev/to/review-gradle-config.
android {
    namespace = "com.example.trip_logic"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "com.example.trip_logic"
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    if (!localVerification && uploadProperties.isFile) {
        signingConfigs.create("upload") {
            // Returns a signing value from key.properties and stops the build when it is missing.
            fun required(name: String) = signing.getProperty(name)?.takeIf { it.isNotBlank() }
                ?: throw GradleException("Missing signing property: $name")
            storeFile = rootProject.file(required("storeFile"))
            storePassword = required("storePassword")
            keyAlias = required("keyAlias")
            keyPassword = required("keyPassword")
            require(!keyAlias.equals("androiddebugkey", ignoreCase = true))
            require(storeFile!!.isFile && !storeFile!!.name.equals("debug.keystore", ignoreCase = true))
        }
    }

    buildTypes {
        release {
            signingConfig = if (localVerification) signingConfigs.getByName("debug")
                else signingConfigs.findByName("upload")
            if (localVerification) versionNameSuffix = "-local-verification"
        }
    }
}

tasks.matching { it.name == "preReleaseBuild" }.configureEach {
    doFirst {
        check(localVerification || uploadProperties.isFile) {
            "Release signing requires android/key.properties. For local QA only, set -PtripLogicLocalVerification=true."
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
