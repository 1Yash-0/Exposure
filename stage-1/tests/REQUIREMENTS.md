# Stage 1 obligation index

| Section | Obligation | Covering test |
|---|---|---|
| 4 | Health probe exact status and body | `test_health_probe` |
| 4 | Valid reset/export/import round trip | `test_reset_and_export_round_trip` |
| 4 | Invalid reset/import leave state untouched | `test_bad_reset_is_atomic`, `test_bad_import_is_atomic` |
| 4 | Reset topology, duplicate windows and scalar type validation | `test_reset_rejects_invalid_topology_and_wrong_types` |
| 4 | Auth missing, unknown and disallowed callers | `test_authentication_and_permissions` |
| 5 | Team scope and ops global read | `test_team_visibility_and_ops_access` |
| 4 | Unknown routes, extra segments, slash and methods refuse | `test_unknown_path_method_and_slash_are_not_success` |
| 4, 5, 7 | Unknown deployment/advisory IDs refuse | `test_unknown_path_id` |
| 5 | Token rotation, old token invalid, token uniqueness/team lookup | `test_team_token_rotation_and_reuse` |
| 5 | Token exact body and feed/scanner role rotation | `test_token_body_requires_exact_target_and_day` |
| 3, 6 | Version syntax, length and package name validation | `test_release_versions_and_package_names` |
| 3, 4, 6 | Integer JSON type, day bound, exact object fields and body required | `test_strict_integer_types_and_extra_fields` |
| 12 | Idempotency key bounds and path reuse conflict | `test_idempotency_key_validation_and_path_scope` |
| 4 | Error precedence for token/permission/path | `test_request_check_order_auth_path_body` |
| 6 | New release and duplicate release | `test_release_create_and_duplicate` |
| 7 | Advisory result, read, exploit and duplicate exploit | `test_advisory_create_get_exploit` |
| 7 | Advisory ranges and extra object field validation | `test_advisory_validation` |
| 7 | Severity, likelihood and range count bounds | `test_advisory_severity_likelihood_and_range_count_bounds` |
| 8 | Scan replacement, empty scan and deployment response | `test_scan_replaces_packages_and_deployment_read_shape` |
| 8 | Duplicate package and unavailable release refusal, atomicity | `test_scan_rejects_duplicate_or_unknown_release_atomically` |
| 8 | Scan body required fields, wrong types and extra fields | `test_scan_body_rejects_extra_and_wrong_fields` |
| 8 | Deployment package output order | `test_scan_package_order_is_lexical` |
| 9 | Exposure open, close, reopen and fix-by | `test_exposure_opens_closes_and_reopens` |
| 9 | Advisory publication creates exposure for running package | `test_publication_opens_exposure_for_existing_scan` |
| 9 | Team scope, deployment filter and query bounds | `test_team_exposure_scope_and_query_validation` |
| 9 | Exposure stable ordering, `after` continuation and has_more | `test_exposure_limits_and_paging_order` |
| 8 | Deployment changes and validation | `test_deployment_changes_and_windows` |
| 1, 10 | Plan windows, slot cap and scan remains authoritative | `test_plan_respects_windows_slots_versions_and_does_not_change_scan` |
| 10 | Slot bounds and one plan per day | `test_plan_validation_and_plan_duplicate` |
| 3, 12 | Stale day and exact same-body retry before stale check | `test_stale_day_and_retry_precedence` |
| 11 | Empty summary and risk from criticality × severity | `test_summary_empty_and_exposure_weight_components` |
| 11 | Exploitation multiplier and exploited_open count | `test_exploit_and_overdue_affect_summary_weight` |
| 1, 10 | One upgrade per deployment/package despite multiple exposures | `test_plan_has_one_upgrade_per_deployment_package` |
| 12 | Refusal retries, changed bodies/types, caller scope and restart persistence | OPEN |
| 4, 5 | Every endpoint's full caller matrix and path/body precedence | OPEN |
| 4, 5, 7, 8, 10, 12 | Every operation's malformed body, conflict pair order and malformed route matrix | OPEN |
| 7, 8, 9, 11 | Advisory late publication, exploited/overdue risk, changed criticality history | OPEN |
| 8, 9 | Exposure fix-by persists across deployment changes; exact day boundaries | OPEN |
| 9 | Exposure pagination ordering, `after`, has_more and full page traversal | OPEN |
| 10, 14 | Eligible plan selection, multiple advisories/package, ties and completeness | OPEN |
| 12, 13 | Idempotency survives restart and import includes stored refusal responses | OPEN |
| 13 | Invalid service document import atomicity; export carries all state | OPEN |
| 3, 8 | Non-monotonic scans/changes and first day of observed package change | OPEN |
| 2 | Concurrent requests, abrupt restart, volume/latency limits | OPEN |
