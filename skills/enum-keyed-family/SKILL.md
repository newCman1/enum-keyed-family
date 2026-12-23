---
name: enum-keyed-family
description: "Design or audit an enum-keyed factory/manager dispatching a subclass family (createFunc/getFunc/singleton manager) and containing caller downcasts. Use only when building or refactoring such a registry."
license: MIT
---

# Manager + Enum + Common Base (Architecture)

Architectural pattern and boundary guide: when a family of subclasses should be managed behind an enum
and common base, how dependencies and ownership boundaries are drawn, and how downcasts are contained.
**Most code needs none of it** - pay each piece only when the situation asks. (For general C++ coding
mechanics such as pointer/cast operators, condition shape, or comment style, see `cpp-coding-rules`.)

## Decide in this order

```text
1. Real repetition to extract?         -> parent + virtual methods, nothing else
2. Callers must pick one by key?       -> add the manager: enum + table + get/create
3. Must that key answer process-wide?  -> add the singleton class: getSingleXxxManager()
```

- **Step 1 is the common answer.** A base + virtuals already removes the duplication; the rest buys
  nothing until a caller really picks by key. Names alone are only a hint - confirm the bodies repeat.
  Value types that merely share a signature are not a family: one struct per kind, no common base.
- A manager is step 2: worth it at >=5 members, one caller-facing API, visible repetition.
- A singleton is step 3, and earned: a manager holding a session or request state is one per owner.
- Skipping steps is normal; building step 3 to reach step 1 is not.
- With frameworks like Qt, step 1's base is often a **middle class** of `QObject` (signals and methods in one class),
  not a second, framework-less mixin. When only a subset of siblings shares extra preconditions or helpers,
  introduce an intermediate base class rather than stuffing empty virtual no-ops into `XxxBase`.

| Situation | Verdict |
|---|---|
| >=5 members, one shared API, visible repetition, callers pick by key | use it |
| Same kind, little repetition, or 2-3 members | skip - plain polymorphism, or a table |
| "Get a constant/text by enum" | skip - table or array |
| Callers share no API surface (each uses its own) | skip - "base + cast" everywhere |
| Runtime-registered subclasses | possible, but you own lifetime and thread safety |

## Shape

```text
                      callers: ask by key (their own manager or the singleton),
                              never switch(kind) + cast
                                        │
                                        ▼
  ╔════════════════════════ XxxSingleton ════════════════════════╗   step 3 only:
  ║  static XxxManager& getSingleXxxManager()   one per process  ║   a class of its own,
  ╚════════════════════════════╤═════════════════════════════════╝   beside the manager
                               ▼
  ╔═════════════════════════ XxxManager ═════════════════════════╗
  ║  XxxBasePtr get(XxxKind)         lookup, returns the base    ║
  ║  XxxBasePtr create(XxxKind, ctx) the only enum -> class map  ║  private,
  ║  void       createAll(ctx)       fills the table via create  ║  in the .cpp
  ║  list       all()                "do X to everyone", one loop║
  ╚════════════════════════════╤═════════════════════════════════╝
                               │ owns array<shared_ptr<XxxBase>, XxxKind::Count>
                               ▼
  ┌─ XxxManager.cpp ─────────────────────────────────────────────┐
  │  create: switch (kind) { case XxxKind::A: return make_shared<XxxSubA>(ctx); …
  │                          case XxxKind::Count: break; }   no `default:`
  │          return nullptr;   // fallback for out-of-range integer casts
  └────┬───────────────────┬───────────────────┬─────────────────┘
       ▼                   ▼                   ▼
     XxxSubA              XxxSubB              XxxSubC      own API, own state
      └────────────────────┴────────────────────┘
                           │ derive from
                           ▼
  ┌─ XxxBase (abstract) ─────────────────────────────────────────┐
  │  virtual ~XxxBase() = default;   the table owns subclasses   │
  │  XxxBase(XxxKind)  kind()   the key lives in the base        │
  │  only what callers share AND the siblings repeat             │
  └──────────────────────────────────────────────────────────────┘

  a caller that needs the member's own API (one cast site on the subclass itself, so XxxManager.h stays clean):
      XxxSubB::from(mgr)->subApi()   // defined on XxxSubB; XxxManager.h needs no forward decl or subclass include
```

- The interface depends on **enum + base only**; the subclass table stays in the `.cpp`. Importing
  every subclass *there* is by design - only the header must not.
- `get` hands out long-lived members (add a `shared_ptr<const XxxBase> get(...) const` overload if
  callers need read-only access), `create` builds disposable ones; swapping them loses or rebuilds
  state. Only the singleton entry is `static`; a stateful manager has no static members.
- The base declares only what callers share, plus the key (`XxxBase(XxxKind)`, non-virtual
  `kind()`) and a virtual destructor - the table deletes through it, no subclass repeats a `kind()`
  body, and the member's key cannot drift from its slot.
- `all()` is worth adding: "do X to everyone" becomes a loop, not a `switch`.

## Singleton layer

A **class of its own** beside the manager, not a method on it: the manager stays a plain object
(sessions, tests, previews construct their own), and the process-wide stateful one gets one entry named
`getSingleXxxManager()`. Never `manager()`, `instance()` or `get()`. If a stateless, read-only shared instance is needed (e.g., for offline previews or default metadata),
name it for its purpose (`readOnlyDefaults()` / `previewXxx()`), never `getSingle*`; it may live as
a free helper or a static factory on the manager since it holds no mutable session state.

