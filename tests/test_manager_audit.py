"""Tests for skills/enum-keyed-family/scripts/manager_audit.py."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills" / "enum-keyed-family" / "scripts" / "manager_audit.py"

FIXTURE = {
    "ItemTypes.h": """enum class ItemKind
{
    Alpha,
    Beta,
    Count
};

class ItemBase
{
public:
    virtual ~ItemBase() = default;
    ItemKind kind() const;
    virtual void render() = 0;
};
""",
    "ItemAlpha.h": """#include "ItemTypes.h"

class ItemAlpha : public ItemBase
{
public:
    ItemKind kind() const;
    void render() override;
    void sharedStep();
    void resetAlpha();
};
""",
    "ItemBeta.h": """#include "ItemTypes.h"

class ItemBeta : public ItemBase
{
public:
    ItemKind kind() const;
    void render() override;
    void sharedStep();
    void resetBeta();
};
""",
    "ItemManager.h": """#include "ItemTypes.h"
#include "ItemAlpha.h"
#include "ItemBeta.h"
#include <memory>

class ItemManager
{
public:
    std::shared_ptr<ItemBase> get(ItemKind kind) const;
    ItemBase* legacySlot(ItemKind kind);
    void createAll();
};

class ItemSingleton
{
public:
    static ItemManager& getSingleItemManager();
    ItemSingleton() = delete;
};
""",
    "ItemManager.cpp": """#include "ItemManager.h"

std::shared_ptr<ItemBase> ItemManager::get(ItemKind kind) const
{
    return mItems[static_cast<std::size_t>(kind)];
}

ItemBase* ItemManager::legacySlot(ItemKind kind)
{
    return mItems[static_cast<std::size_t>(kind)].get();
}
""",
    "CallerOne.cpp": """#include "ItemManager.h"
#include "ItemAlpha.h"

void useOne(ItemManager& manager)
{
    ItemAlpha* alpha = static_cast<ItemAlpha*>(manager.get(ItemKind::Alpha).get());
    alpha->resetAlpha();
}
""",
    "CallerTwo.cpp": """#include "ItemManager.h"
#include "ItemAlpha.h"

void useTwo(ItemManager& manager)
{
    ItemAlpha* alpha = static_cast<ItemAlpha*>(manager.get(ItemKind::Alpha).get());
    alpha->resetAlpha();
}
""",
    "Handlers.cpp": """void Handlers::onAlphaAdded(int id) {}
void Handlers::onBetaAdded(int id) {}
void Handlers::onGammaAdded(int id) {}
""",
    "Labels.h": """#include "ItemTypes.h"

const char* labelFor(ItemKind kind);
""",
}

MINIMAL = {
    "ItemTypes.h": """enum class ItemKind
{
    Alpha,
    Count
};

class ItemBase
{
public:
    virtual ~ItemBase() = default;
    virtual void render() = 0;
};
""",
}


class ManagerAuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="manager-audit-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def build(self, files):
        root = self.tmp / "src"
        for relpath, text in files.items():
            path = root / relpath
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return root

    def run_audit(self, root, *extra):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(root)] + list(extra),
            capture_output=True,
            text=True,
        )

    def audit_json(self, root, *extra):
        result = self.run_audit(root, "--json", *extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_report_prints_all_sections(self):
        root = self.build(FIXTURE)
        result = self.run_audit(root)
        self.assertEqual(result.returncode, 0, result.stderr)
        for heading in ("== 1.", "== 2.", "== 3.", "== 4.", "== 5."):
            self.assertIn(heading, result.stdout)
        self.assertIn("header pulls in its own subclasses: ItemAlpha, ItemBeta", result.stdout)
        self.assertIn("getSingleItemManager", result.stdout)

    def test_manager_candidate_and_header_imports(self):
        data = self.audit_json(self.build(FIXTURE))
        self.assertTrue(data["managers"])
        manager = data["managers"][0]
        self.assertEqual(manager["file"], "ItemManager.h")
        self.assertEqual(manager["family"], "ItemBase")
        self.assertEqual(manager["kind"], "table")
        self.assertEqual(manager["subclasses"], 2)
        self.assertEqual(manager["headerImports"], ["ItemAlpha", "ItemBeta"])

    def test_downcast_leak_across_two_files(self):
        data = self.audit_json(self.build(FIXTURE))
        target = data["targets"]["ItemAlpha"]
        self.assertEqual(target["casts"], 2)
        self.assertEqual(target["files"], ["CallerOne.cpp", "CallerTwo.cpp"])
        leaked = {item["target"]: item for item in data["leakedTargets"]}
        self.assertIn("ItemAlpha", leaked)

    def test_repeated_handler_group(self):
        data = self.audit_json(self.build(FIXTURE))
        self.assertEqual(len(data["handlerGroups"]), 1)
        group = data["handlerGroups"][0]
        self.assertEqual(group["file"], "Handlers.cpp")
        self.assertEqual(group["count"], 3)
        self.assertEqual(group["words"], ["Alpha", "Beta", "Gamma"])

    def test_min_group_filters_handlers(self):
        data = self.audit_json(self.build(FIXTURE), "--min-group", "4")
        self.assertEqual(data["handlerGroups"], [])

    def test_shared_members_exclude_pure_virtuals(self):
        data = self.audit_json(self.build(FIXTURE))
        shared = {item["base"]: item for item in data["sharedMembers"]}
        self.assertIn("ItemBase", shared)
        repeated = shared["ItemBase"]["repeated"]
        self.assertIn("sharedStep", repeated)
        self.assertNotIn("render", repeated)
        self.assertNotIn("kind", repeated)

    def test_ownership_smell_raw_pointer_accessor(self):
        data = self.audit_json(self.build(FIXTURE))
        reasons = [item["why"] for item in data["ownershipSmells"]]
        self.assertIn("accessor returns a raw pointer", reasons)
        texts = [item["text"] for item in data["ownershipSmells"]]
        self.assertTrue(any("legacySlot" in text for text in texts))

    def test_singleton_layer_recognised(self):
        data = self.audit_json(self.build(FIXTURE))
        names = {item["name"]: item for item in data["singletons"]}
        self.assertIn("getSingleItemManager", names)
        self.assertTrue(names["getSingleItemManager"]["manager"])

    def test_text_by_enum_is_flagged(self):
        data = self.audit_json(self.build(FIXTURE))
        names = {item["name"] for item in data["textByEnum"]}
        self.assertIn("labelFor", names)

    def test_minimal_tree_has_no_findings(self):
        data = self.audit_json(self.build(MINIMAL))
        self.assertEqual(data["managers"], [])
        self.assertEqual(data["leakedTargets"], [])
        self.assertEqual(data["ownershipSmells"], [])
        self.assertEqual(data["handlerGroups"], [])

    def test_missing_root_exits_2(self):
        result = self.run_audit(self.tmp / "nope")
        self.assertEqual(result.returncode, 2)
        self.assertIn("root not found", result.stderr)


if __name__ == "__main__":
    unittest.main()
