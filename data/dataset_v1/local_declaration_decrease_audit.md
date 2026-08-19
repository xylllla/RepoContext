# RepoContext Local Declaration Decrease Audit

This file prepares human audit only. It does not contain retrieval results or automatic human decisions.

## Summary

- decreased_task_count: 7
- selected_120_count: 3
- selected_120_tasks: ['astropy__astropy-13033', 'sphinx-doc__sphinx-11510', 'sphinx-doc__sphinx-7590']
- dev30_count: 0
- dev30_tasks: []
- status_changed_task_count: 5
- counts_by_repository: {'astropy/astropy': 1, 'django/django': 2, 'sphinx-doc/sphinx': 2, 'sympy/sympy': 2}
- insertion_type_counts: {'pure insertion': 15}
- declaration_role_counts: {'local': 16}

## Human Decision Vocabulary

- ACCEPT_DECREASE
- FALSE_NEGATIVE_FORMAL_SYMBOL
- NEEDS_REVIEW
- PIPELINE_BUG

## Decreased Tasks

| # | Instance | Repo | selected_120 | dev30 | no_base before -> after | status before -> after | declarations |
|---:|---|---|---|---|---|---|---:|
| 1 | `astropy__astropy-13033` | astropy/astropy | True | False | 1 -> 0 | partial -> complete | 1 |
| 2 | `django__django-13794` | django/django | False | False | 1 -> 0 | unavailable -> complete | 1 |
| 3 | `django__django-16256` | django/django | False | False | 9 -> 0 | unavailable -> partial | 9 |
| 4 | `sphinx-doc__sphinx-11510` | sphinx-doc/sphinx | True | False | 1 -> 0 | unavailable -> partial | 1 |
| 5 | `sphinx-doc__sphinx-7590` | sphinx-doc/sphinx | True | False | 2 -> 1 | partial -> partial | 1 |
| 6 | `sympy__sympy-16792` | sympy/sympy | False | False | 1 -> 0 | partial -> complete | 1 |
| 7 | `sympy__sympy-21596` | sympy/sympy | False | False | 1 -> 0 | partial -> partial | 1 |

## Task 1: astropy__astropy-13033

- repo: `astropy/astropy`
- base_commit: `298ccb478e6bf092953bca67a3d29dc6c35f6752`
- selected_120: True
- dev30: False
- no_base_symbol_edits: 1 -> 0
- symbol_gold_status: `partial` -> `complete`
- status_transition_reason: Removed local-declaration no_base evidence left only reliable function/method/class gold symbols.

### Gold Edit Files

- `astropy/timeseries/core.py`

### Gold Edit Symbols

- `astropy/timeseries/core.py` `BaseTimeSeries._check_required_columns` method 57-85

### Removed No-Base Declaration Evidence

#### Evidence 1: `astropy/timeseries/core.py`

- hunk_header: `@@ -55,6 +55,13 @@ class BaseTimeSeries(QTable):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `BaseTimeSeries._check_required_columns` method 57-85
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- function `as_scalar_or_list_str` indent=8 scope=`BaseTimeSeries._check_required_columns`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=57 next=58 boundary=57.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `astropy/timeseries/core.py` `BaseTimeSeries._check_required_columns` method 57-85
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -55,6 +55,13 @@ class BaseTimeSeries(QTable):
     _required_columns_relax = False

     def _check_required_columns(self):
+        def as_scalar_or_list_str(obj):
+            if not hasattr(obj, "__len__"):
+                return f"'{obj}'"
+            elif len(obj) == 1:
+                return f"'{obj[0]}'"
+            else:
+                return str(obj)

         if not self._required_columns_enabled:
             return
```


### Human Decision Fields

- local_declaration_correctness: pending
- enclosing_owner_correctness: pending
- formal_symbol_suppression_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 2: django__django-13794

- repo: `django/django`
- base_commit: `fe886eee36be8022f34cfe59aa61ff1c21fe01d9`
- selected_120: False
- dev30: False
- no_base_symbol_edits: 1 -> 0
- symbol_gold_status: `unavailable` -> `complete`
- status_transition_reason: Removed local-declaration no_base evidence left only reliable function/method/class gold symbols.

