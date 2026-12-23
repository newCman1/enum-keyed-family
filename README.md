# enum-keyed-family

An [Agent Skill](https://agentskills.io/specification) for building or auditing an "enum-keyed family" in C++: a set of subclasses behind one abstract base, a manager that maps an enum key to the right subclass, and optionally a singleton exposing that manager process-wide — with the boundary rules that keep dependencies and downcasts from leaking.

## What problem it solves

A family of siblings usually starts as plain polymorphism. Later someone adds a factory keyed by an enum, then subclasses `#include` each other, then callers do `static_cast<SubB*>(get(kind))` in five files, then the base grows a method that only two members use. The pattern is useful, but unearned steps — and leaked casts — are what make these registries unmaintainable.

The skill gives the decision order first (**most code needs none of it**) and then the concrete shape: what the base declares, what stays in the `.cpp`, how the table is sized and filled, how the singleton layer is written, and where a downcast is allowed.

## What it contains

- **Decision order:** extract a parent + virtuals only when the bodies really repeat → add a manager when callers must pick by key → add the singleton only when that key answers process-wide. Includes a verdict table for when to skip each step and why a middle class of `QObject` is often the right base.
- **Shape:** interface sees enum + base only, the enum → class switch stays private in `.cpp`, the base carries the key (`kind()`) and a virtual destructor, `all()` for "do X to everyone".
- **Singleton layer:** a separate class named `getSingleXxxManager()`, function-local static, stateful managers stay constructible for sessions and tests.
- **Filling the table:** fill-once flag, contiguous enum starting at 0 with a `Count` sentinel, `switch` without `default:` (so `-Wswitch` catches a new member), fallback `return nullptr` for out-of-range casts, never invent a value for an invalid key.
- **Downcasts, three levels:** a cast on the subclass itself (`XxxSubB::from(mgr)`) keeps the manager header clean; an accessor returning the concrete type; or push the need onto the base. Repeating one target's cast across caller files is the leak.
- **Evolution & audit checklist:** when to move the registry into the implementation, when runtime registration is justified, and nine concrete smell signals to check.
- **`scripts/manager_audit.py`** — dependency-free scanner over a C++ tree that reports the checklist signals: manager candidates and how many subclasses a manager header imports, downcast sites per target and per file, repeated `onXxxAdded/Removed/Renamed` handlers, same-name members across siblings, and keyed accessors handing out raw pointers. `--json`, `--min-group`, `--all-casts`.

Pairs with [cpp-coding-rules](https://github.com/newCman1/cpp-coding-rules) for general C++ mechanics; this skill assumes those rules.

## Install

```bash
git clone https://github.com/newCman1/enum-keyed-family.git ~/.pi/agent/skills/enum-keyed-family
```

The directory name must stay `enum-keyed-family` (it matches the `name` in `SKILL.md`). For Claude Code, clone into `~/.claude/skills/enum-keyed-family`; for a per-project install, use `.agents/skills/enum-keyed-family` inside the repo.

## Use

```text
/skill:enum-keyed-family audit the handler registry under src/handlers
/skill:enum-keyed-family should this family get a manager or just a base class?
```

Scanner, from this skill directory:

```bash
python3 scripts/manager_audit.py --root <source root>              # checklist signals 1,2,3,5,7
python3 scripts/manager_audit.py --root <source root> --json
python3 scripts/manager_audit.py --root <source root> --min-group 4 --all-casts
```

Requires Python 3 only; read-only. The checklist itself is language-neutral (search import/using lines and cast spellings instead of `#include` / `static_cast`), but the script parses C++ only.

## License

MIT — see [LICENSE](LICENSE).
