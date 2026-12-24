# Shared shapes

Use this when code in two languages, builds, or repositories handles one
serialized shape. The goal: no field can change in the writer while the reader
still builds.

## Find the author

The author is the declaration that the writer of the bytes uses. A schema file
is the author only when the writer is generated from it. For each shape, list
the writer, every reader, and every test fixture that repeats the shape.

Bind each output to its one type at the call that writes it. A function that
accepts any value and encodes it lets a command print a shape that nobody
declared.

## Generate the readers' types

- Project the author's declarations. Do not write an intermediate copy.
- The writer decides which fields are optional. Read this from its encoder, and
  not from a sample. An empty list, a null, and an omitted field are three
  different results.
- Refuse each form that the projection cannot state exactly, such as a custom
  encoder, an open value, or two types with one name. A refusal stops the
  generator. A loose type hides the gap.
- Project a closed set of strings from its constants, so that a new variant
  changes the reader's type.
- Commit the generated file when the reader's build cannot run the generator.
  Mark it as generated, and make the build compare every byte.

Expect the first generation to contradict the hand-written reader. Examine each
difference: the reader is wrong, or the author states less than it guarantees.
In the second case, put the guarantee into the author's type.

## Remove the run-time checks

When one build produces both sides, delete the reader's shape checks. Keep one
cast from raw text to the generated type, in the only function that obtains the
text. Remove or type every other function that can return that text.

When the reader accepts bytes from another build or version, it cannot rely on
this proof. Parse there, and generate the parser's type from the same author.
Declare a partial read as a named view of the author's type, so that a renamed
field still breaks the build.

## Prove it

Make these changes one at a time, and require a failure from the named step:

| Change | Rejected by |
| --- | --- |
| Rename a field, do not regenerate | The comparison of the generated file |
| Rename a field, regenerate | The reader's compiler |
| Add a variant to a closed set | The comparison of the generated file |
| Print another type from the same command | The writer's compiler |
| Read an output that no author declares | The reader's compiler |
| Read the raw text by another route | The reader's compiler or a static rule |
| Let a list become null | The reader's compiler |
