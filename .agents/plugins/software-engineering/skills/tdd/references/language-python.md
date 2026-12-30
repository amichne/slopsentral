# Python: how to run the check

The core of this skill says what to prove. This page says how to prove it with pytest.

The [check specification](executable-check-contract.md#check-specification) shows a
complete pytest example.

- `classname` is the module path with dots. For a method, add the class, as in
  `tests.test_page.TestPaging`.
- `name` holds the parameters of a parametrized test, as in `test_resumes[3]`.
- An assertion gives `failure`. A broken fixture and an import error give `error`.
  Neither `error` is a valid RED for missing behavior.
- After an import error, the report has no entry for the declared test. The record
  gives `NOT_COLLECTED`. Repair the import first.
- pytest runs the selected test each time, so it needs no rerun option.
- Use the `tmp_path` fixture for files. Do not use a module or session fixture for
  state that a test changes.

For a claim about types, use the strict type checker of the repository as the check.
