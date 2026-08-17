from repo_context.dataset.schema import (
    SCHEMA_VERSION,
    ChangedFile,
    DatasetInstance,
    GoldSymbol,
    PatchMetadata,
)


def test_dataset_instance_round_trips_and_normalizes_paths():
    instance = DatasetInstance(
        schema_version=SCHEMA_VERSION,
        instance_id="fixture-1",
        source="unit-test",
        repo="local/fixture",
        base_commit="abc123",
        issue_title="Login failure",
        problem_statement="Password checks fail",
        query="Login fails when password is valid",
        gold_edit_files=["src\\auth.py", "./src/auth.py"],
        gold_test_files=["tests\\test_auth.py"],
        changed_files=[
            ChangedFile(old_path="src\\auth.py", new_path="src/auth.py", change_type="modified"),
        ],
        gold_edit_symbols=[
            GoldSymbol(file="src\\auth.py", symbol="Auth.login", symbol_type="method", start_line=10, end_line=20),
            GoldSymbol(file="src/auth.py", symbol="Auth.login", symbol_type="method", start_line=10, end_line=20),
        ],
        symbol_gold_status="partial",
        patch_metadata=PatchMetadata(no_base_symbol_edits=1, symbol_unavailable_edits=1),
    )

    loaded = DatasetInstance.from_json(instance.to_json())

    assert loaded.schema_version == "0.2"
    assert loaded.problem_statement == "Password checks fail"
    assert "issue_body" not in loaded.to_dict()
    assert loaded.gold_edit_files == ["src/auth.py"]
    assert loaded.gold_test_files == ["tests/test_auth.py"]
    assert len(loaded.gold_edit_symbols) == 1
    assert loaded.changed_files[0].available_in_base is True
    assert loaded.symbol_gold_status == "partial"
    assert loaded.patch_metadata.no_base_symbol_edits == 1
    assert loaded.patch_metadata.symbol_unavailable_edits == 1


def test_dataset_instance_requires_base_commit():
    try:
        DatasetInstance(
            schema_version=SCHEMA_VERSION,
            instance_id="fixture-2",
            source="unit-test",
            repo="local/fixture",
            base_commit="",
            issue_title="",
            problem_statement="",
            query="query",
        )
    except ValueError as exc:
        assert "base_commit" in str(exc)
    else:
        raise AssertionError("DatasetInstance should require base_commit")


def test_dataset_instance_rejects_file_pseudo_gold_symbol():
    try:
        DatasetInstance(
            schema_version=SCHEMA_VERSION,
            instance_id="fixture-3",
            source="unit-test",
            repo="local/fixture",
            base_commit="abc123",
            issue_title="",
            problem_statement="",
            query="query",
            gold_edit_symbols=[
                GoldSymbol(file="src/auth.py", symbol="", symbol_type="file", start_line=1, end_line=20),
            ],
        )
    except ValueError as exc:
        assert "gold_edit_symbols" in str(exc)
    else:
        raise AssertionError("DatasetInstance should reject file pseudo gold symbols")


def test_dataset_instance_rejects_unknown_symbol_gold_status():
    try:
        DatasetInstance(
            schema_version=SCHEMA_VERSION,
            instance_id="fixture-4",
            source="unit-test",
            repo="local/fixture",
            base_commit="abc123",
            issue_title="",
            problem_statement="",
            query="query",
            symbol_gold_status="unknown",
        )
    except ValueError as exc:
        assert "symbol_gold_status" in str(exc)
    else:
        raise AssertionError("DatasetInstance should reject unknown symbol gold status")


def test_dataset_instance_loads_deprecated_issue_body_as_problem_statement():
    legacy = {
        "schema_version": "0.1",
        "instance_id": "fixture-5",
        "source": "unit-test",
        "repo": "local/fixture",
        "base_commit": "abc123",
        "issue_title": "Legacy",
        "issue_body": "Legacy full problem statement",
        "query": "Legacy full problem statement",
    }

    loaded = DatasetInstance.from_dict(legacy)

    assert loaded.problem_statement == "Legacy full problem statement"
    assert loaded.issue_body == "Legacy full problem statement"
