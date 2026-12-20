plugins {
    id("com.android.application") version "8.13.2"
    id("org.jetbrains.kotlin.android") version "2.1.20"
    id("org.jetbrains.kotlin.plugin.compose") version "2.1.20"
}

android {
    namespace = "local.picodesk.orb"
    compileSdk = 35
    defaultConfig {
        applicationId = "local.picodesk.orb"
        minSdk = 35
        targetSdk = 35
        versionCode = 5
        versionName = "1.4-source"
        ndk { abiFilters += "arm64-v8a" }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    buildFeatures { compose = true }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_11)
    }
}

dependencies {
    implementation(platform("com.pico.spatial:bom:6.3.4"))
    implementation("com.pico.spatial.core:core")
    implementation("com.pico.spatial.ui:platform")
    implementation("com.pico.spatial.ui:foundation")
    implementation("com.pico.spatial.ui:design")
    implementation("com.pico.spatial.sense:sense")
    implementation("com.pico.spatial.tracking:tracking")
    implementation("androidx.core:core-ktx:1.13.0")
    implementation("androidx.appcompat:appcompat:1.6.1")
    implementation("androidx.annotation:annotation:1.7.0")
}

// Spatial supplies the corresponding Compose artifacts for this runtime.
configurations.configureEach {
    for (artifact in listOf("ui", "ui-graphics", "ui-text")) {
        exclude(group = "androidx.compose.ui", module = artifact)
    }
    exclude(group = "androidx.compose.foundation", module = "foundation")
}
