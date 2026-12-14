package com.khai.tracker.core.network

data class ApiConfig(
    val baseUrl: String,
    val timeoutSeconds: Long = 30,
)
