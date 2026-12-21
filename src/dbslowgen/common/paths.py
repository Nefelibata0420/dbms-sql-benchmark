from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class ProjectLayout:
    root: Path

    @property
    def config(self) -> Path:
        return self.root / "config"

    @property
    def registry(self) -> Path:
        return self.root / "registry"

    @property
    def reports(self) -> Path:
        return self.root / "reports"

    def ensure_runtime_dirs(self) -> None:
        for path in (self.registry, self.reports, self.root / "data" / "raw", self.root / "data" / "processed", self.root / "data" / "datasets"):
            path.mkdir(parents=True, exist_ok=True)

def layout() -> ProjectLayout:
    return ProjectLayout(Path(__file__).resolve().parents[3])