### Gold Edit Files

- `django/utils/functional.py`

### Gold Edit Symbols

- `django/utils/functional.py` `lazy` function 76-191

### Removed No-Base Declaration Evidence

#### Evidence 1: `django/utils/functional.py`

- hunk_header: `@@ -176,6 +176,12 @@ def __mod__(self, rhs):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `lazy` function 76-191
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- function `__add__` indent=8 scope=`lazy`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=178 next=179 boundary=178.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `django/utils/functional.py` `lazy` function 76-191
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False
- function `__radd__` indent=8 scope=`lazy`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=178 next=179 boundary=178.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `django/utils/functional.py` `lazy` function 76-191
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -176,6 +176,12 @@ def __mod__(self, rhs):
                 return str(self) % rhs
             return self.__cast() % rhs

+        def __add__(self, other):
+            return self.__cast() + other
+
+        def __radd__(self, other):
+            return other + self.__cast()
+
         def __deepcopy__(self, memo):
             # Instances of this class are effectively immutable. It's just a
             # collection of functions. So we don't need to do anything
```


### Human Decision Fields

- local_declaration_correctness: pending
- enclosing_owner_correctness: pending
- formal_symbol_suppression_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 3: django__django-16256

- repo: `django/django`
- base_commit: `76e37513e22f4d9a01c7f15eee36fe44388e6670`
- selected_120: False
- dev30: False
- no_base_symbol_edits: 9 -> 0
- symbol_gold_status: `unavailable` -> `partial`
- status_transition_reason: Removed local-declaration no_base evidence, but other missing-symbol evidence remains.

### Gold Edit Files

- `django/contrib/contenttypes/fields.py`
- `django/db/models/fields/related_descriptors.py`

### Gold Edit Symbols

- `django/contrib/contenttypes/fields.py` `create_generic_related_manager` function 557-766
- `django/db/models/fields/related_descriptors.py` `create_reverse_many_to_one_manager` function 630-891
- `django/db/models/fields/related_descriptors.py` `create_forward_many_to_many_manager` function 941-1424

### Removed No-Base Declaration Evidence

#### Evidence 1: `django/contrib/contenttypes/fields.py`

- hunk_header: `@@ -747,6 +749,11 @@ def create(self, **kwargs):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `create_generic_related_manager` function 557-766
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- async function `acreate` indent=8 scope=`create_generic_related_manager`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=749 next=750 boundary=749.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `django/contrib/contenttypes/fields.py` `create_generic_related_manager` function 557-766
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -747,6 +749,11 @@ def create(self, **kwargs):

         create.alters_data = True

+        async def acreate(self, **kwargs):
+            return await sync_to_async(self.create)(**kwargs)
+
+        acreate.alters_data = True
+
         def get_or_create(self, **kwargs):
             kwargs[self.content_type_field_name] = self.content_type
             kwargs[self.object_id_field_name] = self.pk_val
```

#### Evidence 2: `django/contrib/contenttypes/fields.py`

- hunk_header: `@@ -755,6 +762,11 @@ def get_or_create(self, **kwargs):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `create_generic_related_manager` function 557-766
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- async function `aget_or_create` indent=8 scope=`create_generic_related_manager`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=757 next=758 boundary=757.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `django/contrib/contenttypes/fields.py` `create_generic_related_manager` function 557-766
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -755,6 +762,11 @@ def get_or_create(self, **kwargs):

         get_or_create.alters_data = True

+        async def aget_or_create(self, **kwargs):
+            return await sync_to_async(self.get_or_create)(**kwargs)
+
+        aget_or_create.alters_data = True
+
         def update_or_create(self, **kwargs):
             kwargs[self.content_type_field_name] = self.content_type
             kwargs[self.object_id_field_name] = self.pk_val
```

#### Evidence 3: `django/contrib/contenttypes/fields.py`

