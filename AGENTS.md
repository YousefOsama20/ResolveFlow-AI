# Python documentation

Apply this standard to new or changed Python modules, classes, functions, and methods in the backend, scripts, migrations, and tests.

- Use PEP 257 docstrings and PEP 484 type hints on function parameters and return values. Follow project conventions for implicit instance and class parameters.
- Use a concise one-line summary for simple functions. For complex functions, use Google-style sections for applicable arguments, return values or yields, and expected exceptions.
- Explain constraints, business rules, and side effects such as database writes, filesystem changes, and external API calls. Add examples where they clarify usage.
- Keep documentation aligned with the implementation. Preserve public behavior and API contracts when making documentation-only changes.
- Run the relevant lint and test checks before handing off Python changes.
