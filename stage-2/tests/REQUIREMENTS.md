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
