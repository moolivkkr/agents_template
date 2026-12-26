---
skill: house-style
description: The default code style and file layout for every new project, so two builds of the same brief look alike — formatting, naming, folders, one example per kind of file; the brief or existing code wins
version: "1.0"
tags:
  - conventions
  - style
  - structure
  - core
---

# House style

Two builds of one brief should look alike. A model that is free to choose picks differently each time, so these choices are made here once.
`impl_guidelines_agent` copies the parts for the project's stack into IMPLEMENTATION_GUIDELINES §0.5 and §1. Developers follow those.

**Order of authority:** existing code in the project, then what the owner's brief says, then this file, then the language pack's
examples. A deviation needs a reason next to it in §1. "Simpler for this project" is enough to leave a folder out, not to rename one.

## Every language

| Choice | Rule |
|---|---|
| Formatting | The formatter decides, in its default settings except as listed below, and CI checks it. Nobody formats by hand |
| Comments | Say why, not what. A public function gets one line when its name isn't enough |
| One file, one topic | Split when a file has two jobs. Don't create files for one-line helpers |
| Expected failures | Returned as values, with a short code from a closed list: `divide-by-zero`. Exceptions are for bugs |
| Pure logic | No framework, clock, network or storage in it. These are passed in |
| Tests | Beside the code, same name plus the language's test suffix. End-to-end tests in `e2e/`, acceptance in `tests/acceptance/` |
| **First of its kind** | The first finished file of a kind (reducer, component, handler, repository) is the pattern. A later one copies its structure, order and naming. Open it before you write the second |

## TypeScript and React

Prettier defaults (double quotes, semicolons, two spaces) with `printWidth: 100`. Named exports only. No barrel files inside `src/` of an app.

```text
src/
  main.tsx              start-up only
  App.tsx               providers, routes, the frame
  domain/<topic>.ts     pure logic; imports nothing from React, the browser or the rest of src/
  state/<screen>.ts     key or event reducer of one screen, pure
  ui/<Name>.tsx         components, one per file
  api/<resource>.ts     server calls (only with a server)
  storage.ts            the only file that touches localStorage (only when something is remembered)
  styles.css            all styles, light and dark, with custom properties
```

| Thing | Name |
|---|---|
| Component file and component | `Keypad.tsx`, `Keypad` |
| Any other file | `kebab-case.ts`, named after its topic: `expression.ts`, `date-range.ts` |
| Types | `PascalCase`; props are `KeypadProps` |
| Constants fixed at build time | `MAX_DIGITS`; any other `const` is `camelCase` |
| Reducer of a screen | `initialState`, `reduce(state, event)`, `view(state)` in `state/<screen>.ts` |
| Union tag | `kind` |

The three kinds of file, each shown once:

```typescript
// domain/percentage.ts
export type PercentageError = "divide-by-zero";
export type Result<T, E> =
  | { readonly ok: true; readonly value: T }
  | { readonly ok: false; readonly error: E };

export function percentageOf(part: number, whole: number): Result<number, PercentageError> {
  if (whole === 0) return { ok: false, error: "divide-by-zero" };
  return { ok: true, value: (part / whole) * 100 };
}
```

```typescript
// state/counter.ts
export interface State {
  readonly count: number;
}
export type Event = { readonly kind: "add"; readonly amount: number } | { readonly kind: "clear" };

export const initialState: State = { count: 0 };

export function reduce(state: State, event: Event): State {
  switch (event.kind) {
    case "add":
      return { ...state, count: state.count + event.amount };
    case "clear":
      return initialState;
  }
}

export function view(state: State): string {
  return String(state.count);
}
```

```tsx
// ui/Counter.tsx
import { useReducer } from "react";
import { initialState, reduce, view } from "../state/counter";

interface CounterProps {
  readonly label: string;
}

export function Counter({ label }: CounterProps) {
  const [state, send] = useReducer(reduce, initialState);
  return (
    <section aria-label={label}>
      <output>{view(state)}</output>
      <button type="button" onClick={() => send({ kind: "add", amount: 1 })}>
        Add
      </button>
    </section>
  );
}
```

## Other stacks

The folder tree and the examples are in the language pack; use its first "Project Structure" or "Module Conventions" tree as it is.

| Stack | Formatter | Layout and examples |
|---|---|---|
| Go | `gofmt`, golangci-lint | `languages/go.md` § Project Structure, § Error Handling |
| Python | `ruff format`, `ruff check` | `languages/python.md` |
| Java | google-java-format | `languages/java.md` |
| Rust | `rustfmt` | `languages/rust.md` |
| TypeScript server | Prettier as above | `languages/typescript.md` § Module Conventions, without barrel files |