- hunk_header: `@@ -763,4 +775,9 @@ def update_or_create(self, **kwargs):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `create_generic_related_manager` function 557-766
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- async function `aupdate_or_create` indent=8 scope=`create_generic_related_manager`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=765 next=766 boundary=765.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `django/contrib/contenttypes/fields.py` `create_generic_related_manager` function 557-766
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -763,4 +775,9 @@ def update_or_create(self, **kwargs):

         update_or_create.alters_data = True

+        async def aupdate_or_create(self, **kwargs):
+            return await sync_to_async(self.update_or_create)(**kwargs)
+
+        aupdate_or_create.alters_data = True
+
     return GenericRelatedObjectManager
```

#### Evidence 4: `django/db/models/fields/related_descriptors.py`

- hunk_header: `@@ -793,6 +795,11 @@ def create(self, **kwargs):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `create_reverse_many_to_one_manager` function 630-891
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- async function `acreate` indent=8 scope=`create_reverse_many_to_one_manager`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=795 next=796 boundary=795.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `django/db/models/fields/related_descriptors.py` `create_reverse_many_to_one_manager` function 630-891
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -793,6 +795,11 @@ def create(self, **kwargs):

         create.alters_data = True

+        async def acreate(self, **kwargs):
+            return await sync_to_async(self.create)(**kwargs)
+
+        acreate.alters_data = True
+
         def get_or_create(self, **kwargs):
             self._check_fk_val()
             kwargs[self.field.name] = self.instance
```

#### Evidence 5: `django/db/models/fields/related_descriptors.py`

- hunk_header: `@@ -801,6 +808,11 @@ def get_or_create(self, **kwargs):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `create_reverse_many_to_one_manager` function 630-891
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- async function `aget_or_create` indent=8 scope=`create_reverse_many_to_one_manager`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=803 next=804 boundary=803.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `django/db/models/fields/related_descriptors.py` `create_reverse_many_to_one_manager` function 630-891
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -801,6 +808,11 @@ def get_or_create(self, **kwargs):

         get_or_create.alters_data = True

+        async def aget_or_create(self, **kwargs):
+            return await sync_to_async(self.get_or_create)(**kwargs)
+
+        aget_or_create.alters_data = True
+
         def update_or_create(self, **kwargs):
             self._check_fk_val()
             kwargs[self.field.name] = self.instance
```

#### Evidence 6: `django/db/models/fields/related_descriptors.py`

- hunk_header: `@@ -809,6 +821,11 @@ def update_or_create(self, **kwargs):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `create_reverse_many_to_one_manager` function 630-891
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- async function `aupdate_or_create` indent=8 scope=`create_reverse_many_to_one_manager`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=811 next=812 boundary=811.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `django/db/models/fields/related_descriptors.py` `create_reverse_many_to_one_manager` function 630-891
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -809,6 +821,11 @@ def update_or_create(self, **kwargs):

         update_or_create.alters_data = True

+        async def aupdate_or_create(self, **kwargs):
+            return await sync_to_async(self.update_or_create)(**kwargs)
+
+        aupdate_or_create.alters_data = True
+
         # remove() and clear() are only provided if the ForeignKey can have a
         # value of null.
         if rel.field.null:
```

#### Evidence 7: `django/db/models/fields/related_descriptors.py`

- hunk_header: `@@ -1191,6 +1208,13 @@ def create(self, *, through_defaults=None, **kwargs):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `create_forward_many_to_many_manager` function 941-1424
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- async function `acreate` indent=8 scope=`create_forward_many_to_many_manager`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=1193 next=1194 boundary=1193.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `django/db/models/fields/related_descriptors.py` `create_forward_many_to_many_manager` function 941-1424
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -1191,6 +1208,13 @@ def create(self, *, through_defaults=None, **kwargs):

         create.alters_data = True

+        async def acreate(self, *, through_defaults=None, **kwargs):
+            return await sync_to_async(self.create)(
+                through_defaults=through_defaults, **kwargs
+            )
+
+        acreate.alters_data = True
+
         def get_or_create(self, *, through_defaults=None, **kwargs):
             db = router.db_for_write(self.instance.__class__, instance=self.instance)
             obj, created = super(ManyRelatedManager, self.db_manager(db)).get_or_create(
```

