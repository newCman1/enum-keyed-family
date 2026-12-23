# enum-keyed-family

An [Agent Skill](https://agentskills.io/specification) for the "manager + enum + common base" pattern in C++: when to use it, how to shape it, and how to keep downcasts from leaking into caller files.

## What it is for

A family of subclasses often grows a factory keyed by an enum, then callers start casting to subclasses in many files, and the base grows methods only two members use. This skill gives the decision order first — most code needs a plain base class and nothing more — then the rules for the manager, the optional singleton, the fill-once table, and where a cast is allowed.

## Before / after

| Before the skill | After |
|---|---|
| Every subclass family grows a manager, a table, and a singleton "just in case" | Decision order first: plain base + virtuals is the default, a manager needs callers picking by key, a singleton needs process-wide state |
| Manager header includes every subclass, so one member change rebuilds the world | Interface sees enum + base only; the enum → class switch lives in `.cpp`; `headerImports` is reported |
| `static_cast<SubB*>` repeated across caller files | One cast site on the subclass itself; the scanner lists casts per target and flags targets cast in ≥2 files |
| Table filled by position in a constructor, `get` hands out raw pointers | Fill-once table sized from a `Count` sentinel, `switch` without `default`, smart-pointer handle end-to-end — and smells reported |

## What is inside

- `skills/enum-keyed-family/SKILL.md` — decision order, class shape, singleton layer, table filling, downcast rules, and a 9-point audit checklist.
- `skills/enum-keyed-family/scripts/manager_audit.py` — scans a C++ tree for the checklist signals (manager headers importing subclasses, repeated casts to one target, repeated handlers, raw-pointer getters). Read-only, no dependencies.
- `tests/` — unit tests for the scanner (fixture tree is built in a temp dir).

Pairs with [cpp-coding-rules](https://github.com/newCman1/cpp-coding-rules) for general C++ style.

## Install

```bash
git clone https://github.com/newCman1/enum-keyed-family.git
ln -s "$PWD/enum-keyed-family/skills/enum-keyed-family" ~/.pi/agent/skills/enum-keyed-family
```

Or as a Pi package: `pi install git:github.com/newCman1/enum-keyed-family`. For Claude Code link the same skill directory into `~/.claude/skills/enum-keyed-family`; for a per-project install use `.agents/skills/enum-keyed-family`. The directory name must stay `enum-keyed-family` (it matches `name` in `SKILL.md`).

## Use

```text
/skill:enum-keyed-family audit the handler registry under src/handlers
```

```bash
cd skills/enum-keyed-family
python3 scripts/manager_audit.py --root <source root>
```

Needs Python 3 only. The script parses C++.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
