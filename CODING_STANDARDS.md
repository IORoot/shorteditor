# Coding standards

Read during review. These are judgement calls that no tool checks. Mechanical rules belong in the linter or CI instead.

## Names and states

- Name a set of states once, as a type or constant, and use that name everywhere. Do not repeat the literal strings in several places.
- Do not use a sentinel value to mean something else. An empty string, `null` or `undefined` must mean one thing per field. If a value can mean more than one thing, make it an explicit union or a separate field.
- Use the words in `GLOSSARY.md` for domain concepts. If a concept is missing there, add it before the code relies on it.

## Arguments

- Do not pass boolean flags as positional arguments. Pass named options, so the call site says what the flag does.
- When two layers pass the same few values, bundle them into one type rather than threading each value through every layer.

## Shared rules

- Keep one function for each rule. If a preview and an action decide the same thing, both call that one function. Do not copy the rule into both places.
- Do not write the same cleanup or scan loop twice. Extract it.

## Tests

- Write each test to fail before the change it covers. If it passes straight away, the behaviour already existed, and the report should say so.
- Test behaviour the user can see, not the order of internal calls.
