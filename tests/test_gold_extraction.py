from pathlib import Path

import pytest

from repo_context.dataset.gold import extract_edit_gold
from repo_context.dataset.patch import DiffParseError, parse_unified_diff

FIXTURE_REPO = Path(__file__).resolve().parent / "fixtures" / "patch_repo"


def symbols_for(patch: str) -> set[str]:
    extraction = extract_edit_gold(FIXTURE_REPO, patch)
    return {symbol.symbol for symbol in extraction.gold_edit_symbols}


def test_maps_standalone_function_edit():
    patch = """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -5,1 +5,1 @@
-    total = value + 1
+    total = value + 2
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"standalone"}
    assert extraction.symbol_gold_status == "complete"


def test_maps_class_method_edit():
    patch = """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -13,1 +13,1 @@
-        result = item.strip()
+        result = item.strip().lower()
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"Worker.process"}
    assert extraction.symbol_gold_status == "complete"


def test_maps_deletion_using_old_side_lines():
    patch = """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -14,2 +14,0 @@
-        if not result:
-            return "empty"
"""

    assert symbols_for(patch) == {"Worker.process"}


def test_maps_pure_insertion_inside_existing_method_by_old_anchor():
    patch = """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -13,0 +14,1 @@
+        result = result.replace("-", " ")
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"Worker.process"}
    assert extraction.symbol_gold_status == "complete"


def test_module_level_edit_does_not_create_file_pseudo_symbol():
    patch = """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -1,1 +1,1 @@
-CONFIG = {"mode": "basic"}
+CONFIG = {"mode": "strict"}
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert extraction.gold_edit_files == ["sample.py"]
    assert extraction.gold_edit_symbols == []
    assert extraction.symbol_gold_status == "unavailable"
    assert extraction.patch_metadata.symbol_unavailable_edits == 1


def test_maps_class_level_attribute_edit_to_class():
    patch = """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -10,1 +10,1 @@
-    kind = "worker"
+    kind = "processor"
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert [(symbol.symbol, symbol.symbol_type) for symbol in extraction.gold_edit_symbols] == [
        ("Worker", "class")
    ]


def test_maps_multiple_hunks_in_one_file_to_all_symbols():
    patch = """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -5,1 +5,1 @@
-    total = value + 1
+    total = value + 2
@@ -19,1 +19,1 @@
-        self.state = None
+        self.state = "reset"
"""

    assert symbols_for(patch) == {"standalone", "Worker.reset"}


def test_maps_multiple_files():
    patch = """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -5,1 +5,1 @@
-    total = value + 1
+    total = value + 2
diff --git a/other.py b/other.py
--- a/other.py
+++ b/other.py
@@ -2,1 +2,1 @@
-    return value * 2
+    return value * 3
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert extraction.gold_edit_files == ["sample.py", "other.py"]
    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"standalone", "other"}


def test_added_file_is_not_base_retrieval_target():
    patch = """diff --git a/new_module.py b/new_module.py
new file mode 100644
--- /dev/null
+++ b/new_module.py
@@ -0,0 +1,2 @@
+def added():
+    return True
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert extraction.changed_files[0].change_type == "added"
    assert extraction.changed_files[0].available_in_base is False
    assert extraction.gold_edit_files == []
    assert extraction.gold_edit_symbols == []
    assert extraction.patch_metadata.has_new_files is True
    assert extraction.patch_metadata.no_base_symbol_edits == 1
    assert extraction.symbol_gold_status == "unavailable"


def test_deleted_file_uses_base_file_for_symbol_mapping():
    patch = """diff --git a/deleted_module.py b/deleted_module.py
deleted file mode 100644
--- a/deleted_module.py
+++ /dev/null
@@ -1,3 +0,0 @@
-def doomed():
-    value = 1
-    return value
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert extraction.changed_files[0].change_type == "deleted"
    assert extraction.gold_edit_files == ["deleted_module.py"]
    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"doomed"}
    assert extraction.patch_metadata.has_deleted_files is True


def test_test_file_is_separated_from_implementation_gold():
    patch = """diff --git a/tests/test_sample.py b/tests/test_sample.py
--- a/tests/test_sample.py
+++ b/tests/test_sample.py
@@ -4,1 +4,1 @@
-    assert standalone(1) == 2
+    assert standalone(2) == 3
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert extraction.gold_test_files == ["tests/test_sample.py"]
    assert extraction.gold_edit_files == []
    assert extraction.gold_edit_symbols == []
    assert extraction.symbol_gold_status == "unavailable"


def test_adversarial_in_function_insertion_maps_to_existing_function():
    patch = """diff --git a/adversarial.py b/adversarial.py
--- a/adversarial.py
+++ b/adversarial.py
@@ -5,3 +5,4 @@
 def foo():
     a = 1
+    print(a)
     b = 2
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"foo"}
    assert extraction.symbol_gold_status == "complete"
    assert extraction.patch_metadata.no_base_symbol_edits == 0


def test_adversarial_new_top_level_function_after_existing_function_is_no_base_symbol():
    patch = """diff --git a/adversarial.py b/adversarial.py
--- a/adversarial.py
+++ b/adversarial.py
@@ -10,2 +10,5 @@
 def terminal():
     return 1
+
+def bar():
+    return 2
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == set()
    assert extraction.patch_metadata.no_base_symbol_edits == 1
    assert extraction.no_base_symbol_edits[0].reason == "inserted block declares symbol unavailable in base"
    assert extraction.symbol_gold_status == "unavailable"


def test_adversarial_new_method_inside_existing_class_is_no_base_symbol():
    patch = """diff --git a/adversarial.py b/adversarial.py
--- a/adversarial.py
+++ b/adversarial.py
@@ -15,4 +15,7 @@
     def login(self):
         pass
 
+    def logout(self):
+        return None
+
     role = "guest"
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == set()
    assert extraction.patch_metadata.no_base_symbol_edits == 1
    assert extraction.symbol_gold_status == "unavailable"


def test_adversarial_module_level_assignment_edit_has_no_symbol_gold():
    patch = """diff --git a/adversarial.py b/adversarial.py
--- a/adversarial.py
+++ b/adversarial.py
@@ -1,1 +1,1 @@
-TIMEOUT = 10
+TIMEOUT = 20
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert extraction.gold_edit_files == ["adversarial.py"]
    assert extraction.gold_edit_symbols == []
    assert extraction.patch_metadata.symbol_unavailable_edits == 1
    assert extraction.symbol_gold_status == "unavailable"


def test_adversarial_import_only_edit_has_no_symbol_gold():
    patch = """diff --git a/adversarial.py b/adversarial.py
--- a/adversarial.py
+++ b/adversarial.py
@@ -2,1 +2,1 @@
-import os
+import sys
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert extraction.gold_edit_symbols == []
    assert extraction.patch_metadata.symbol_unavailable_edits == 1
    assert extraction.symbol_gold_status == "unavailable"


def test_adversarial_mixed_method_and_module_level_edit_is_partial():
    patch = """diff --git a/adversarial.py b/adversarial.py
--- a/adversarial.py
+++ b/adversarial.py
@@ -1,1 +1,1 @@
-TIMEOUT = 10
+TIMEOUT = 20
@@ -23,1 +23,1 @@
-        value = 1
+        value = 2
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"Existing.method"}
    assert extraction.patch_metadata.symbol_unavailable_edits == 1
    assert extraction.symbol_gold_status == "partial"


def test_adversarial_existing_method_modification_only_is_complete():
    patch = """diff --git a/adversarial.py b/adversarial.py
--- a/adversarial.py
+++ b/adversarial.py
@@ -23,1 +23,1 @@
-        value = 1
+        value = 2
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"Existing.method"}
    assert extraction.patch_metadata.symbol_unavailable_edits == 0
    assert extraction.patch_metadata.no_base_symbol_edits == 0
    assert extraction.symbol_gold_status == "complete"


def test_mixed_hunk_local_function_inside_method_is_not_no_base_symbol():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -10,2 +10,5 @@
     def method(self):
-        value = 1
+        value = 2
+        def helper():
+            return value
+        helper()
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"TailUser.method"}
    assert extraction.patch_metadata.no_base_symbol_edits == 0
    assert extraction.symbol_gold_status == "complete"


