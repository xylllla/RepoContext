import pytest

from repo_context.dataset.patch import DiffParseError, changed_files_from_patch, parse_unified_diff


def test_unified_diff_parser_tracks_old_and_new_lines():
    patch = """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ -4,2 +4,2 @@
-    total = value + 1
+    total = value + 2
     return total
"""

    file_diff = parse_unified_diff(patch)[0]
    hunk = file_diff.hunks[0]

    assert file_diff.old_path == "sample.py"
    assert file_diff.new_path == "sample.py"
    assert hunk.old_start == 4
    assert hunk.old_count == 2
    assert hunk.new_start == 4
    assert hunk.new_count == 2
    assert hunk.old_touched_lines() == [4]
    assert hunk.old_context_lines() == [5]
    assert hunk.lines[0].old_line == 4
    assert hunk.lines[0].new_line is None
    assert hunk.lines[1].old_line is None
    assert hunk.lines[1].new_line == 4


def test_changed_file_extraction_classifies_added_deleted_renamed_and_tests():
    patch = """diff --git a/new_module.py b/new_module.py
new file mode 100644
--- /dev/null
+++ b/new_module.py
@@ -0,0 +1,1 @@
+VALUE = 1
diff --git a/deleted_module.py b/deleted_module.py
deleted file mode 100644
--- a/deleted_module.py
+++ /dev/null
@@ -1,1 +0,0 @@
-VALUE = 1
diff --git a/old_name.py b/new_name.py
rename from old_name.py
rename to new_name.py
--- a/old_name.py
+++ b/new_name.py
@@ -1,1 +1,1 @@
-VALUE = 1
+VALUE = 2
diff --git a/tests/test_sample.py b/tests/test_sample.py
--- a/tests/test_sample.py
+++ b/tests/test_sample.py
@@ -1,1 +1,1 @@
-VALUE = 1
+VALUE = 2
"""

    changed = changed_files_from_patch(patch)

    assert [item.change_type for item in changed] == ["added", "deleted", "renamed", "modified"]
    assert changed[0].available_in_base is False
    assert changed[1].available_in_base is True
    assert changed[2].old_path == "old_name.py"
    assert changed[2].new_path == "new_name.py"
    assert changed[3].is_test_file is True


def test_malformed_diff_raises_error():
    patch = """diff --git a/sample.py b/sample.py
--- a/sample.py
+++ b/sample.py
@@ bad header @@
 context
"""

    with pytest.raises(DiffParseError):
        parse_unified_diff(patch)