#### Evidence 8: `django/db/models/fields/related_descriptors.py`

- hunk_header: `@@ -1204,6 +1228,13 @@ def get_or_create(self, *, through_defaults=None, **kwargs):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `create_forward_many_to_many_manager` function 941-1424
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- async function `aget_or_create` indent=8 scope=`create_forward_many_to_many_manager`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=1206 next=1207 boundary=1206.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `django/db/models/fields/related_descriptors.py` `create_forward_many_to_many_manager` function 941-1424
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -1204,6 +1228,13 @@ def get_or_create(self, *, through_defaults=None, **kwargs):

         get_or_create.alters_data = True

+        async def aget_or_create(self, *, through_defaults=None, **kwargs):
+            return await sync_to_async(self.get_or_create)(
+                through_defaults=through_defaults, **kwargs
+            )
+
+        aget_or_create.alters_data = True
+
         def update_or_create(self, *, through_defaults=None, **kwargs):
             db = router.db_for_write(self.instance.__class__, instance=self.instance)
             obj, created = super(
```

#### Evidence 9: `django/db/models/fields/related_descriptors.py`

- hunk_header: `@@ -1217,6 +1248,13 @@ def update_or_create(self, *, through_defaults=None, **kwargs):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `create_forward_many_to_many_manager` function 941-1424
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- async function `aupdate_or_create` indent=8 scope=`create_forward_many_to_many_manager`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=1219 next=1220 boundary=1219.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `django/db/models/fields/related_descriptors.py` `create_forward_many_to_many_manager` function 941-1424
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -1217,6 +1248,13 @@ def update_or_create(self, *, through_defaults=None, **kwargs):

         update_or_create.alters_data = True

+        async def aupdate_or_create(self, *, through_defaults=None, **kwargs):
+            return await sync_to_async(self.update_or_create)(
+                through_defaults=through_defaults, **kwargs
+            )
+
+        aupdate_or_create.alters_data = True
+
         def _get_target_ids(self, target_field_name, objs):
             """
             Return the set of ids of `objs` that the target field references.
```


### Human Decision Fields

- local_declaration_correctness: pending
- enclosing_owner_correctness: pending
- formal_symbol_suppression_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 4: sphinx-doc__sphinx-11510

- repo: `sphinx-doc/sphinx`
- base_commit: `6cb783c0024a873722952a67ebb9f41771c8eb6d`
- selected_120: True
- dev30: False
- no_base_symbol_edits: 1 -> 0
- symbol_gold_status: `unavailable` -> `partial`
- status_transition_reason: Removed local-declaration no_base evidence, but other missing-symbol evidence remains.

### Gold Edit Files

- `sphinx/directives/other.py`

### Gold Edit Symbols

- `sphinx/directives/other.py` `Include.run` method 371-379

### Removed No-Base Declaration Evidence

#### Evidence 1: `sphinx/directives/other.py`

