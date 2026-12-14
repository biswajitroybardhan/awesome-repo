pluginManagement {
    includeBuild("build-logic")
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "KhaiTracker"

include(":app")
include(":core:model")
include(":core:network")
include(":core:database")
include(":core:crypto")
include(":core:fhir")
include(":features:onboarding")
include(":features:vitals")
include(":features:medicines")
include(":features:food")
include(":features:charts")
include(":features:lab-import")
include(":features:abdm")
include(":features:wearable")
include(":features:teleconsult")
include(":features:subscription")
include(":features:export")
include(":features:caregiver")
include(":features:settings")
