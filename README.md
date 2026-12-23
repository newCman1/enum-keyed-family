# enum-keyed-family

**English** | [简体中文](README.zh-CN.md)

An [Agent Skill](https://agentskills.io/specification) that guides AI coding agents on **when to build (and when to skip)** the C++ `Manager + Enum + Base` pattern — plus a read-only scanner to catch header and downcast leaks.

## Why This Exists: Agent Coding Problems Solved

When AI coding agents design multi-variant C++ modules (handlers, parsers, providers, plugins), they commonly hit four architectural mistakes:

| Agent Failure Mode | What Goes Wrong in Practice | How `enum-keyed-family` Fixes It |
|---|---|---|
| **Over-engineering small tasks** | Jumps straight to `Singleton + Factory + Manager` for 2–3 classes or simple enum-to-text lookups | Enforces a **3-step decision gate** — skips manager/singleton unless earned |
| **Header coupling** | `ItemManager.h` includes every concrete subclass; editing 1 subclass forces module-wide rebuilds | `ItemManager.h` depends **only on `ItemKind` + `ItemBase`**; subclasses live strictly in `.cpp` |
| **Downcast & `switch` leaks** | Repeats `switch(kind)` + `static_cast<ItemAlpha*>(...)` across caller files | Contains downcasts to **one site** on the subclass itself (`ItemAlpha::from(mgr)`) |
| **Fragile construction & state** | Uses positional array init (`{new Alpha, new Beta}`), hides missing cases with `default:`, returns raw pointers, or makes session state a global singleton | Requires exhaustive `switch` (no `default:`, caught by `-Wswitch`), consistent `shared_ptr`, and separate `XxxSingleton` |

> **General C++ vs Qt:** This is a **pure C++** architecture pattern (examples below use standard C++). In **Qt** projects, `XxxBase` should inherit `QObject` directly as one middle base class rather than adding a separate non-`QObject` mixin, and `manager_audit.py` automatically filters out Qt framework virtuals (`paintEvent`, `eventFilter`, etc.).

---

## Decision Flow: Should You Even Build This?

Most code needs none of this pattern. Pay each layer **only** when the previous step isn't enough:

```mermaid
flowchart TD
    Q1{"1. Real duplicated logic across types?"} -- "No (2-3 types, or data/text only)" --> S1["Stop: use plain structs or a constexpr lookup table"]
    Q1 -- "Yes" --> A1["Step 1: Common Base + virtual methods"]
    A1 --> Q2{"2. >=5 members, shared API, & callers pick by key?"}
    Q2 -- "No" --> S2["Stop at Step 1: plain polymorphism is enough"]
    Q2 -- "Yes" --> A2["Step 2: Add XxxManager (Enum + Base + create switch)"]
    A2 --> Q3{"3. Must one instance be shared process-wide?"}
    Q3 -- "No (per-session / testable)" --> S3["Stop at Step 2: keep XxxManager constructible per owner"]
    Q3 -- "Yes" --> A3["Step 3: Add XxxSingleton::getSingleXxxManager()"]
```

### When to Use vs Skip

| Situation | Verdict |
|---|---|
| `>=5` subclasses, one shared API, visible repetition, callers look up by enum key | **Use `Manager + Enum + Base`** |
| Only `2-3` members, or little shared behavior | **Skip** — plain polymorphism or concrete members |
| Mapping an enum to text, labels, or constants | **Skip** — use a `constexpr` array or `switch` |
| Callers share no common API (every call immediately casts) | **Skip** — wrong abstraction; don't force a common base |

---

## Target Architecture & Dependency Direction

`ItemManager.h` never includes `ItemAlpha.h` or `ItemBeta.h`. Only `ItemManager.cpp` maps enum -> concrete subclass.

```mermaid
flowchart TB
    Callers["Callers (ask by ItemKind, never switch + cast)"] -->|"shared lookup"| Singleton["ItemSingleton (Step 3 only)\ngetSingleItemManager()"]
    Callers -->|"session lookup"| ManagerH
    Singleton --> ManagerH["ItemManager.h (knows ItemKind + ItemBase ONLY)\nget(ItemKind) -> ItemBasePtr, all(), createAll()"]
    ManagerH --> ManagerCPP["ItemManager.cpp (ONLY enum -> subclass map)\ncreate(ItemKind) switch without default:\nmItems[Count] of shared_ptr"]
    ManagerCPP -->|"owns"| Base["ItemBase (abstract)\nItemBase(ItemKind), kind(), render() = 0"]
    Base -->|"subclassed by"| Alpha["ItemAlpha\nItemAlpha::from(mgr) (single cast site)"]
    Base -->|"subclassed by"| Beta["ItemBeta"]
```

---

## Before / After Examples

### 1. Header Dependencies
Keep subclass includes out of the manager header so editing one subclass does not trigger a codebase-wide rebuild.

```cpp
// ❌ Before (ItemManager.h) — header coupled to every concrete subclass
#include "ItemAlpha.h"
#include "ItemBeta.h"

// ✅ After (ItemManager.h) — depends ONLY on enum + base
#include "ItemBase.h"                          // declares ItemKind and ItemBase
// ItemAlpha.h / ItemBeta.h are included ONLY inside ItemManager.cpp
```

### 2. Ownership & Table Construction
Use a consistent smart pointer handle and an exhaustive `switch` (no `default:`) so `-Wswitch -Werror=switch` catches forgotten enum values at compile time.

```cpp
// ❌ Before — raw pointer + positional array (silently breaks if enum order changes)
ItemBase* get(ItemKind kind);
ItemManager::ItemManager() : mItems{new ItemAlpha(), new ItemBeta()} {}

// ✅ After — shared_ptr end-to-end + exhaustive switch in ItemManager.cpp
std::shared_ptr<ItemBase> get(ItemKind kind) const;

std::shared_ptr<ItemBase> ItemManager::create(ItemKind kind)
{
    switch (kind) {                            // the ONLY enum -> class mapping
    case ItemKind::Alpha:
        return std::make_shared<ItemAlpha>(mContext);
    case ItemKind::Beta:
        return std::make_shared<ItemBeta>(mContext);
    case ItemKind::Count:
        break;                                 // no default: compiler catches missing cases
    }
    return nullptr;                            // fallback for out-of-range integer casts
}
```

### 3. Downcast Containment
When a caller genuinely needs a subclass-specific method, keep the cast in **one place on the subclass itself** — never scatter `static_cast` across caller files.

```cpp
// ❌ Before — downcast duplicated across CallerOne.cpp, CallerTwo.cpp, CallerThree.cpp
auto* alpha = static_cast<ItemAlpha*>(manager.get(ItemKind::Alpha).get());
alpha->resetAlpha();

// ✅ After — one Level-A accessor on ItemAlpha itself (uses static_pointer_cast once)
// In CallerOne.cpp:
if (auto alpha = ItemAlpha::from(manager))
    alpha->resetAlpha();
```

### 4. Singleton Isolation (Step 3 Only)
Keep `ItemManager` constructible for tests and sessions; put process-wide sharing in a separate class.

```cpp
// ❌ Before — ItemManager::instance() forces every test/session into global state

// ✅ After — separate class beside a plain constructible ItemManager
class ItemSingleton final {
public:
    static ItemManager& getSingleItemManager();
    ItemSingleton() = delete;
    ItemSingleton(const ItemSingleton&) = delete;
    ItemSingleton& operator=(const ItemSingleton&) = delete;
};
```

### 5. Automated Leak Detection (`manager_audit.py`)
The bundled scanner detects header leaks, repeated downcasts across files, and raw-pointer ownership issues automatically:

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

---

## Contents

- `skills/enum-keyed-family/SKILL.md` — 3-step decision order, class shape, singleton layer, table filling, downcast levels (A/B/C), and 9-item audit checklist.
- `skills/enum-keyed-family/scripts/manager_audit.py` — fast, regex-based read-only C++ scanner for manager header leaks, downcast spread, repeated handlers, base bloat, and raw-pointer getters (no compiler/AST dependencies).
- `tests/` — unit tests for the scanner.

## Install

```bash
git clone https://github.com/newCman1/enum-keyed-family.git
ln -s "$PWD/enum-keyed-family/skills/enum-keyed-family" ~/.pi/agent/skills/enum-keyed-family
```

- **Pi package:** `pi install git:github.com/newCman1/enum-keyed-family`
- **Claude Code:** symlink to `~/.claude/skills/enum-keyed-family`
- **Per-project:** symlink to `.agents/skills/enum-keyed-family`

*(Keep the directory name `enum-keyed-family` so it matches `name` in `SKILL.md`.)*

## Use

```text
/skill:enum-keyed-family audit the handler registry under src/handlers
```

Run the scanner directly:

```bash
cd skills/enum-keyed-family
python3 scripts/manager_audit.py --root <source root>
# Optional flags: --json | --min-group 4 | --all-casts
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