def test_mixed_hunk_local_async_function_inside_method_is_not_no_base_symbol():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -10,2 +10,5 @@
     def method(self):
-        value = 1
+        value = 2
+        async def func():
+            return value
+        return value
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"TailUser.method"}
    assert extraction.patch_metadata.no_base_symbol_edits == 0
    assert extraction.symbol_gold_status == "complete"


def test_pure_insertion_local_function_inside_method_maps_enclosing_method():
    patch = (
        "diff --git a/tail_cases.py b/tail_cases.py\n"
        "--- a/tail_cases.py\n"
        "+++ b/tail_cases.py\n"
        "@@ -10,4 +10,7 @@\n"
        "     def method(self):\n"
        "         value = 1\n"
        "+        def helper():\n"
        "+            return value\n"
        "+        helper()\n"
        " \n"
        "     def other(self):\n"
    )

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"TailUser.method"}
    assert extraction.patch_metadata.no_base_symbol_edits == 0
    assert extraction.symbol_gold_status == "complete"


def test_pure_insertion_local_function_inside_top_level_function_maps_enclosing_function():
    patch = (
        "diff --git a/tail_cases.py b/tail_cases.py\n"
        "--- a/tail_cases.py\n"
        "+++ b/tail_cases.py\n"
        "@@ -1,5 +1,8 @@\n"
        " def foo():\n"
        "     a = 1\n"
        "+    def helper():\n"
        "+        return a\n"
        "+    helper()\n"
        " \n"
        " \n"
        " def bar():\n"
    )

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"foo"}
    assert extraction.patch_metadata.no_base_symbol_edits == 0
    assert extraction.symbol_gold_status == "complete"


def test_pure_insertion_local_class_inside_top_level_function_maps_enclosing_function():
    patch = (
        "diff --git a/tail_cases.py b/tail_cases.py\n"
        "--- a/tail_cases.py\n"
        "+++ b/tail_cases.py\n"
        "@@ -1,5 +1,8 @@\n"
        " def foo():\n"
        "     a = 1\n"
        "+    class Local:\n"
        "+        pass\n"
        "+    return Local()\n"
        " \n"
        " \n"
        " def bar():\n"
    )

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"foo"}
    assert extraction.patch_metadata.no_base_symbol_edits == 0
    assert extraction.symbol_gold_status == "complete"


def test_tail_insertion_after_function_last_statement_before_next_symbol_maps_function():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -1,5 +1,6 @@
 def foo():
     a = 1
+    b = 2
 
 
 def bar():
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"foo"}
    assert extraction.symbol_gold_status == "complete"
    assert extraction.patch_metadata.no_base_symbol_edits == 0
    assert extraction.patch_metadata.unresolved_hunks == 0


def test_tail_insertion_at_eof_after_function_last_statement_maps_function():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -17,2 +17,3 @@
 def eof_func():
     a = 1
+    b = 2
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"eof_func"}
    assert extraction.symbol_gold_status == "complete"
    assert extraction.patch_metadata.no_base_symbol_edits == 0


def test_tail_insertion_same_position_new_top_level_function_is_no_base_symbol():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -1,5 +1,8 @@
 def foo():
     a = 1
+
+def baz():
+    return 2
 
 
 def bar():
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert extraction.gold_edit_symbols == []
    assert extraction.patch_metadata.no_base_symbol_edits == 1
    assert extraction.patch_metadata.unresolved_hunks == 0
    assert extraction.symbol_gold_status == "unavailable"


def test_tail_insertion_after_method_last_statement_maps_method():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -10,4 +10,5 @@
     def method(self):
         value = 1
+        value += 1
 
     def other(self):
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"TailUser.method"}
    assert extraction.symbol_gold_status == "complete"


def test_tail_insertion_new_method_inside_class_is_no_base_symbol():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -10,4 +10,7 @@
     def method(self):
         value = 1
+
+    def logout(self):
+        return None
 
     def other(self):
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert extraction.gold_edit_symbols == []
    assert extraction.patch_metadata.no_base_symbol_edits == 1
    assert extraction.patch_metadata.unresolved_hunks == 0
    assert extraction.symbol_gold_status == "unavailable"


