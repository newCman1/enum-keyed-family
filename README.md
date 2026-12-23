# enum-keyed-family

An [Agent Skill](https://agentskills.io/specification) for the "manager + enum + common base" pattern in C++: when to use it, how to shape it, and how to keep downcasts from leaking into caller files.

## What it is for

A family of subclasses often grows a factory keyed by an enum, then callers start casting to subclasses in many files, and the base grows methods only two members use. This skill gives the decision order first — most code needs a plain base class and nothing more — then the rules for the manager, the optional singleton, the fill-once table, and where a cast is allowed.

## What is inside

- `SKILL.md` — decision order, class shape, singleton layer, table filling, downcast rules, and a 9-point audit checklist.
- `scripts/manager_audit.py` — scans a C++ tree for the checklist signals (manager headers importing subclasses, repeated casts to one target, repeated handlers, raw-pointer getters). Read-only, no dependencies.

Pairs with [cpp-coding-rules](https://github.com/newCman1/cpp-coding-rules) for general C++ style.

## Install

```bash
git clone https://github.com/newCman1/enum-keyed-family.git ~/.pi/agent/skills/enum-keyed-family
```

Keep the directory name `enum-keyed-family` (it matches `name` in `SKILL.md`). For Claude Code use `~/.claude/skills/enum-keyed-family`, or `.agents/skills/enum-keyed-family` for a per-project install.

## Use

```text
/skill:enum-keyed-family audit the handler registry under src/handlers
```

```bash
python3 scripts/manager_audit.py --root <source root>
```

Needs Python 3 only. The script parses C++.

## License

MIT — see [LICENSE](LICENSE).
