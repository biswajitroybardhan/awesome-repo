package com.khai.tracker.core.model

data class Patient(
    val id: String,
    val displayName: String,
    val abhaAddress: String? = null,
)
