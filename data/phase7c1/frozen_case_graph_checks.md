# Phase 7C.1 Frozen Case Graph Checks

Observational verification only. Graph construction did not consume Gold, retrieval scores, or Test90.

## psf__requests-1724

- Discussion: public request helper to Session.request through a runtime object qualifier
- Relation: `call`
- Source: `requests/api.py::request [function:17-44]`
- Target: `requests/sessions.py::Session.request [method:269-363]`
- Frozen result: **ABSENT**
- Note: No edge was created under the frozen resolver; no fallback or Gold-based edge was added.

## pydata__xarray-3095

- Discussion: public Dataset.copy to internal IndexVariable.copy
- Relation: `call`
- Source: `xarray/core/dataset.py::Dataset.copy [method:842-960]`
- Target: `xarray/core/variable.py::IndexVariable.copy [method:1920-1959]`
- Frozen result: **ABSENT**
- Note: No edge was created under the frozen resolver; no fallback or Gold-based edge was added.

## pylint-dev__pylint-4604

- Discussion: same-owner checker call
- Relation: `call`
- Source: `pylint/checkers/variables.py::VariablesChecker.leave_functiondef [method:849-879]`
- Target: `pylint/checkers/variables.py::VariablesChecker._store_type_annotation_node [method:1823-1843]`
- Frozen result: **PRESENT**
- Note: Observed mechanically under the frozen resolver.

## pydata__xarray-3677

- Discussion: helper seed back to the public Dataset.merge caller
- Relation: `reverse_call`
- Source: `xarray/core/merge.py::dataset_merge_method [function:798-836]`
- Target: `xarray/core/dataset.py::Dataset.merge [method:3548-3615]`
- Frozen result: **PRESENT**
- Note: Observed mechanically under the frozen resolver.
