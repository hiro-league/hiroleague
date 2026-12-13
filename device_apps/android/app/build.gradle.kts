import java.util.Properties

plugins {
    id("com.android.application")
    id("kotlin-android")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// The release key (Ground B phase 3): android/key.properties names the key file and its passwords, both kept outside
// git (the master copy in LastPass). Every release build signs with it, so a new build installs over the last one.
// Before, release builds were signed with the debug key, which no later build can update. Without the file, a release
// build is signed with the debug key again, and says so.
val releaseKey = rootProject.file("key.properties")
val releaseKeyProperties = Properties().apply {
    if (releaseKey.exists()) releaseKey.inputStream().use { load(it) }
}

android {
    namespace = "com.hiroleague.device_apps"
    compileSdk = flutter.compileSdkVersion
    // Required by flutter_secure_storage, path_provider_android, sqlite3_flutter_libs
    ndkVersion = "27.0.12077973"

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }

    kotlinOptions {
        jvmTarget = JavaVersion.VERSION_11.toString()
    }

    defaultConfig {
        // TODO: Specify your own unique Application ID (https://developer.android.com/studio/build/application-id.html).
        applicationId = "com.hiroleague.device_apps"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        if (releaseKey.exists()) {
            create("release") {
                keyAlias = releaseKeyProperties.getProperty("keyAlias")
                keyPassword = releaseKeyProperties.getProperty("keyPassword")
                storeFile = file(releaseKeyProperties.getProperty("storeFile"))
                storePassword = releaseKeyProperties.getProperty("storePassword")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = if (releaseKey.exists()) {
                signingConfigs.getByName("release")
            } else {
                logger.warn(
                    "No android/key.properties: this release build is signed with the debug key, " +
                        "and can't install over a build signed with the release key.",
                )
                signingConfigs.getByName("debug")
            }
        }
    }
}

flutter {
    source = "../.."
}
