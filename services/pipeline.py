"""Sequential CTF challenge authoring pipeline."""

from collections.abc import Sequence
from typing import Callable

from core.database import SQLiteDatabase
from services.gain_access import GainAccessService
from services.maintain_access import MaintainAccessService
from services.recon import ReconService
from services.report import ReportService
from services.scanning import ScanningService


DEFAULT_STAGES = ("recon", "scanning", "gaining_access", "maintain_access", "report")


class CTFPipeline:
    """Run one workflow stage or pass a CTF brief through all authoring stages."""

    def __init__(
        self,
        services: dict[str, object] | None = None,
        database: SQLiteDatabase | None = None,
    ) -> None:
        self.services = services if services is not None else {}
        self.database = database or SQLiteDatabase.from_environment()
        self._service_factories: dict[str, Callable[[], object]] = {
            "recon": ReconService,
            "scanning": ScanningService,
            "gaining_access": GainAccessService,
            "maintain_access": MaintainAccessService,
            "report": ReportService,
        }

    def run_stage(self, stage: str, request_text: str) -> str:
        normalized = stage.strip().lower().replace("-", "_").replace(" ", "_")
        self._validate_stage(normalized, stage)
        run_id = self.database.create_run(f"stage:{normalized}", request_text)
        stage_result_id = self.database.start_stage(run_id, 0, normalized, request_text)
        try:
            output = self._get_service(normalized).run(request_text)
        except Exception:
            self.database.finish_stage(stage_result_id, "Stage failed.", status="failed")
            self.database.finish_run(run_id, "failed")
            raise
        self.database.finish_stage(stage_result_id, output)
        self.database.finish_run(run_id, "completed")
        return output

    def _validate_stage(self, normalized: str, supplied: str) -> None:
        if normalized not in self._service_factories:
            raise ValueError(
                f"Unknown stage {supplied!r}. Choose from: {', '.join(self._service_factories)}"
            )

    def _get_service(self, normalized: str):
        if normalized not in self.services:
            self.services[normalized] = self._service_factories[normalized]()
        return self.services[normalized]

    def build_challenge(
        self, brief: str, stages: Sequence[str] = DEFAULT_STAGES
    ) -> dict[str, str]:
        """Generate each selected stage, giving later stages earlier results."""
        if not brief or not brief.strip():
            raise ValueError("brief must not be empty")
        if not stages:
            raise ValueError("at least one pipeline stage is required")

        normalized_stages = [
            stage.strip().lower().replace("-", "_").replace(" ", "_") for stage in stages
        ]
        for supplied, normalized in zip(stages, normalized_stages):
            self._validate_stage(normalized, supplied)

        run_id = self.database.create_run("build", brief)
        results: dict[str, str] = {}
        try:
            for position, normalized in enumerate(normalized_stages):
                previous = "\n\n".join(
                    f"## {name}\n{output}" for name, output in results.items()
                )
                request = f"CTF challenge brief:\n{brief.strip()}"
                if previous:
                    request += f"\n\nPrior pipeline results:\n{previous}"
                result_id = self.database.start_stage(run_id, position, normalized, request)
                try:
                    output = self._get_service(normalized).run(request)
                except Exception:
                    self.database.finish_stage(result_id, "Stage failed.", status="failed")
                    raise
                self.database.finish_stage(result_id, output)
                results[normalized] = output
        except Exception:
            self.database.finish_run(run_id, "failed")
            raise
        self.database.finish_run(run_id, "completed")
        return results