```cpp
class XxxSingleton final {
public:
    static XxxManager& getSingleXxxManager();     // the same manager on every call
    XxxSingleton() = delete;
    XxxSingleton(const XxxSingleton&) = delete;
    XxxSingleton& operator=(const XxxSingleton&) = delete;
};

XxxManager& XxxSingleton::getSingleXxxManager()
{
    static XxxManager instance;                   // C++11: thread-safe first use, destroyed once
    return instance;
}
```

- Function-local static, not `new` and not a lazy-init flag: one thread-safe construction, no
  static-init order problem. Do not reach it from another static object's destructor.
- A shared instance is read-only in practice: state one caller changes behind another's back is a bug.
- Keep the manager constructible - that is what keeps it testable and lets a session own its own.

## Filling the table

`create` is the only enum -> class map and stays private; `createAll` is public (a manager may be
built in two steps) and a no-op once filled.

```cpp
void XxxManager::createAll()
{
    if (mFilled)
        return;                                      // fill once: keep the members' state
    for (std::size_t i = 0; i < mItems.size(); ++i)
        mItems[i] = create(static_cast<XxxKind>(i));
    mFilled = true;
}
```

- Test "filled" with a flag (or an all-non-null scan), not `mItems.front()`.
- Give the key a sentinel (`Count`) and size the table from it, so the two cannot drift. An
  array-indexed registry assumes **contiguous enum values starting at `0`** (`0 .. Count - 1`); if the
  domain enum carries sparse wire/protocol codes, map through a table or `unordered_map` instead of
  indexing directly. Place an invalid `None`/`Unknown` sentinel *after* `Count` unless a null-object
  instance actually occupies that slot.
- **No `default:` label** in `create`: `-Wswitch` reports a new value only when the switch is
  exhaustive, and `-Werror=switch` makes that the hard stop. Always follow the `switch` with a
  fallback `return nullptr;` for out-of-range integer casts. Never fill the table positionally in a
  constructor - the order mirrors the enum and a mistake stays silent.
- Never invent a value for an invalid key: an unset or out-of-range key answers "nothing" (an empty
  smart pointer), never another slot. Keep the registry's handle type consistent end-to-end: `get`
  returns the same smart-pointer handle the table holds, never `*m[i]` or a downgraded raw pointer.

## Downcasts: three levels

```text
A  one cast on the subclass itself (e.g. XxxSubB::from(mgr))    keeps XxxManager.h free of forward decls & subclass includes
B  the accessor returns the concrete type                      <- when few callers need B's API (e.g. XxxSubB::from)
C  push what callers need onto the base                         <- base API only
```

Base API only -> C; a few callers need the member's API -> B (or a single Level-A helper on the
subclass itself, never one cast helper per caller file); almost all of them -> the family split is
wrong, back to step 1.
Architectural anti-patterns: repeating a downcast to the same subclass across multiple caller files
(even wrapped in each caller's own private helper); `switch(kind)` + cast repeated across files; a
base inflated into a god interface; one generic registry base for managers that only look alike.

## Evolution

1. The manager holds concrete members and imports every subclass - fine below ~5 members.
2. The registry moves into the implementation; the interface keeps enum + base. Do it when a subclass
   header change triggers wide rebuilds.
3. Runtime registration, with explicit lifetime and thread-safety rules - only when the set really
   changes while the program runs.

What each manager owns is what a base cannot express: its `create` switch and its second key (a
request kind, an item name, a block type). Two or more **structurally identical** managers justify
extracting the skeleton once - `Registry<XxxBase, Kind>` with `get(kind)` and a fill-once
`createAll(create)`, in the lowest layer both may include. The invariant stays a test assertion
("enum == slot == member kind()"); no base can make it.

## Audit checklist

| # | Problem | Signal |
|---|---|---|
| 1 | Enum and subclass deps in one file | manager interface imports ~= subclass count |
| 2 | Same target cast in two or more files | cast sites outside the owning family |
| 3 | Per-item handlers repeated (`onXxxAdded/Removed/Renamed`) | same suffix >=3 times |
| 4 | One new member edits >3 files | shotgun surgery |
| 5 | Base method only one or two members use | step 1 done too broadly |
| 6 | Registry filled positionally, enum without a sentinel | `array{SubA(), SubB()}` in a ctor |
| 7 | `get` hands out raw pointers or a dereferenced slot | `return *m[i]`, `XxxBase* get(...)` |
| 8 | `create`/`get` swapped | state lost, or long-lived objects rebuilt |
| 9 | Singleton on a manager that holds per-session state | two sessions share one table |

Sections 1-5 of the script cover items 1, 2, 3, 5, 7; 4, 6, 8, 9 need a read:

```bash
python3 scripts/manager_audit.py --root <source root>     # --json / --min-group 4 / --all-casts
```

The checklist is language-neutral - search import/using lines instead of `#include`, the
checked/unchecked cast spellings instead of `static_cast`. The script parses C++ only.

## Verify

- One new member costs: enum value + subclass + one case in `create`. More than that, the split is wrong.
- Read casts by *place*: one target in one file is fine; the same target in two files already leaked.
- The repeated-name section must show the repetition that justified the extraction; low counts mean no
  base and no manager. Signals, pure virtuals and framework virtuals are dropped automatically.
- Could this have been a plain function call or a table lookup? Then it is over-designed - simplify.