- hunk_header: `@@ -369,6 +371,40 @@ class Include(BaseInclude, SphinxDirective):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `Include.run` method 371-379
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- function `_insert_input` indent=8 scope=`Include.run`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=371 next=372 boundary=371.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `sphinx/directives/other.py` `Include.run` method 371-379
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -369,6 +371,40 @@ class Include(BaseInclude, SphinxDirective):
     """

     def run(self) -> list[Node]:
+
+        # To properly emit "source-read" events from included RST text,
+        # we must patch the ``StateMachine.insert_input()`` method.
+        # In the future, docutils will hopefully offer a way for Sphinx
+        # to provide the RST parser to use
+        # when parsing RST text that comes in via Include directive.
+        def _insert_input(include_lines, path):
+            # First, we need to combine the lines back into text so that
+            # we can send it with the source-read event.
+            # In docutils 0.18 and later, there are two lines at the end
+            # that act as markers.
+            # We must preserve them and leave them out of the source-read event:
+            text = "\n".join(include_lines[:-2])
+
+            # The docname to pass into the source-read event
+            docname = self.env.path2doc(os_path(path))
+            # Emit the "source-read" event
+            arg = [text]
+            self.env.app.events.emit("source-read", docname, arg)
+            text = arg[0]
+
+            # Split back into lines and reattach the two marker lines
+            include_lines = text.splitlines() + include_lines[-2:]
+
+            # Call the parent implementation.
+            # Note that this snake does not eat its tail because we patch
+            # the *Instance* method and this call is to the *Class* method.
+            return StateMachine.insert_input(self.state_machine, include_lines, path)
+
+        # Only enable this patch if there are listeners for 'source-read'.
+        if self.env.app.events.listeners.get('source-read'):
+            # See https://github.com/python/mypy/issues/2427 for details on the mypy issue
+            self.state_machine.insert_input = _insert_input  # type: ignore[method-assign]
+
         if self.arguments[0].startswith('<') and \
            self.arguments[0].endswith('>'):
             # docutils "standard" includes, do not do path processing
```


### Human Decision Fields

- local_declaration_correctness: pending
- enclosing_owner_correctness: pending
- formal_symbol_suppression_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 5: sphinx-doc__sphinx-7590

- repo: `sphinx-doc/sphinx`
- base_commit: `2e506c5ab457cba743bb47eb5b8c8eb9dd51d23d`
- selected_120: True
- dev30: False
- no_base_symbol_edits: 2 -> 1
- symbol_gold_status: `partial` -> `partial`
- status_transition_reason: symbol_gold_status unchanged

### Gold Edit Files

- `sphinx/domains/c.py`
- `sphinx/domains/cpp.py`
- `sphinx/util/cfamily.py`

### Gold Edit Symbols

- `sphinx/domains/c.py` `DefinitionParser._parse_literal` method 2068-2102
- `sphinx/domains/cpp.py` `ASTIdentifier.describe_signature` method 601-628
- `sphinx/domains/cpp.py` `ASTNumberLiteral.get_id` method 832-833
- `sphinx/domains/cpp.py` `ASTCharLiteral.get_id` method 876-877
- `sphinx/domains/cpp.py` `DefinitionParser._parse_literal` method 4646-4686
- `sphinx/util/cfamily.py` `verify_description_mode` function 71-73

### Removed No-Base Declaration Evidence

#### Evidence 1: `sphinx/domains/cpp.py`

- hunk_header: `@@ -4651,6 +4689,15 @@ def _parse_literal(self) -> ASTLiteral:`
- insertion_type: `pure insertion`
- current_mapped_symbols: `DefinitionParser._parse_literal` method 4646-4686
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- function `_udl` indent=8 scope=`DefinitionParser._parse_literal`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=4653 next=4654 boundary=4653.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `sphinx/domains/cpp.py` `DefinitionParser._parse_literal` method 4646-4686
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -4651,6 +4689,15 @@ def _parse_literal(self) -> ASTLiteral:
         #  | boolean-literal -> "false" | "true"
         #  | pointer-literal -> "nullptr"
         #  | user-defined-literal
+
+        def _udl(literal: ASTLiteral) -> ASTLiteral:
+            if not self.match(udl_identifier_re):
+                return literal
+            # hmm, should we care if it's a keyword?
+            # it looks like GCC does not disallow keywords
+            ident = ASTIdentifier(self.matched_text)
+            return ASTUserDefinedLiteral(literal, ident)
+
         self.skip_ws()
         if self.skip_word('nullptr'):
             return ASTPointerLiteral()
