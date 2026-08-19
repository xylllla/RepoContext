# RepoContext Mixed-Hunk Fix Audit

This file prepares human audit only. It does not contain retrieval results or automatic human decisions.

## Summary

- affected_task_count: 15
- impact_total_affected_task_count: 22
- impact_no_base_decreased_task_count: 7
- status_changed_task_count: 9
- selected_120_affected: 3
- selected_120_status_changed: 2
- counts_by_repository: {'astropy/astropy': 1, 'django/django': 8, 'pydata/xarray': 1, 'scikit-learn/scikit-learn': 1, 'sphinx-doc/sphinx': 3, 'sympy/sympy': 1}
- status_transitions: {'complete->partial': 9, 'partial->partial': 6}
- newly_detected_declaration_count_distribution: {'1': 15}

## Human Decision Vocabulary

- ACCEPT_FIX_EFFECT
- FALSE_POSITIVE
- NEEDS_REVIEW
- PIPELINE_BUG

## Affected Tasks

| # | Instance | Repo | selected_120 | dev30 | Impact | no_base before -> after | status before -> after | new declarations |
|---:|---|---|---|---|---|---|---|---:|
| 1 | `astropy__astropy-14182` | astropy/astropy | True | False | HIGH IMPACT | 0 -> 1 | complete -> partial | 1 |
| 2 | `django__django-11138` | django/django | True | False | HIGH IMPACT | 0 -> 1 | complete -> partial | 1 |
| 3 | `django__django-11149` | django/django | False | False | HIGH IMPACT | 0 -> 1 | complete -> partial | 1 |
| 4 | `django__django-11333` | django/django | False | False | metadata-only | 0 -> 1 | partial -> partial | 1 |
| 5 | `django__django-11400` | django/django | False | False | HIGH IMPACT | 0 -> 1 | complete -> partial | 1 |
| 6 | `django__django-11964` | django/django | False | False | HIGH IMPACT | 0 -> 1 | complete -> partial | 1 |
| 7 | `django__django-13513` | django/django | False | False | metadata-only | 1 -> 2 | partial -> partial | 1 |
| 8 | `django__django-14752` | django/django | False | False | HIGH IMPACT | 0 -> 1 | complete -> partial | 1 |
| 9 | `django__django-15268` | django/django | False | False | metadata-only | 1 -> 2 | partial -> partial | 1 |
| 10 | `pydata__xarray-3095` | pydata/xarray | True | True | metadata-only | 0 -> 1 | partial -> partial | 1 |
| 11 | `scikit-learn__scikit-learn-25931` | scikit-learn/scikit-learn | False | False | HIGH IMPACT | 0 -> 1 | complete -> partial | 1 |
| 12 | `sphinx-doc__sphinx-8593` | sphinx-doc/sphinx | False | False | metadata-only | 0 -> 1 | partial -> partial | 1 |
| 13 | `sphinx-doc__sphinx-9229` | sphinx-doc/sphinx | False | False | HIGH IMPACT | 0 -> 1 | complete -> partial | 1 |
| 14 | `sphinx-doc__sphinx-9461` | sphinx-doc/sphinx | False | False | HIGH IMPACT | 0 -> 1 | complete -> partial | 1 |
| 15 | `sympy__sympy-13974` | sympy/sympy | False | False | metadata-only | 0 -> 1 | partial -> partial | 1 |

## Task 1: astropy__astropy-14182

- repo: `astropy/astropy`
- base_commit: `a5917978be39d13cd90b517e1de4e7a539ffaa48`
- selected_120: True
- dev30: False
- impact: HIGH IMPACT
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `complete` -> `partial`

### Gold Edit Files

- `astropy/io/ascii/rst.py`

### Gold Edit Symbols

- `astropy/io/ascii/rst.py` `SimpleRSTData` class 29-32
- `astropy/io/ascii/rst.py` `RST` class 35-66
- `astropy/io/ascii/rst.py` `RST.__init__` method 60-61
- `astropy/io/ascii/rst.py` `RST.write` method 63-66

### Newly Detected Declaration Evidence

#### Evidence 1: `astropy/io/ascii/rst.py`

- hunk_header: `@@ -57,10 +73,15 @@ class RST(FixedWidth):`
- old_touched_lines: [60, 61, 65]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `RST.__init__` method 60-61
- `RST.write` method 63-66

Deleted declarations in hunk:

- function `__init__` indent=4 scope=`RST`

Added declarations:

- paired signature/existing replacement: function `__init__` indent=4 scope=`RST`; base-side same declaration: present
  matching deleted: function `__init__` indent=4 scope=`RST`
- NEW: function `read` indent=4 scope=`RST`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -57,10 +73,15 @@ class RST(FixedWidth):
     data_class = SimpleRSTData
     header_class = SimpleRSTHeader

-    def __init__(self):
-        super().__init__(delimiter_pad=None, bookend=False)
+    def __init__(self, header_rows=None):
+        super().__init__(delimiter_pad=None, bookend=False, header_rows=header_rows)

     def write(self, lines):
         lines = super().write(lines)
-        lines = [lines[1]] + lines + [lines[1]]
+        idx = len(self.header.header_rows)
+        lines = [lines[idx]] + lines + [lines[idx]]
         return lines
+
+    def read(self, table):
+        self.data.start_line = 2 + len(self.header.header_rows)
+        return super().read(table)
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 2: django__django-11138

- repo: `django/django`
- base_commit: `c84b91b7603e488f7171fdff8f08368ef3d6b856`
- selected_120: True
- dev30: False
- impact: HIGH IMPACT
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `complete` -> `partial`

### Gold Edit Files

- `django/db/backends/mysql/operations.py`
- `django/db/backends/oracle/operations.py`
- `django/db/backends/sqlite3/base.py`
- `django/db/backends/sqlite3/operations.py`

### Gold Edit Symbols

- `django/db/backends/mysql/operations.py` `DatabaseOperations._convert_field_to_tz` method 71-74
- `django/db/backends/oracle/operations.py` `DatabaseOperations._convert_field_to_tz` method 97-104
- `django/db/backends/sqlite3/base.py` `DatabaseWrapper.get_new_connection` method 194-243
- `django/db/backends/sqlite3/base.py` `_sqlite_datetime_parse` function 401-410
- `django/db/backends/sqlite3/base.py` `_sqlite_datetime_cast_date` function 446-450
- `django/db/backends/sqlite3/base.py` `_sqlite_datetime_cast_time` function 453-457
- `django/db/backends/sqlite3/base.py` `_sqlite_datetime_extract` function 460-473
- `django/db/backends/sqlite3/base.py` `_sqlite_datetime_trunc` function 476-497
- `django/db/backends/sqlite3/operations.py` `DatabaseOperations._convert_tzname_to_sql` method 87-88
- `django/db/backends/sqlite3/operations.py` `DatabaseOperations.datetime_cast_date_sql` method 90-93
- `django/db/backends/sqlite3/operations.py` `DatabaseOperations.datetime_cast_time_sql` method 95-98
- `django/db/backends/sqlite3/operations.py` `DatabaseOperations.datetime_extract_sql` method 100-103
- `django/db/backends/sqlite3/operations.py` `DatabaseOperations.datetime_trunc_sql` method 105-108

### Newly Detected Declaration Evidence

#### Evidence 1: `django/db/backends/sqlite3/operations.py`

- hunk_header: `@@ -84,27 +84,29 @@ def date_trunc_sql(self, lookup_type, field_name):`
- old_touched_lines: [87, 88, 91, 92, 96, 97, 101, 102, 106, 107]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `DatabaseOperations._convert_tzname_to_sql` method 87-88
- `DatabaseOperations.datetime_cast_date_sql` method 90-93
- `DatabaseOperations.datetime_cast_time_sql` method 95-98
- `DatabaseOperations.datetime_extract_sql` method 100-103
- `DatabaseOperations.datetime_trunc_sql` method 105-108

Deleted declarations in hunk:

- function `_convert_tzname_to_sql` indent=4 scope=`DatabaseOperations`

Added declarations:

- NEW: function `_convert_tznames_to_sql` indent=4 scope=`DatabaseOperations`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -84,27 +84,29 @@ def date_trunc_sql(self, lookup_type, field_name):
     def time_trunc_sql(self, lookup_type, field_name):
         return "django_time_trunc('%s', %s)" % (lookup_type.lower(), field_name)

-    def _convert_tzname_to_sql(self, tzname):
-        return "'%s'" % tzname if settings.USE_TZ else 'NULL'
+    def _convert_tznames_to_sql(self, tzname):
+        if settings.USE_TZ:
+            return "'%s'" % tzname, "'%s'" % self.connection.timezone_name
+        return 'NULL', 'NULL'

     def datetime_cast_date_sql(self, field_name, tzname):
-        return "django_datetime_cast_date(%s, %s)" % (
-            field_name, self._convert_tzname_to_sql(tzname),
+        return 'django_datetime_cast_date(%s, %s, %s)' % (
+            field_name, *self._convert_tznames_to_sql(tzname),
         )

     def datetime_cast_time_sql(self, field_name, tzname):
-        return "django_datetime_cast_time(%s, %s)" % (
-            field_name, self._convert_tzname_to_sql(tzname),
+        return 'django_datetime_cast_time(%s, %s, %s)' % (
+            field_name, *self._convert_tznames_to_sql(tzname),
         )

     def datetime_extract_sql(self, lookup_type, field_name, tzname):
-        return "django_datetime_extract('%s', %s, %s)" % (
-            lookup_type.lower(), field_name, self._convert_tzname_to_sql(tzname),
+        return "django_datetime_extract('%s', %s, %s, %s)" % (
+            lookup_type.lower(), field_name, *self._convert_tznames_to_sql(tzname),
         )

     def datetime_trunc_sql(self, lookup_type, field_name, tzname):
-        return "django_datetime_trunc('%s', %s, %s)" % (
-            lookup_type.lower(), field_name, self._convert_tzname_to_sql(tzname),
+        return "django_datetime_trunc('%s', %s, %s, %s)" % (
+            lookup_type.lower(), field_name, *self._convert_tznames_to_sql(tzname),
         )

     def time_extract_sql(self, lookup_type, field_name):
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 3: django__django-11149

- repo: `django/django`
- base_commit: `e245046bb6e8b32360aa48b8a41fb7050f0fc730`
- selected_120: False
- dev30: False
- impact: HIGH IMPACT
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `complete` -> `partial`

### Gold Edit Files

- `django/contrib/admin/options.py`

### Gold Edit Symbols

- `django/contrib/admin/options.py` `InlineModelAdmin.has_add_permission` method 2114-2121
- `django/contrib/admin/options.py` `InlineModelAdmin.has_change_permission` method 2123-2130
- `django/contrib/admin/options.py` `InlineModelAdmin.has_delete_permission` method 2132-2139
- `django/contrib/admin/options.py` `InlineModelAdmin.has_view_permission` method 2141-2154

### Newly Detected Declaration Evidence

#### Evidence 1: `django/contrib/admin/options.py`

- hunk_header: `@@ -2111,46 +2111,50 @@ def get_queryset(self, request):`
- old_touched_lines: [2116, 2117, 2118, 2119, 2120, 2125, 2126, 2127, 2128, 2129, 2134, 2135, 2136, 2137, 2138, 2143, 2144, 2145, 2146, 2147, 2148, 2149, 2150, 2151, 2152, 2153]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `InlineModelAdmin.has_add_permission` method 2114-2121
- `InlineModelAdmin.has_change_permission` method 2123-2130
- `InlineModelAdmin.has_delete_permission` method 2132-2139
- `InlineModelAdmin.has_view_permission` method 2141-2154

Deleted declarations in hunk:

- none

Added declarations:

- NEW: function `_has_any_perms_for_target_model` indent=4 scope=`InlineModelAdmin`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -2111,46 +2111,50 @@ def get_queryset(self, request):
             queryset = queryset.none()
         return queryset

+    def _has_any_perms_for_target_model(self, request, perms):
+        """
+        This method is called only when the ModelAdmin's model is for an
+        ManyToManyField's implicit through model (if self.opts.auto_created).
+        Return True if the user has any of the given permissions ('add',
+        'change', etc.) for the model that points to the through model.
+        """
+        opts = self.opts
+        # Find the target model of an auto-created many-to-many relationship.
+        for field in opts.fields:
+            if field.remote_field and field.remote_field.model != self.parent_model:
+                opts = field.remote_field.model._meta
+                break
+        return any(
+            request.user.has_perm('%s.%s' % (opts.app_label, get_permission_codename(perm, opts)))
+            for perm in perms
+        )
+
     def has_add_permission(self, request, obj):
         if self.opts.auto_created:
-            # We're checking the rights to an auto-created intermediate model,
-            # which doesn't have its own individual permissions. The user needs
-            # to have the view permission for the related model in order to
-            # be able to do anything with the intermediate model.
-            return self.has_view_permission(request, obj)
+            # Auto-created intermediate models don't have their own
+            # permissions. The user needs to have the change permission for the
+            # related model in order to be able to do anything with the
+            # intermediate model.
+            return self._has_any_perms_for_target_model(request, ['change'])
         return super().has_add_permission(request)

     def has_change_permission(self, request, obj=None):
         if self.opts.auto_created:
-            # We're checking the rights to an auto-created intermediate model,
-            # which doesn't have its own individual permissions. The user needs
-            # to have the view permission for the related model in order to
-            # be able to do anything with the intermediate model.
-            return self.has_view_permission(request, obj)
+            # Same comment as has_add_permission().
+            return self._has_any_perms_for_target_model(request, ['change'])
         return super().has_change_permission(request)

     def has_delete_permission(self, request, obj=None):
         if self.opts.auto_created:
-            # We're checking the rights to an auto-created intermediate model,
-            # which doesn't have its own individual permissions. The user needs
-            # to have the view permission for the related model in order to
-            # be able to do anything with the intermediate model.
-            return self.has_view_permission(request, obj)
+            # Same comment as has_add_permission().
+            return self._has_any_perms_for_target_model(request, ['change'])
         return super().has_delete_permission(request, obj)

     def has_view_permission(self, request, obj=None):
         if self.opts.auto_created:
-            opts = self.opts
-            # The model was auto-created as intermediary for a many-to-many
-            # Many-relationship; find the target model.
-            for field in opts.fields:
-                if field.remote_field and field.remote_field.model != self.parent_model:
-                    opts = field.remote_field.model._meta
-                    break
-            return (
-                request.user.has_perm('%s.%s' % (opts.app_label, get_permission_codename('view', opts))) or
-                request.user.has_perm('%s.%s' % (opts.app_label, get_permission_codename('change', opts)))
-            )
+            # Same comment as has_add_permission(). The 'change' permission
+            # also implies the 'view' permission.
+            return self._has_any_perms_for_target_model(request, ['view', 'change'])
         return super().has_view_permission(request)


```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 4: django__django-11333

- repo: `django/django`
- base_commit: `55b68de643b5c2d5f0a8ea7587ab3b2966021ccc`
- selected_120: False
- dev30: False
- impact: metadata-only
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `partial` -> `partial`

### Gold Edit Files

- `django/urls/base.py`
- `django/urls/resolvers.py`

### Gold Edit Symbols

- `django/urls/base.py` `clear_url_caches` function 93-96

### Newly Detected Declaration Evidence

#### Evidence 1: `django/urls/resolvers.py`

- hunk_header: `@@ -63,10 +63,14 @@ def __repr__(self):`
- old_touched_lines: [66]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- none

Deleted declarations in hunk:

- none

Added declarations:

- NEW: function `_get_cached_resolver` indent=0 scope=`<module>`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -63,10 +63,14 @@ def __repr__(self):
         )


-@functools.lru_cache(maxsize=None)
 def get_resolver(urlconf=None):
     if urlconf is None:
         urlconf = settings.ROOT_URLCONF
+    return _get_cached_resolver(urlconf)
+
+
+@functools.lru_cache(maxsize=None)
+def _get_cached_resolver(urlconf=None):
     return URLResolver(RegexPattern(r'^/'), urlconf)


```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 5: django__django-11400

- repo: `django/django`
- base_commit: `1f8382d34d54061eddc41df6994e20ee38c60907`
- selected_120: False
- dev30: False
- impact: HIGH IMPACT
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `complete` -> `partial`

### Gold Edit Files

- `django/contrib/admin/filters.py`
- `django/db/models/fields/__init__.py`
- `django/db/models/fields/reverse_related.py`

### Gold Edit Symbols

- `django/contrib/admin/filters.py` `RelatedFieldListFilter.field_choices` method 196-201
- `django/contrib/admin/filters.py` `RelatedOnlyFieldListFilter.field_choices` method 420-422
- `django/db/models/fields/__init__.py` `Field.get_choices` method 809-831
- `django/db/models/fields/reverse_related.py` `ForeignObjectRel.get_choices` method 117-127

### Newly Detected Declaration Evidence

#### Evidence 1: `django/contrib/admin/filters.py`

- hunk_header: `@@ -193,11 +193,17 @@ def has_output(self):`
- old_touched_lines: [196, 197, 200]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `RelatedFieldListFilter.field_choices` method 196-201

Deleted declarations in hunk:

- function `field_choices` indent=4 scope=`RelatedFieldListFilter`

Added declarations:

- NEW: function `field_admin_ordering` indent=4 scope=`RelatedFieldListFilter`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base
- paired signature/existing replacement: function `field_choices` indent=4 scope=`RelatedFieldListFilter`; base-side same declaration: present
  matching deleted: function `field_choices` indent=4 scope=`RelatedFieldListFilter`

Unified diff hunk:

```diff
@@ -193,11 +193,17 @@ def has_output(self):
     def expected_parameters(self):
         return [self.lookup_kwarg, self.lookup_kwarg_isnull]

-    def field_choices(self, field, request, model_admin):
-        ordering = ()
+    def field_admin_ordering(self, field, request, model_admin):
+        """
+        Return the model admin's ordering for related field, if provided.
+        """
         related_admin = model_admin.admin_site._registry.get(field.remote_field.model)
         if related_admin is not None:
-            ordering = related_admin.get_ordering(request)
+            return related_admin.get_ordering(request)
+        return ()
+
+    def field_choices(self, field, request, model_admin):
+        ordering = self.field_admin_ordering(field, request, model_admin)
         return field.get_choices(include_blank=False, ordering=ordering)

     def choices(self, changelist):
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 6: django__django-11964

- repo: `django/django`
- base_commit: `fc2b1cc926e34041953738e58fa6ad3053059b22`
- selected_120: False
- dev30: False
- impact: HIGH IMPACT
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `complete` -> `partial`

### Gold Edit Files

- `django/db/models/enums.py`

### Gold Edit Symbols

- `django/db/models/enums.py` `Choices` class 61-63

### Newly Detected Declaration Evidence

#### Evidence 1: `django/db/models/enums.py`

- hunk_header: `@@ -60,7 +60,13 @@ def values(cls):`
- old_touched_lines: [63]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `Choices` class 61-63

Deleted declarations in hunk:

- none

Added declarations:

- NEW: function `__str__` indent=4 scope=`Choices`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -60,7 +60,13 @@ def values(cls):

 class Choices(enum.Enum, metaclass=ChoicesMeta):
     """Class for creating enumerated choices."""
-    pass
+
+    def __str__(self):
+        """
+        Use value when cast to str, so that Choices set as model instance
+        attributes are rendered as expected in templates and similar contexts.
+        """
+        return str(self.value)


 class IntegerChoices(int, Choices):
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 7: django__django-13513

- repo: `django/django`
- base_commit: `6599608c4d0befdcb820ddccce55f183f247ae4f`
- selected_120: False
- dev30: False
- impact: metadata-only
- no_base_symbol_edits: 1 -> 2
- symbol_gold_status: `partial` -> `partial`

### Gold Edit Files

- `django/views/debug.py`

### Gold Edit Symbols

- `django/views/debug.py` `ExceptionReporter.get_traceback_frames` method 397-471

### Newly Detected Declaration Evidence

#### Evidence 1: `django/views/debug.py`

- hunk_header: `@@ -394,19 +394,19 @@ def _get_lines_from_file(self, filename, lineno, context_lines, loader=None, mod`
- old_touched_lines: [397, 398, 399, 400, 401, 402, 409]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `ExceptionReporter.get_traceback_frames` method 397-471

Deleted declarations in hunk:

- function `get_traceback_frames` indent=4 scope=`ExceptionReporter`
- function `explicit_or_implicit_cause` indent=8 scope=`ExceptionReporter.get_traceback_frames`

Added declarations:

- NEW: function `_get_explicit_or_implicit_cause` indent=4 scope=`ExceptionReporter`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base
- paired signature/existing replacement: function `get_traceback_frames` indent=4 scope=`ExceptionReporter`; base-side same declaration: present
  matching deleted: function `get_traceback_frames` indent=4 scope=`ExceptionReporter`

Unified diff hunk:

```diff
@@ -394,19 +394,19 @@ def _get_lines_from_file(self, filename, lineno, context_lines, loader=None, mod
             return None, [], None, []
         return lower_bound, pre_context, context_line, post_context

-    def get_traceback_frames(self):
-        def explicit_or_implicit_cause(exc_value):
-            explicit = getattr(exc_value, '__cause__', None)
-            suppress_context = getattr(exc_value, '__suppress_context__', None)
-            implicit = getattr(exc_value, '__context__', None)
-            return explicit or (None if suppress_context else implicit)
+    def _get_explicit_or_implicit_cause(self, exc_value):
+        explicit = getattr(exc_value, '__cause__', None)
+        suppress_context = getattr(exc_value, '__suppress_context__', None)
+        implicit = getattr(exc_value, '__context__', None)
+        return explicit or (None if suppress_context else implicit)

+    def get_traceback_frames(self):
         # Get the exception and all its causes
         exceptions = []
         exc_value = self.exc_value
         while exc_value:
             exceptions.append(exc_value)
-            exc_value = explicit_or_implicit_cause(exc_value)
+            exc_value = self._get_explicit_or_implicit_cause(exc_value)
             if exc_value in exceptions:
                 warnings.warn(
                     "Cycle in the exception chain detected: exception '%s' "
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 8: django__django-14752

- repo: `django/django`
- base_commit: `b64db05b9cedd96905d637a2d824cbbf428e40e7`
- selected_120: False
- dev30: False
- impact: HIGH IMPACT
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `complete` -> `partial`

### Gold Edit Files

- `django/contrib/admin/views/autocomplete.py`

### Gold Edit Symbols

- `django/contrib/admin/views/autocomplete.py` `AutocompleteJsonView.get` method 12-33

### Newly Detected Declaration Evidence

#### Evidence 1: `django/contrib/admin/views/autocomplete.py`

- hunk_header: `@@ -26,12 +27,19 @@ def get(self, request, *args, **kwargs):`
- old_touched_lines: [29]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `AutocompleteJsonView.get` method 12-33

Deleted declarations in hunk:

- none

Added declarations:

- NEW: function `serialize_result` indent=4 scope=`AutocompleteJsonView`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -26,12 +27,19 @@ def get(self, request, *args, **kwargs):
         context = self.get_context_data()
         return JsonResponse({
             'results': [
-                {'id': str(getattr(obj, to_field_name)), 'text': str(obj)}
+                self.serialize_result(obj, to_field_name)
                 for obj in context['object_list']
             ],
             'pagination': {'more': context['page_obj'].has_next()},
         })

+    def serialize_result(self, obj, to_field_name):
+        """
+        Convert the provided model object to a dictionary that is added to the
+        results list.
+        """
+        return {'id': str(getattr(obj, to_field_name)), 'text': str(obj)}
+
     def get_paginator(self, *args, **kwargs):
         """Use the ModelAdmin's paginator."""
         return self.model_admin.get_paginator(self.request, *args, **kwargs)
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 9: django__django-15268

- repo: `django/django`
- base_commit: `0ab58c120939093fea90822f376e1866fc714d1f`
- selected_120: False
- dev30: False
- impact: metadata-only
- no_base_symbol_edits: 1 -> 2
- symbol_gold_status: `partial` -> `partial`

### Gold Edit Files

- `django/db/migrations/operations/models.py`

### Gold Edit Symbols

- `django/db/migrations/operations/models.py` `ModelOperation.reduce` method 34-38

### Newly Detected Declaration Evidence

#### Evidence 1: `django/db/migrations/operations/models.py`

- hunk_header: `@@ -34,9 +34,12 @@ def references_model(self, name, app_label):`
- old_touched_lines: [37]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `ModelOperation.reduce` method 34-38

Deleted declarations in hunk:

- none

Added declarations:

- NEW: function `can_reduce_through` indent=4 scope=`ModelOperation`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -34,9 +34,12 @@ def references_model(self, name, app_label):
     def reduce(self, operation, app_label):
         return (
             super().reduce(operation, app_label) or
-            not operation.references_model(self.name, app_label)
+            self.can_reduce_through(operation, app_label)
         )

+    def can_reduce_through(self, operation, app_label):
+        return not operation.references_model(self.name, app_label)
+

 class CreateModel(ModelOperation):
     """Create a model's table."""
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 10: pydata__xarray-3095

- repo: `pydata/xarray`
- base_commit: `1757dffac2fa493d7b9a074b84cf8c830a706688`
- selected_120: True
- dev30: True
- impact: metadata-only
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `partial` -> `partial`

### Gold Edit Files

- `xarray/core/indexing.py`
- `xarray/core/variable.py`

### Gold Edit Symbols

- `xarray/core/indexing.py` `PandasIndexAdapter` class 1229-1307
- `xarray/core/indexing.py` `PandasIndexAdapter.__init__` method 1232-1244
- `xarray/core/indexing.py` `PandasIndexAdapter.dtype` method 1247-1248
- `xarray/core/indexing.py` `PandasIndexAdapter.__array__` method 1250-1258
- `xarray/core/indexing.py` `PandasIndexAdapter.shape` method 1261-1263
- `xarray/core/indexing.py` `PandasIndexAdapter.__getitem__` method 1265-1300
- `xarray/core/indexing.py` `PandasIndexAdapter.transpose` method 1302-1303
- `xarray/core/indexing.py` `PandasIndexAdapter.__repr__` method 1305-1307
- `xarray/core/variable.py` `IndexVariable.copy` method 1920-1959

### Newly Detected Declaration Evidence

#### Evidence 1: `xarray/core/indexing.py`

- hunk_header: `@@ -1299,9 +1310,20 @@ def __getitem__(self, indexer):`
- old_touched_lines: [1302, 1305]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `PandasIndexAdapter.transpose` method 1302-1303
- `PandasIndexAdapter.__repr__` method 1305-1307

Deleted declarations in hunk:

- function `transpose` indent=4 scope=`PandasIndexAdapter`
- function `__repr__` indent=4 scope=`PandasIndexAdapter`

Added declarations:

- paired signature/existing replacement: function `transpose` indent=4 scope=`PandasIndexAdapter`; base-side same declaration: present
  matching deleted: function `transpose` indent=4 scope=`PandasIndexAdapter`
- paired signature/existing replacement: function `__repr__` indent=4 scope=`PandasIndexAdapter`; base-side same declaration: present
  matching deleted: function `__repr__` indent=4 scope=`PandasIndexAdapter`
- NEW: function `copy` indent=4 scope=`PandasIndexAdapter`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -1299,9 +1310,20 @@ def __getitem__(self, indexer):

         return result

-    def transpose(self, order):
+    def transpose(self, order) -> pd.Index:
         return self.array  # self.array should be always one-dimensional

-    def __repr__(self):
+    def __repr__(self) -> str:
         return ('%s(array=%r, dtype=%r)'
                 % (type(self).__name__, self.array, self.dtype))
+
+    def copy(self, deep: bool = True) -> 'PandasIndexAdapter':
+        # Not the same as just writing `self.array.copy(deep=deep)`, as
+        # shallow copies of the underlying numpy.ndarrays become deep ones
+        # upon pickling
+        # >>> len(pickle.dumps((self.array, self.array)))
+        # 4000281
+        # >>> len(pickle.dumps((self.array, self.array.copy(deep=False))))
+        # 8000341
+        array = self.array.copy(deep=True) if deep else self.array
+        return PandasIndexAdapter(array, self._dtype)
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 11: scikit-learn__scikit-learn-25931

- repo: `scikit-learn/scikit-learn`
- base_commit: `e3d1f9ac39e4bf0f31430e779acc50fb05fe1b64`
- selected_120: False
- dev30: False
- impact: HIGH IMPACT
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `complete` -> `partial`

### Gold Edit Files

- `sklearn/ensemble/_iforest.py`

### Gold Edit Symbols

- `sklearn/ensemble/_iforest.py` `IsolationForest.fit` method 268-350
- `sklearn/ensemble/_iforest.py` `IsolationForest.score_samples` method 407-440

### Newly Detected Declaration Evidence

#### Evidence 1: `sklearn/ensemble/_iforest.py`

- hunk_header: `@@ -428,15 +430,21 @@ def score_samples(self, X):`
- old_touched_lines: [431, 432, 433, 434, 438, 439]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `IsolationForest.score_samples` method 407-440

Deleted declarations in hunk:

- none

Added declarations:

- NEW: function `_score_samples` indent=4 scope=`IsolationForest`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -428,15 +430,21 @@ def score_samples(self, X):
             The anomaly score of the input samples.
             The lower, the more abnormal.
         """
-        # code structure from ForestClassifier/predict_proba
-
-        check_is_fitted(self)
-
         # Check data
         X = self._validate_data(X, accept_sparse="csr", dtype=np.float32, reset=False)

-        # Take the opposite of the scores as bigger is better (here less
-        # abnormal)
+        return self._score_samples(X)
+
+    def _score_samples(self, X):
+        """Private version of score_samples without input validation.
+
+        Input validation would remove feature names, so we disable it.
+        """
+        # Code structure from ForestClassifier/predict_proba
+
+        check_is_fitted(self)
+
+        # Take the opposite of the scores as bigger is better (here less abnormal)
         return -self._compute_chunked_score_samples(X)

     def _compute_chunked_score_samples(self, X):
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 12: sphinx-doc__sphinx-8593

- repo: `sphinx-doc/sphinx`
- base_commit: `07983a5a8704ad91ae855218ecbda1c8598200ca`
- selected_120: False
- dev30: False
- impact: metadata-only
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `partial` -> `partial`

### Gold Edit Files

- `sphinx/ext/autodoc/__init__.py`
- `sphinx/ext/autodoc/importer.py`

### Gold Edit Symbols

- `sphinx/ext/autodoc/__init__.py` `ModuleDocumenter.get_object_members` method 1046-1074
- `sphinx/ext/autodoc/importer.py` `get_module_members` function 140-160

### Newly Detected Declaration Evidence

#### Evidence 1: `sphinx/ext/autodoc/__init__.py`

- hunk_header: `@@ -1043,30 +1043,54 @@ def add_directive_header(self, sig: str) -> None:`
- old_touched_lines: [1048, 1052, 1054, 1055, 1056, 1057, 1058, 1059, 1061, 1066, 1067, 1068, 1069]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `ModuleDocumenter.get_object_members` method 1046-1074

Deleted declarations in hunk:

- none

Added declarations:

- NEW: function `get_module_members` indent=4 scope=`ModuleDocumenter`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -1043,30 +1043,54 @@ def add_directive_header(self, sig: str) -> None:
         if self.options.deprecated:
             self.add_line('   :deprecated:', sourcename)

+    def get_module_members(self) -> Dict[str, ObjectMember]:
+        """Get members of target module."""
+        if self.analyzer:
+            attr_docs = self.analyzer.attr_docs
+        else:
+            attr_docs = {}
+
+        members = {}  # type: Dict[str, ObjectMember]
+        for name in dir(self.object):
+            try:
+                value = safe_getattr(self.object, name, None)
+                docstring = attr_docs.get(('', name), [])
+                members[name] = ObjectMember(name, value, docstring="\n".join(docstring))
+            except AttributeError:
+                continue
+
+        # annotation only member (ex. attr: int)
+        try:
+            for name in inspect.getannotations(self.object):
+                if name not in members:
+                    docstring = attr_docs.get(('', name), [])
+                    members[name] = ObjectMember(name, INSTANCEATTR,
+                                                 docstring="\n".join(docstring))
+        except AttributeError:
+            pass
+
+        return members
+
     def get_object_members(self, want_all: bool) -> Tuple[bool, ObjectMembers]:
+        members = self.get_module_members()
         if want_all:
-            members = get_module_members(self.object)
             if not self.__all__:
                 # for implicit module members, check __module__ to avoid
                 # documenting imported objects
-                return True, members
+                return True, list(members.values())
             else:
-                ret = []
-                for name, value in members:
-                    if name in self.__all__:
-                        ret.append(ObjectMember(name, value))
-                    else:
-                        ret.append(ObjectMember(name, value, skipped=True))
+                for member in members.values():
+                    if member.__name__ not in self.__all__:
+                        member.skipped = True

-                return False, ret
+                return False, list(members.values())
         else:
             memberlist = self.options.members or []
             ret = []
             for name in memberlist:
-                try:
-                    value = safe_getattr(self.object, name)
-                    ret.append(ObjectMember(name, value))
-                except AttributeError:
+                if name in members:
+                    ret.append(members[name])
+                else:
                     logger.warning(__('missing attribute mentioned in :members: option: '
                                       'module %s, attribute %s') %
                                    (safe_getattr(self.object, '__name__', '???'), name),
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 13: sphinx-doc__sphinx-9229

- repo: `sphinx-doc/sphinx`
- base_commit: `876fa81e0a038cda466925b85ccf6c5452e0f685`
- selected_120: False
- dev30: False
- impact: HIGH IMPACT
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `complete` -> `partial`

### Gold Edit Files

- `sphinx/ext/autodoc/__init__.py`

### Gold Edit Symbols

- `sphinx/ext/autodoc/__init__.py` `ClassDocumenter.get_doc` method 1676-1722
- `sphinx/ext/autodoc/__init__.py` `ClassDocumenter.add_content` method 1724-1732

### Newly Detected Declaration Evidence

#### Evidence 1: `sphinx/ext/autodoc/__init__.py`

- hunk_header: `@@ -1721,9 +1725,18 @@ def get_doc(self, ignore: int = None) -> Optional[List[List[str]]]:`
- old_touched_lines: [1726]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `ClassDocumenter.add_content` method 1724-1732

Deleted declarations in hunk:

- none

Added declarations:

- NEW: function `get_variable_comment` indent=4 scope=`ClassDocumenter`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -1721,9 +1725,18 @@ def get_doc(self, ignore: int = None) -> Optional[List[List[str]]]:
         tab_width = self.directive.state.document.settings.tab_width
         return [prepare_docstring(docstring, ignore, tab_width) for docstring in docstrings]

+    def get_variable_comment(self) -> Optional[List[str]]:
+        try:
+            key = ('', '.'.join(self.objpath))
+            analyzer = ModuleAnalyzer.for_module(self.get_real_modname())
+            analyzer.analyze()
+            return list(self.analyzer.attr_docs.get(key, []))
+        except PycodeError:
+            return None
+
     def add_content(self, more_content: Optional[StringList], no_docstring: bool = False
                     ) -> None:
-        if self.doc_as_attr:
+        if self.doc_as_attr and not self.get_variable_comment():
             try:
                 more_content = StringList([_('alias of %s') % restify(self.object)], source='')
             except AttributeError:
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 14: sphinx-doc__sphinx-9461

- repo: `sphinx-doc/sphinx`
- base_commit: `939c7bb7ff7c53a4d27df067cea637540f0e1dad`
- selected_120: False
- dev30: False
- impact: HIGH IMPACT
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `complete` -> `partial`

### Gold Edit Files

- `sphinx/domains/python.py`
- `sphinx/ext/autodoc/__init__.py`
- `sphinx/util/inspect.py`

### Gold Edit Symbols

- `sphinx/domains/python.py` `PyProperty` class 849-886
- `sphinx/domains/python.py` `PyProperty.get_signature_prefix` method 867-872
- `sphinx/ext/autodoc/__init__.py` `Documenter.filter_members` method 669-818
- `sphinx/ext/autodoc/__init__.py` `PropertyDocumenter.can_document_member` method 2662-2664
- `sphinx/ext/autodoc/__init__.py` `PropertyDocumenter.add_directive_header` method 2673-2691
- `sphinx/util/inspect.py` `isclassmethod` function 248-255
- `sphinx/util/inspect.py` `getdoc` function 830-865

### Newly Detected Declaration Evidence

#### Evidence 1: `sphinx/ext/autodoc/__init__.py`

- hunk_header: `@@ -2661,7 +2661,32 @@ class PropertyDocumenter(DocstringStripSignatureMixin, ClassLevelDocumenter):  #`
- old_touched_lines: [2664]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `PropertyDocumenter.can_document_member` method 2662-2664

Deleted declarations in hunk:

- none

Added declarations:

- NEW: function `import_object` indent=4 scope=`PropertyDocumenter`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -2661,7 +2661,32 @@ class PropertyDocumenter(DocstringStripSignatureMixin, ClassLevelDocumenter):  #
     @classmethod
     def can_document_member(cls, member: Any, membername: str, isattr: bool, parent: Any
                             ) -> bool:
-        return inspect.isproperty(member) and isinstance(parent, ClassDocumenter)
+        if isinstance(parent, ClassDocumenter):
+            if inspect.isproperty(member):
+                return True
+            else:
+                __dict__ = safe_getattr(parent.object, '__dict__', {})
+                obj = __dict__.get(membername)
+                return isinstance(obj, classmethod) and inspect.isproperty(obj.__func__)
+        else:
+            return False
+
+    def import_object(self, raiseerror: bool = False) -> bool:
+        """Check the exisitence of uninitialized instance attribute when failed to import
+        the attribute."""
+        ret = super().import_object(raiseerror)
+        if ret and not inspect.isproperty(self.object):
+            __dict__ = safe_getattr(self.parent, '__dict__', {})
+            obj = __dict__.get(self.objpath[-1])
+            if isinstance(obj, classmethod) and inspect.isproperty(obj.__func__):
+                self.object = obj.__func__
+                self.isclassmethod = True
+                return True
+            else:
+                return False
+
+        self.isclassmethod = False
+        return ret

     def document_members(self, all_members: bool = False) -> None:
         pass
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:

## Task 15: sympy__sympy-13974

- repo: `sympy/sympy`
- base_commit: `84c125972ad535b2dfb245f8d311d347b45e5b8a`
- selected_120: False
- dev30: False
- impact: metadata-only
- no_base_symbol_edits: 0 -> 1
- symbol_gold_status: `partial` -> `partial`

### Gold Edit Files

- `sympy/physics/quantum/tensorproduct.py`

### Gold Edit Symbols

- `sympy/physics/quantum/tensorproduct.py` `tensor_product_simp_Mul` function 271-345
- `sympy/physics/quantum/tensorproduct.py` `tensor_product_simp` function 348-393

### Newly Detected Declaration Evidence

#### Evidence 1: `sympy/physics/quantum/tensorproduct.py`

- hunk_header: `@@ -335,15 +344,32 @@ def tensor_product_simp_Mul(e):`
- old_touched_lines: [338, 339, 340, 341]
- reason: inserted block declares symbol unavailable in base

Mapped existing base symbols:

- `tensor_product_simp_Mul` function 271-345

Deleted declarations in hunk:

- none

Added declarations:

- NEW: function `tensor_product_simp_Pow` indent=0 scope=`<module>`; base-side same declaration: absent
  reason: inserted block declares symbol unavailable in base

Unified diff hunk:

```diff
@@ -335,15 +344,32 @@ def tensor_product_simp_Mul(e):
                 for i in range(len(new_args)):
                     new_args[i] = new_args[i] * next.args[i]
             else:
-                # this won't quite work as we don't want next in the
-                # TensorProduct
-                for i in range(len(new_args)):
-                    new_args[i] = new_args[i] * next
+                if isinstance(next, Pow):
+                    if isinstance(next.base, TensorProduct):
+                        new_tp = tensor_product_simp_Pow(next)
+                        for i in range(len(new_args)):
+                            new_args[i] = new_args[i] * new_tp.args[i]
+                    else:
+                        raise TypeError('TensorProduct expected, got: %r' % next)
+                else:
+                    raise TypeError('TensorProduct expected, got: %r' % next)
             current = next
         return Mul(*c_part) * TensorProduct(*new_args)
+    elif e.has(Pow):
+        new_args = [ tensor_product_simp_Pow(nc) for nc in nc_part ]
+        return tensor_product_simp_Mul(Mul(*c_part) * TensorProduct(*new_args))
     else:
         return e

+def tensor_product_simp_Pow(e):
+    """Evaluates ``Pow`` expressions whose base is ``TensorProduct``"""
+    if not isinstance(e, Pow):
+        return e
+
+    if isinstance(e.base, TensorProduct):
+        return TensorProduct(*[ b**e.exp for b in e.base.args])
+    else:
+        return e

 def tensor_product_simp(e, **hints):
     """Try to simplify and combine TensorProducts.
```


### Human Decision Fields

- new_declaration_correctness: pending
- scope_match_correctness: pending
- signature_false_positive_check: pending
- status_transition_correctness: pending
- decision: pending
- notes:
