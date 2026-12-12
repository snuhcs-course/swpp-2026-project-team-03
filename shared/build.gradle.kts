plugins {
    kotlin("multiplatform")
    id("app.cash.sqldelight")
}

kotlin {
    jvm {
        compilerOptions.jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_11)
    }
    listOf(iosArm64(), iosSimulatorArm64()).forEach {
        it.binaries.framework {
            baseName = "RockyKit"
            isStatic = true
        }
    }

    sourceSets {
        commonMain.dependencies {
            api("io.ktor:ktor-client-core:3.2.3")
            api("org.jetbrains.kotlinx:kotlinx-serialization-json:1.9.0")
            api("app.cash.sqldelight:runtime:2.2.1")
        }
        jvmMain.dependencies { implementation("io.ktor:ktor-client-okhttp:3.2.3") }
        iosMain.dependencies {
            implementation("io.ktor:ktor-client-darwin:3.2.3")
            implementation("app.cash.sqldelight:native-driver:2.2.1")
        }
        commonTest.dependencies { implementation(kotlin("test")) }
        jvmTest.dependencies { implementation("app.cash.sqldelight:sqlite-driver:2.2.1") }
    }
}

sqldelight {
    databases {
        create("BandStore") { packageName.set("com.team3.rocky.db") }
    }
}
