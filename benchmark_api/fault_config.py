"""Fault injection configuration for the Logistics Benchmark API.

Strictly isolated from the testing agent.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class BenchmarkMode(str, Enum):
    SEEDED = "seeded"
    CLEAN = "clean"
    LEGACY_V1 = "legacy_v1"
    V2_MIGRATION = "v2_migration"


@dataclass
class FaultConfig:
    mode: BenchmarkMode = BenchmarkMode.SEEDED
    def01_timezone_inconsistency: bool = True
    def02_invalid_status_transition: bool = True
    def03_duplicate_shipment_idempotency: bool = True
    def04_missing_downstream_notification: bool = True
    def05_incorrect_billing_calculation: bool = True
    def06_geofencing_boundary_failure: bool = True
    def07_api_version_incompatibility: bool = True
    def08_migration_response_parity: bool = True
    def09_missing_authorization_bola_bfla: bool = True
    def10_invalid_payload_acceptance: bool = True
    def11_pod_data_persistence_failure: bool = True
    def12_incorrect_pagination_sorting: bool = True
    def13_broken_filtering: bool = True
    def14_response_schema_mismatch: bool = True
    def15_performance_degradation_under_load: bool = True

    @classmethod
    def for_mode(cls, mode: BenchmarkMode | str) -> "FaultConfig":
        if isinstance(mode, str):
            mode = BenchmarkMode(mode)
        if mode in (BenchmarkMode.CLEAN, BenchmarkMode.LEGACY_V1):
            return cls(
                mode=mode,
                def01_timezone_inconsistency=False,
                def02_invalid_status_transition=False,
                def03_duplicate_shipment_idempotency=False,
                def04_missing_downstream_notification=False,
                def05_incorrect_billing_calculation=False,
                def06_geofencing_boundary_failure=False,
                def07_api_version_incompatibility=False,
                def08_migration_response_parity=False,
                def09_missing_authorization_bola_bfla=False,
                def10_invalid_payload_acceptance=False,
                def11_pod_data_persistence_failure=False,
                def12_incorrect_pagination_sorting=False,
                def13_broken_filtering=False,
                def14_response_schema_mismatch=False,
                def15_performance_degradation_under_load=False,
            )
        if mode == BenchmarkMode.V2_MIGRATION:
            # Clean baseline except migration parity & breaking contract drifts
            cfg = cls.for_mode(BenchmarkMode.CLEAN)
            cfg.mode = BenchmarkMode.V2_MIGRATION
            cfg.def08_migration_response_parity = True
            return cfg
        return cls(mode=BenchmarkMode.SEEDED)
