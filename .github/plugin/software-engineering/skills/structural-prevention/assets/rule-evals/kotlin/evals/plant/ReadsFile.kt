package core

import java.nio.file.Files
import java.nio.file.Path

fun read(path: Path): String = Files.readString(path)
