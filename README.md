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
              |   array<ptr, Count> mItems     |   lives in ItemManager.cpp
              +---------------+----------------+
                              | owns
                              v
              +--------------------------------+
              | ItemBase (abstract)            |
              |   key(kind)  render() = 0      |
              +-------+----------------+-------+
                      v                v
                  ItemAlpha        ItemBeta
                      ^                ^
                      |                |
              ItemAlpha::from(manager)   one cast site, on the subclass itself
```

## Before / after

**A manager that imports its own subclasses and fills the table positionally:**

```cpp
// ItemManager.h — before: one subclass change rebuilds every caller
#include "ItemAlpha.h"
#include "ItemBeta.h"

class ItemManager {
public:
    ItemBase* get(ItemKind kind);
private:
    std::array<ItemBase*, 2> mItems;
};

// ItemManager.cpp — before: order mirrors the enum, a mistake stays silent
ItemManager::ItemManager()
    : mItems{new ItemAlpha(), new ItemBeta()} {}
```

```cpp
// ItemManager.h — after: the header sees only the enum and the base
#include "ItemBase.h"
#include <memory>

class ItemManager {
public:
    std::shared_ptr<ItemBase> get(ItemKind kind) const;
    void createAll();
private:
    std::shared_ptr<ItemBase> create(ItemKind kind);
    std::array<std::shared_ptr<ItemBase>, static_cast<std::size_t>(ItemKind::Count)> mItems;
    bool mFilled = false;
};

// ItemManager.cpp — after: one enum -> class map, no default:, fallback for bad casts
std::shared_ptr<ItemBase> ItemManager::create(ItemKind kind)
{
    switch (kind) {
    case ItemKind::Alpha:
        return std::make_shared<ItemAlpha>(mContext);
    case ItemKind::Beta:
        return std::make_shared<ItemBeta>(mContext);
    case ItemKind::Count:
        break;
    }
    return nullptr;
}
```

**The same downcast copied into every caller file:**

```cpp
// CallerOne.cpp and CallerTwo.cpp — before: the cast leaked out of the family
auto* alpha = static_cast<ItemAlpha*>(manager.get(ItemKind::Alpha).get());
alpha->resetAlpha();

// after: one cast site, on the subclass itself; ItemManager.h stays clean
ItemAlpha::from(manager)->resetAlpha();
```

The scanner reports these before the fix:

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
