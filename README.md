# enum-keyed-family

An [Agent Skill](https://agentskills.io/specification) for the "manager + enum + common base" pattern in C++: when to use it, how to shape it, and how to keep downcasts from leaking into caller files.

Most code needs none of it. The skill gives the decision order first — plain base class unless callers pick by key, singleton only when that key answers process-wide — then the rules for the manager, the fill-once table, and where a cast is allowed.

## Shape

```text
              callers: ask by key, never switch(kind) + cast
                              |
                              v
              +--------------------------------+
              | ItemSingleton   (step 3 only)  |
              |   static ItemManager&          |
              |     getSingleItemManager()     |
              +---------------+----------------+
                              |
                              v
              +--------------------------------+
              | ItemManager                    |
              |   get(ItemKind) -> shared_ptr  |   header sees enum + base only;
              |   all()                        |   ItemManager.h includes no subclass
              |   createAll()                  |
              |   -- private --                |
              |   create(ItemKind)             |   the only enum -> class map,
              |   mItems[Count] of shared_ptr  |   lives in ItemManager.cpp
              +---------------+----------------+
                              | owns
                              v
              +--------------------------------+
              | ItemBase (abstract)            |
              |   kind() const  render() = 0   |
              +-------+----------------+-------+
                      v                v
                  ItemAlpha        ItemBeta

  a caller that needs ItemAlpha's own API:
      ItemAlpha::from(manager)->resetAlpha()   one cast site, on the subclass itself
```

## Before / after

**1. What the header includes**

before:
```cpp
// ItemManager.h — knows every subclass
#include "ItemAlpha.h"
#include "ItemBeta.h"
```

after:
```cpp
// ItemManager.h — knows only the enum and the base
#include "ItemBase.h"
// ItemManager.cpp includes ItemAlpha.h / ItemBeta.h
```

**2. What `get` hands back**

before:
```cpp
ItemBase* get(ItemKind kind);                  // raw pointer, owner unclear
```

after:
```cpp
std::shared_ptr<ItemBase> get(ItemKind kind) const;   // same handle the table holds
```

**3. How the table is built**

before:
```cpp
ItemManager::ItemManager()
    : mItems{new ItemAlpha(), new ItemBeta()} {}   // positional: order must match the enum
```

after:
```cpp
std::shared_ptr<ItemBase> ItemManager::create(ItemKind kind)
{
    switch (kind) {                            // the only enum -> class map
    case ItemKind::Alpha:
        return std::make_shared<ItemAlpha>(mContext);
    case ItemKind::Beta:
        return std::make_shared<ItemBeta>(mContext);
    case ItemKind::Count:
        break;                                 // no default: -Wswitch catches a new member
    }
    return nullptr;                            // out-of-range cast -> nothing
}
```

**4. Where the downcast lives**

before — every caller repeats it:
```cpp
// CallerOne.cpp, CallerTwo.cpp, CallerThree.cpp ...
auto* alpha = static_cast<ItemAlpha*>(manager.get(ItemKind::Alpha).get());
alpha->resetAlpha();
```

after — one cast site, on the subclass itself:
```cpp
// CallerOne.cpp
ItemAlpha::from(manager)->resetAlpha();
```

The scanner reports 1, 2 and 4 before the fix:

```text
$ python3 skills/enum-keyed-family/scripts/manager_audit.py --root src
== 1. manager candidates ... ==
   ItemManager.h    includes=3    [table] get(ItemKind)
      family=ItemBase  subclasses=2  headerImports=2
      !! header pulls in its own subclasses: ItemAlpha, ItemBeta
== 2. downcast sites ... ==
   same target cast in >=2 files (1 of 1 targets):
      ItemAlpha                2 casts / 2 files: CallerOne.cpp, CallerTwo.cpp
```

## Contents

- `skills/enum-keyed-family/SKILL.md` — decision order, class shape, singleton layer, table filling, downcast rules, audit checklist.
- `skills/enum-keyed-family/scripts/manager_audit.py` — scans a C++ tree for the checklist signals; read-only, no dependencies.
- `tests/` — unit tests for the scanner.

Pairs with [cpp-coding-rules](https://github.com/newCman1/cpp-coding-rules) for general C++ style.

## Install

```bash
git clone https://github.com/newCman1/enum-keyed-family.git
ln -s "$PWD/enum-keyed-family/skills/enum-keyed-family" ~/.pi/agent/skills/enum-keyed-family
```

Or as a Pi package: `pi install git:github.com/newCman1/enum-keyed-family`. Claude Code uses `~/.claude/skills/enum-keyed-family`, a per-project install uses `.agents/skills/enum-keyed-family`. The directory name must stay `enum-keyed-family` (it matches `name` in `SKILL.md`).

## Use

```text
/skill:enum-keyed-family audit the handler registry under src/handlers
```

```bash
cd skills/enum-keyed-family
python3 scripts/manager_audit.py --root <source root>   # parses C++
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