def test_tail_insertion_class_level_method_after_base_class_end_is_no_base_symbol():
    patch = (
        "diff --git a/tail_cases.py b/tail_cases.py\n"
        "--- a/tail_cases.py\n"
        "+++ b/tail_cases.py\n"
        "@@ -13,5 +13,8 @@\n"
        "     def other(self):\n"
        "         pass\n"
        " \n"
        " \n"
        "+    def copy(self):\n"
        "+        return self\n"
        "+\n"
        " def eof_func():\n"
    )

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert extraction.gold_edit_symbols == []
    assert extraction.patch_metadata.no_base_symbol_edits == 1
    assert extraction.patch_metadata.unresolved_hunks == 0
    assert extraction.symbol_gold_status == "unavailable"


def test_mixed_hunk_class_tail_new_method_still_adds_no_base_symbol_evidence():
    patch = (
        "diff --git a/tail_cases.py b/tail_cases.py\n"
        "--- a/tail_cases.py\n"
        "+++ b/tail_cases.py\n"
        "@@ -10,8 +10,11 @@\n"
        "     def method(self):\n"
        "-        value = 1\n"
        "+        value = 2\n"
        " \n"
        "     def other(self):\n"
        "         pass\n"
        " \n"
        " \n"
        "+    def copy(self):\n"
        "+        return self\n"
        "+\n"
        " def eof_func():\n"
    )

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"TailUser.method"}
    assert extraction.patch_metadata.no_base_symbol_edits == 1
    assert extraction.patch_metadata.unresolved_hunks == 0
    assert extraction.symbol_gold_status == "partial"


def test_mixed_hunk_existing_method_signature_change_and_new_copy_method():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -13,2 +13,5 @@
-    def other(self):
+    def other(self) -> str:
         pass
+
+    def copy(self):
+        return self
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"TailUser.other"}
    assert "TailUser.copy" not in {symbol.symbol for symbol in extraction.gold_edit_symbols}
    assert extraction.patch_metadata.no_base_symbol_edits == 1
    assert extraction.patch_metadata.symbol_unavailable_edits == 0
    assert extraction.symbol_gold_status == "partial"


def test_mixed_hunk_signature_only_change_is_not_no_base_symbol():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -10,2 +10,2 @@
-    def method(self):
+    def method(self) -> int:
         value = 1
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {"TailUser.method"}
    assert extraction.patch_metadata.no_base_symbol_edits == 0
    assert extraction.symbol_gold_status == "complete"


def test_mixed_hunk_multiple_signature_changes_plus_one_new_method():
    patch = (
        "diff --git a/tail_cases.py b/tail_cases.py\n"
        "--- a/tail_cases.py\n"
        "+++ b/tail_cases.py\n"
        "@@ -10,5 +10,8 @@\n"
        "-    def method(self):\n"
        "+    def method(self) -> int:\n"
        "         value = 1\n"
        " \n"
        "-    def other(self):\n"
        "+    def other(self) -> None:\n"
        "         pass\n"
        "+\n"
        "+    def baz(self):\n"
        "+        return None\n"
    )

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert {symbol.symbol for symbol in extraction.gold_edit_symbols} == {
        "TailUser.method",
        "TailUser.other",
    }
    assert extraction.patch_metadata.no_base_symbol_edits == 1
    assert extraction.no_base_symbol_edits[0].reason == "inserted block declares symbol unavailable in base"
    assert extraction.symbol_gold_status == "partial"


def test_pure_insertion_without_reliable_anchor_is_unresolved_not_no_base_symbol():
    patch = """diff --git a/tail_cases.py b/tail_cases.py
--- a/tail_cases.py
+++ b/tail_cases.py
@@ -3,1 +3,2 @@
+    orphan = True
"""

    extraction = extract_edit_gold(FIXTURE_REPO, patch)

    assert extraction.gold_edit_symbols == []
    assert extraction.patch_metadata.no_base_symbol_edits == 0
    assert extraction.patch_metadata.unresolved_hunks == 1
    assert extraction.unresolved_hunks[0].reason == "pure insertion has no reliable base-side boundary"
    assert extraction.symbol_gold_status == "unavailable"


def test_malformed_diff_is_not_silent():
    patch = """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ malformed @@
 context
"""

    with pytest.raises(DiffParseError):
        parse_unified_diff(patch)
