# Build rules: Kotlin settings

Use this to close the gaps that the [build rules](build-rules.md) probe finds in a
Kotlin build. Paths start at [the assets](../assets/build-rules/rules.json) directory,
except `scripts/`, which starts at the skill directory.

- Add each line of `kotlin/config/compiler.args` to the compiler arguments. In Gradle:

```kotlin
freeCompilerArgs.addAll(layout.settingsDirectory.file("config/build-rules/compiler.args").asFile.readLines())
```

- Merge `kotlin/config/detekt.yml`. Put `detektMain`, `detektTest` and the task of
  each other compilation in `check`. The plain `detekt` task has no types, so it
  skips these rules and passes.
- Run the syntax lint of the `kotlin-design-practices` skill. Only it rejects a
  downcast with `as`, a `@Suppress` that names a group such as `"all"`, and a
  `return` inside an expression or a lambda.
