package core

fun age(window: Window): Long = System.currentTimeMillis() - window.startedAt