```


### Human Decision Fields

- local_declaration_correctness: pending
- enclosing_owner_correctness: pending
- formal_symbol_suppression_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 6: sympy__sympy-16792

- repo: `sympy/sympy`
- base_commit: `09786a173e7a0a488f46dd6000177c23e5d24eed`
- selected_120: False
- dev30: False
- no_base_symbol_edits: 1 -> 0
- symbol_gold_status: `partial` -> `complete`
- status_transition_reason: Removed local-declaration no_base evidence left only reliable function/method/class gold symbols.

### Gold Edit Files

- `sympy/utilities/codegen.py`

### Gold Edit Symbols

- `sympy/utilities/codegen.py` `CodeGen.routine` method 577-745

### Removed No-Base Declaration Evidence

#### Evidence 1: `sympy/utilities/codegen.py`

- hunk_header: `@@ -695,6 +695,11 @@ def routine(self, name, expr, argument_sequence=None, global_vars=None):`
- insertion_type: `pure insertion`
- current_mapped_symbols: `CodeGen.routine` method 577-745
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- function `dimensions` indent=8 scope=`CodeGen.routine`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=697 next=698 boundary=697.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `sympy/utilities/codegen.py` `CodeGen.routine` method 577-745
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -695,6 +695,11 @@ def routine(self, name, expr, argument_sequence=None, global_vars=None):
         arg_list = []

         # setup input argument list
+
+        # helper to get dimensions for data for array-like args
+        def dimensions(s):
+            return [(S.Zero, dim - 1) for dim in s.shape]
+
         array_symbols = {}
         for array in expressions.atoms(Indexed) | local_expressions.atoms(Indexed):
             array_symbols[array.base.label] = array
```


### Human Decision Fields

- local_declaration_correctness: pending
- enclosing_owner_correctness: pending
- formal_symbol_suppression_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 7: sympy__sympy-21596

- repo: `sympy/sympy`
- base_commit: `110997fe18b9f7d5ba7d22f624d156a29bf40759`
- selected_120: False
- dev30: False
- no_base_symbol_edits: 1 -> 0
- symbol_gold_status: `partial` -> `partial`
- status_transition_reason: symbol_gold_status unchanged

### Gold Edit Files

- `sympy/sets/handlers/intersection.py`

### Gold Edit Symbols

- `sympy/sets/handlers/intersection.py` `intersection_sets` function 224-382

### Removed No-Base Declaration Evidence

#### Evidence 1: `sympy/sets/handlers/intersection.py`

- hunk_header: `@@ -280,6 +280,19 @@ def intersection_sets(self, other): # noqa:F811`
- insertion_type: `pure insertion`
- current_mapped_symbols: `intersection_sets` function 224-382
- current_no_base_reasons: none

Added declarations whose previous no_base status was removed:

- function `_solution_union` indent=8 scope=`intersection_sets`
  - classification_after_fix2: local declaration
  - previous_no_base_reason: inserted block declares symbol unavailable in base
  - base_side_anchors: previous=282 next=283 boundary=282.5
  - anchors_inside_owner: previous=True next=True boundary=True
  - base_enclosing_formal_symbol: `sympy/sets/handlers/intersection.py` `intersection_sets` function 224-382
  - why_no_base_is_now_removed: The base-side insertion boundary is inside an existing function/method; the declaration is a local helper, not a formal retrieval symbol.
  - requires_human_review: False

Unified diff hunk:

```diff
@@ -280,6 +280,19 @@ def intersection_sets(self, other): # noqa:F811
         from sympy.core.function import expand_complex
         from sympy.solvers.solvers import denoms, solve_linear
         from sympy.core.relational import Eq
+
+        def _solution_union(exprs, sym):
+            # return a union of linear solutions to i in expr;
+            # if i cannot be solved, use a ConditionSet for solution
+            sols = []
+            for i in exprs:
+                x, xis = solve_linear(i, 0, [sym])
+                if x == sym:
+                    sols.append(FiniteSet(xis))
+                else:
+                    sols.append(ConditionSet(sym, Eq(i, 0)))
+            return Union(*sols)
+
         f = self.lamda.expr
         n = self.lamda.variables[0]

```


### Human Decision Fields

- local_declaration_correctness: pending
- enclosing_owner_correctness: pending
- formal_symbol_suppression_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:
