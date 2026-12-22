# Stage 2 test coverage index

| Requirement | Obligation | Covering test |
|---|---|---|
| §4 | Health returns exact ready body | `RuntimeAndAuthTests.test_health_probe` |
| Ecosystems | Defaults to plain; ecosystem is part of package identity | `EcosystemTests.test_ecosystems_are_part_of_package_identity_and_plain_is_default` |
| Ecosystems | Invalid ecosystem values rejected on release | `EcosystemTests.test_ecosystem_value_and_version_syntax_are_validated` |
| Ecosystems | Deployment package ordering uses ecosystem then package | `EcosystemTests.test_deployment_package_order_includes_ecosystem_then_name` |
| Ecosystems | Exposure ecosystem filter and invalid/repeated values | `EcosystemTests.test_ecosystem_query_filters_exposures` |
| Versions | Ecosystem grammar rejects invalid versions and >64 chars | `EcosystemTests.test_ecosystem_value_and_version_syntax_are_validated` |
| Versions | Wren prerelease numeric ordering and build ignored | `EcosystemTests.test_wren_version_order_ignores_build_and_orders_prerelease_parts` |
| Versions | Heron epoch, padded release and suffix order | `EcosystemTests.test_heron_epoch_release_padding_and_suffix_order` |
| Versions | Crane epoch, tilde, revision and numeric runs | `EcosystemTests.test_crane_epoch_tilde_revision_and_numeric_runs` |
| Plans | Ecosystem-version upgrade coordinates appear in plan | `YankAndFreezeTests.test_plan_slots_are_shared_by_same_ecosystem_package_version` |
| Plans | Shared non-plain package/version slot across deployments | `YankAndFreezeTests.test_plan_slots_are_shared_by_same_ecosystem_package_version` |
| Yanks | Valid yank canonicalizes to release spelling and blocks plans | `YankAndFreezeTests.test_yank_returns_released_spelling_and_blocks_upgrade` |
| Yanks | Invalid, unreleased, duplicate and idempotent yanks | `YankAndFreezeTests.test_yank_unknown_version_validation_and_idempotency` |
| Freezes | Team/ops permissions, unknown deployment, day interval validation | `YankAndFreezeTests.test_freeze_owner_permissions_and_invalid_ranges` |
| Freezes | Inclusive freeze days suppress plans and later day permits upgrade | `YankAndFreezeTests.test_freeze_suppresses_upgrade_on_each_inclusive_day` |
| Import | Stage-1 plain export restores state and continues clock | `StageTransferTests.test_stage1_export_import_keeps_plain_state_and_clock` |
| Import | Invalid import is atomic | `StageTransferTests.test_invalid_import_changes_nothing` |
| Dashboard | Initial state hides fleet; invalid ops token gives error only | `DashboardTests.test_dashboard_initial_state_and_wrong_token` |
| Dashboard | Summary test IDs, exposure row fields, ecosystem filter, refresh | `DashboardTests.test_dashboard_loads_summary_and_exposure_fields` |
| Browser | Playwright browser suite available and exercised | OPEN until Maker runs browser Python |

Inherited Stage 1 API obligations are covered by the copied tests in `test_contract.py` and
`test_domain.py`. Stage 2 operations with exhaustive refusal-pair precedence, concurrent
requests, persistence after a forced restart, and the real organizer Stage-1 export fixture
remain OPEN.

# Stage 3 test coverage additions

| Requirement | Obligation | Covering test |
|---|---|---|
| Releases | `requires` omitted means empty list | `DependencyTests.test_release_requires_defaults_empty_and_is_returned` |
| Releases | Requirements preserved in response; ecosystem range ordering | `DependencyTests.test_release_requirements_are_preserved`, `test_requirement_range_versions_use_ecosystem_order` |
| Releases | Reject non-list, malformed, self, duplicate, invalid range, >10 requirements | `DependencyTests.test_requirement_validation` |
| Exposures | `via` lists reachable top-level packages in order without repeats | `DependencyTests.test_via_reports_each_reaching_top_level_package_once` |
| Exposures | End-of-day historical version, exploited state and `via` | `HistoryTests.test_exposures_as_of_show_version_state_and_via_then` |
| Summary | Historical day and weighted counts include day-specific criticality/exploit | `HistoryTests.test_summary_as_of_uses_historical_weights_and_exploit` |
| Deployments | Historical criticality, windows, packages and last scan | `HistoryTests.test_deployment_as_of_returns_criticality_windows_and_scan` |
| Queries | `as_of` validation, ordering after limit and after, plus filters/paging | `HistoryTests.test_as_of_validation_and_query_order`, `test_as_of_exposures_keep_other_filters_and_paging` |
| Import | Stage-2 document accepted, completed idempotent response retained, clock continues | `Stage3PlanningAndImportTests.test_stage2_import_defaults_requires_and_keeps_completed_retry` |
| Import | `as_of` floor is imported document's highest day | `Stage3PlanningAndImportTests.test_stage2_import_as_of_cannot_precede_imported_high_day` |
| Plans | Simultaneous coordinated upgrades satisfy dependencies and close exposure | `Stage3PlanningAndImportTests.test_multi_package_upgrade_requires_hold_after_upgrades_together` |
| Plans | Upgrades cannot violate requirements of packages left unchanged | `Stage3PlanningAndImportTests.test_plan_does_not_break_requirement_of_non_upgraded_package` |
| Plans | Minimum-slot closure policy / coordinated sets / shared slots | OPEN; only one coordinated plain-package case is asserted |
| History | Historical overdue after fix_by and closure/reopen past queries | OPEN |
| Import | Organizer-generated Stage-2 export with non-empty varied state | OPEN |
| Browser | Stage-2 dashboard tests carried forward | `test_browser_dashboard.py` (browser Python run still required) |

Inherited Stage 1 and 2 obligations remain in the copied coverage index above.

# Stage 4 additions

| Requirement | Obligation | Covering test |
|---|---|---|
| Amendments | Response and advisory retain new severity and amended_day; fix_by uses severity at read day | `test_amendment_changes_values_and_fix_by_uses_severity_on_read_day` |
| Amendments | Range amendment closes exposure and later amendment reopens a new exposure | `test_amendment_range_can_close_and_later_reopen_exposure` |
| Withdrawal | Withdrawn advisory is absent from exposures and rejects amendment, exploit flag | `test_withdrawal_hides_advisory_and_blocks_mutations` |
| Exploits found late | `since` changes exploited state and historical risk; invalid values and pre-publication refusal | `test_late_exploit_since_changes_historical_exploited_and_weight`, `test_exploit_since_validation_and_before_publication` |
| Late scans | Scan up to 14 days late revises past; later scan supersedes; last_scan_day is maximum | `test_late_scan_revises_past_but_later_scan_takes_effect_from_its_day`, `test_stale_late_scan_is_14_day_boundary` |
| Known history | `known` replays requests accepted through that day; dependency and bounds validation | `test_known_replays_only_requests_accepted_by_known_day` |
| Accepted risk | Acceptance fields suppress overdue and weight for covered day | `test_acceptance_covers_day_and_removes_overdue_weight` |
| Accepted risk | Ownership refusal and no-exposure conflict | `test_acceptance_refusals_for_not_exposed_and_other_team` |
| Failed upgrades | Deployment continues running prior version absent scan | `test_failed_upgrade_leaves_deployment_unchanged` |
| Import | Stage-3 export accepted, content restored, as_of floor enforced | `test_stage3_export_import_retains_state_and_enforces_day_floor` |
| Stage 4 validation | Amendment/withdrawal/acceptance body edge cases, refusal precedence, idempotency pairs, imported stage-3 fixture | OPEN |
| Stage 4 browser | No new page specified | N/A |
