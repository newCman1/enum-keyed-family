# enum-keyed-family

An [Agent Skill](https://agentskills.io/specification) for the "manager + enum + common base" C++ architecture: when a subclass family should sit behind an enum-keyed factory/manager, how ownership and dependencies are drawn around it, and how caller downcasts stay contained.

Most code needs none of this. The skill opens with the decision order — plain polymorphism first, manager only when callers really pick by key, singleton only when that key answers process-wide — and then gives the shape, the fill-once table rules, the three downcast levels, and an audit checklist. `scripts/manager_audit.py` scans a C++ tree for the checklist signals.

## Install

```bash
git clone https://github.com/newCman1/enum-keyed-family.git ~/.pi/agent/skills/enum-keyed-family
```

The directory name must stay `enum-keyed-family` (it matches the `name` in `SKILL.md`). For Claude Code, clone into `~/.claude/skills/enum-keyed-family`; for a per-project install, use `.agents/skills/enum-keyed-family` in the repo.

Pairs with [cpp-coding-rules](https://github.com/newCman1/cpp-coding-rules) for general C++ mechanics; this skill assumes those rules.

## Use

```text
/skill:enum-keyed-family audit the handler registry under src/handlers
```

Scanner (run from this skill directory):

```bash
python3 scripts/manager_audit.py --root <source root>              # checklist signals 1,2,3,5,7
python3 scripts/manager_audit.py --root <source root> --json
python3 scripts/manager_audit.py --root <source root> --min-group 4 --all-casts
```

Dependency-free, read-only, C++ spellings only; other languages need the equivalent searches by hand.

## License

MIT — see [LICENSE](LICENSE).
