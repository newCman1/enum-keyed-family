# enum-keyed-family

[English](README.md) | **简体中文**

一个指导 AI 编程助手**何时应该使用（以及何时必须跳过）** C++ `Manager + Enum + Base` 模式的 [Agent Skill](https://agentskills.io/specification)，并附带只读 C++ 扫描脚本用于揪出头文件耦合与强转泄漏。

## 解决 AI Coding Agent 的什么问题

当 AI 编程助手设计多变体 C++ 模块（如处理器、解析器、提供者、插件族）时，最容易踩中以下四类架构坑：

| Agent 常见失误 | 实际踩坑表现 | `enum-keyed-family` 如何解决 |
|---|---|---|
| **小需求过度设计** | 只有 2–3 个类、或仅仅按枚举查文本/常量，却强行套上 `Singleton + Factory + Manager` | 强制走 **3 步决策门禁**——没达到门槛直接跳过，绝不盲目套壳 |
| **头文件耦合重编** | `ItemManager.h` 直接 `#include` 所有具体子类；改 1 个子类触发全模块重编译 | `ItemManager.h` **只依赖 `ItemKind` + `ItemBase`**；子类头文件全部收敛到 `.cpp` |
| **强转与 `switch` 四处泄漏** | 调用方到处复制 `switch(kind)` + `static_cast<ItemAlpha*>(...)` | 下转型严格收口到子类自身的**唯一入口**（`ItemAlpha::from(mgr)`） |
| **构造脆弱与状态污染** | 构造函数按位置初始化 `{new Alpha, new Beta}`、用 `default:` 掩盖漏枚举、返回裸指针，或把会话状态做成全局单例 | 强制无 `default:` 穷举 `switch`（由 `-Wswitch` 拦截）、全程 `shared_ptr`、全局共享拆出独立 `XxxSingleton` |

> **通用 C++ 与 Qt 说明：** 本模式和下方示例均为**纯标准 C++**。在 **Qt** 项目中，`XxxBase` 应直接继承 `QObject` 作为单基类（不要再额外套无框架 mixin），且扫描器 `manager_audit.py` 会自动过滤 Qt 框架虚函数（如 `paintEvent`、`eventFilter` 等）。

---

## 决策流程：到底该不该用这套模式？

大多数代码根本不需要这套模式。只有当前一步解决不了时，才往下加一层：

```mermaid
flowchart TD
    Q1{"1. 多个类型之间存在真实重复逻辑？"} -- "否（仅 2-3 个类型，或纯数据/查表）" --> S1["停止：直接用普通结构体或 constexpr 查表"]
    Q1 -- "是" --> A1["第 1 步：提取公共基类 + 虚函数"]
    A1 --> Q2{"2. >=5 个成员、统一对外 API 且调用方按枚举键查找？"}
    Q2 -- "否" --> S2["止步第 1 步：普通多态已足够"]
    Q2 -- "是" --> A2["第 2 步：引入 XxxManager（枚举 + 基类 + create switch）"]
    A2 --> Q3{"3. 必须全局进程级共享同一份实例？"}
    Q3 -- "否（按会话持有 / 需独立单测）" --> S3["止步第 2 步：保持 XxxManager 可按需构造"]
    Q3 -- "是" --> A3["第 3 步：新增 XxxSingleton::getSingleXxxManager()"]
```

### 使用与跳过对照表

| 场景 | 结论 |
|---|---|
| `>=5` 个子类、共享同一套对外 API、存在明显重复、调用方按枚举键查实例 | **使用 `Manager + Enum + Base`** |
| 只有 `2-3` 个成员，或几乎没有共同行为 | **跳过** — 用普通多态或直接持有具体成员 |
| 按枚举映射文案、标签或常量 | **跳过** — 用 `constexpr` 数组或 `switch` |
| 调用方没有公共 API（每次拿到都得强转） | **跳过** — 抽象本身不成立，不要硬凑基类 |

---

## 目标架构与依赖方向

`ItemManager.h` 绝不 `#include` `ItemAlpha.h` 或 `ItemBeta.h`。只有 `ItemManager.cpp` 负责把枚举映射到具体子类。

```mermaid
flowchart TB
    Callers["调用方（只按 ItemKind 查询，禁止 switch + 强转）"] -->|"全局共享查询"| Singleton["ItemSingleton（仅第 3 步）\ngetSingleItemManager()"]
    Callers -->|"按会话查询"| ManagerH
    Singleton --> ManagerH["ItemManager.h（只知道 ItemKind + ItemBase）\nget(ItemKind) -> ItemBasePtr, all(), createAll()"]
    ManagerH --> ManagerCPP["ItemManager.cpp（唯一 enum -> 子类映射）\ncreate(ItemKind) 无 default: 的 switch\nmItems[Count] 存 shared_ptr"]
    ManagerCPP -->|"持有"| Base["ItemBase（抽象基类）\nItemBase(ItemKind), kind(), render() = 0"]
    Base -->|"派生"| Alpha["ItemAlpha\nItemAlpha::from(mgr)（唯一强转点）"]
    Base -->|"派生"| Beta["ItemBeta"]
```

---

## 改前 / 改后对比示例

### 1. 头文件依赖隔离
把子类 `#include` 移出管理器头文件，修改任意子类不再波及全模块重编译。

```cpp
// ❌ 改前 (ItemManager.h) — 头文件耦合所有具体子类
#include "ItemAlpha.h"
#include "ItemBeta.h"

// ✅ 改后 (ItemManager.h) — 仅依赖枚举与基类
#include "ItemBase.h"                          // 声明 ItemKind 与 ItemBase
// ItemAlpha.h / ItemBeta.h 仅在 ItemManager.cpp 内部包含
```

### 2. 所有权与建表方式
全链路使用一致的智能指针句柄，并在 `create` 中写无 `default:` 的穷举 `switch`，让 `-Wswitch -Werror=switch` 在编译期拦截漏掉的新枚举项。

```cpp
// ❌ 改前 — 裸指针 + 按位置初始化数组（枚举顺序一变就会静默错位）
ItemBase* get(ItemKind kind);
ItemManager::ItemManager() : mItems{new ItemAlpha(), new ItemBeta()} {}

// ✅ 改后 — 全程 shared_ptr + ItemManager.cpp 内穷举 switch
std::shared_ptr<ItemBase> get(ItemKind kind) const;

std::shared_ptr<ItemBase> ItemManager::create(ItemKind kind)
{
    switch (kind) {                            // 唯一的枚举 -> 子类映射点
    case ItemKind::Alpha:
        return std::make_shared<ItemAlpha>(mContext);
    case ItemKind::Beta:
        return std::make_shared<ItemBeta>(mContext);
    case ItemKind::Count:
        break;                                 // 不写 default: 编译器自动拦截新增枚举
    }
    return nullptr;                            // 越界整数强转的兜底返回
}
```

### 3. 下转型收口
当调用方确实需要某个子类的专属方法时，把强转收口在**子类自身的单一接口上**，绝不在多个调用方文件里散落 `static_cast`。

```cpp
// ❌ 改前 — 下转型在 CallerOne.cpp、CallerTwo.cpp、CallerThree.cpp 中四处复制
auto* alpha = static_cast<ItemAlpha*>(manager.get(ItemKind::Alpha).get());
alpha->resetAlpha();

// ✅ 改后 — 子类自身提供唯一的 Level-A 访问入口（内部只写一次 static_pointer_cast）
// CallerOne.cpp 中：
if (auto alpha = ItemAlpha::from(manager))
    alpha->resetAlpha();
```

### 4. 单例层隔离（仅第 3 步）
保持 `ItemManager` 可独立构造（便于单元测试与多会话持有），全局唯一实例放在旁边的独立单例类中。

```cpp
// ❌ 改前 — ItemManager::instance() 迫使所有单测和会话共享全局状态

// ✅ 改后 — 独立单例类，与可自由构造的 ItemManager 解耦
class ItemSingleton final {
public:
    static ItemManager& getSingleItemManager();
    ItemSingleton() = delete;
    ItemSingleton(const ItemSingleton&) = delete;
    ItemSingleton& operator=(const ItemSingleton&) = delete;
};
```

### 5. 自动扫描器揪出泄漏（`manager_audit.py`）
内置只读扫描器自动检测头文件依赖泄漏、跨文件重复强转和裸指针所有权问题：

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

## 仓库内容

- `skills/enum-keyed-family/SKILL.md` — 3 步决策顺序、类结构、单例层、建表规范、A/B/C 三级下转型收口与 9 项审计清单。
- `skills/enum-keyed-family/scripts/manager_audit.py` — 基于正则的只读 C++ 快速扫描雷达，检测管理器头文件泄漏、强转扩散、重复回调、基类膨胀与裸指针访问器（无需编译器/AST 依赖）。
- `tests/` — 扫描器的单元测试。

## 安装

```bash
git clone https://github.com/newCman1/enum-keyed-family.git
cp -r "$PWD/enum-keyed-family/skills/enum-keyed-family" ~/.pi/agent/skills/enum-keyed-family
```

- **Pi package：** `pi install git:github.com/newCman1/enum-keyed-family`
- **Claude Code：** 放到 `~/.claude/skills/enum-keyed-family`
- **项目级：** 放到 `.agents/skills/enum-keyed-family`

*（目录名需保持为 `enum-keyed-family`，与 `SKILL.md` 中的 `name` 一致。）*

## 使用

```text
/skill:enum-keyed-family audit the handler registry under src/handlers
```

直接运行扫描脚本：

```bash
cd skills/enum-keyed-family
python3 scripts/manager_audit.py --root <源码根目录>
# 可选参数：--json | --min-group 4 | --all-casts
```

## 测试

```bash
python3 -m unittest discover -s tests -v
```

## 开源协议

MIT — 详见 [LICENSE](LICENSE)。
