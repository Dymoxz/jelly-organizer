from __future__ import annotations

import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from jelly_organizer.models import PlannedOperation, TransactionRecord, ValidatedPlan


class ExecutionError(RuntimeError):
    """Raised when applying or undoing a plan fails a pre-flight safety check."""


class PlanExecutor:
    """Applies validated media move plans and maintains a reversible transaction log."""

    def __init__(self, media_root: Path, data_dir: Path) -> None:
        self.media_root = media_root
        self.history_dir = data_dir / "history"

    def _ensure_history_dir(self) -> None:
        self.history_dir.mkdir(parents=True, exist_ok=True)

    def _record_path(self, run_id: str) -> Path:
        return self.history_dir / f"{run_id}.json"

    def _mkdir_tracking(self, target_dir: Path, created_dirs: list[str]) -> None:
        """Create target_dir and record each newly created directory relative to media_root."""
        missing: list[Path] = []
        curr = target_dir
        root_resolved = self.media_root.resolve()
        while not curr.exists():
            missing.append(curr)
            if curr.parent == curr or curr.parent.resolve() == root_resolved:
                break
            curr = curr.parent
        for directory in reversed(missing):
            directory.mkdir(exist_ok=True)
            rel = directory.relative_to(self.media_root).as_posix()
            if rel not in created_dirs:
                created_dirs.append(rel)

    def _cleanup_empty_ancestors(self, start_dir: Path, removed_empty_dirs: list[str]) -> None:
        """Remove empty source subdirectories without ever deleting movies/ or shows/ roots."""
        protected = {
            self.media_root.resolve(),
            (self.media_root / "movies").resolve(),
            (self.media_root / "shows").resolve(),
        }
        curr = start_dir
        while curr.exists() and curr.is_dir():
            if curr.resolve() in protected:
                break
            try:
                if any(curr.iterdir()):
                    break
                curr.rmdir()
            except OSError:
                break
            rel = curr.relative_to(self.media_root).as_posix()
            if rel not in removed_empty_dirs:
                removed_empty_dirs.append(rel)
            curr = curr.parent

    def apply(self, plan: ValidatedPlan, prompt: str) -> TransactionRecord:
        """Execute all operations in a ValidatedPlan and write a persistent TransactionRecord."""
        if not plan.operations:
            raise ExecutionError("No valid operations to apply.")

        # Pre-flight re-check before mutating the filesystem
        for op in plan.operations:
            src_abs = self.media_root / op.src
            dst_abs = self.media_root / op.dst
            if not src_abs.exists():
                raise ExecutionError(f"Source vanished before execution: {op.src}")
            if dst_abs.exists():
                raise ExecutionError(f"Destination already exists: {op.dst}")

        now = datetime.now(timezone.utc)
        run_id = f"{now.strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:8]}"

        executed_ops: list[PlannedOperation] = []
        created_dirs: list[str] = []
        removed_empty_dirs: list[str] = []
        source_parents_to_check: list[Path] = []

        for op in plan.operations:
            src_abs = self.media_root / op.src
            dst_abs = self.media_root / op.dst
            self._mkdir_tracking(dst_abs.parent, created_dirs)
            shutil.move(str(src_abs), str(dst_abs))
            executed_ops.append(op)
            if op.op == "move_file":
                source_parents_to_check.append(src_abs.parent)

        for parent in source_parents_to_check:
            self._cleanup_empty_ancestors(parent, removed_empty_dirs)

        record = TransactionRecord(
            run_id=run_id,
            timestamp=now.isoformat(),
            prompt=prompt,
            summary=plan.summary,
            executed_ops=executed_ops,
            created_dirs=created_dirs,
            removed_empty_dirs=removed_empty_dirs,
        )

        self._ensure_history_dir()
        self._record_path(run_id).write_text(record.model_dump_json(indent=2), encoding="utf-8")
        return record

    def list_transactions(self) -> list[TransactionRecord]:
        if not self.history_dir.exists():
            return []
        records: list[TransactionRecord] = []
        for path in sorted(self.history_dir.glob("*.json"), reverse=True):
            try:
                records.append(TransactionRecord.model_validate_json(path.read_text(encoding="utf-8")))
            except Exception:
                continue
        return records

    def get_transaction(self, run_id: str | None = None) -> TransactionRecord:
        if run_id:
            path = self._record_path(run_id)
            if not path.exists():
                raise ExecutionError(f"Transaction '{run_id}' not found.")
            return TransactionRecord.model_validate_json(path.read_text(encoding="utf-8"))

        for record in self.list_transactions():
            if not record.undone:
                return record
        raise ExecutionError("No applied transactions available to undo.")

    def undo(self, run_id: str | None = None) -> TransactionRecord:
        """Reverse a previously applied transaction safely."""
        record = self.get_transaction(run_id)
        if record.undone:
            raise ExecutionError(f"Transaction '{record.run_id}' was already undone.")

        # Pre-flight verification before mutating anything
        for op in reversed(record.executed_ops):
            src_abs = self.media_root / op.src
            dst_abs = self.media_root / op.dst
            if not dst_abs.exists():
                raise ExecutionError(
                    f"Cannot undo: moved target no longer exists at '{op.dst}'"
                )
            if src_abs.exists():
                raise ExecutionError(
                    f"Cannot undo: original path is now occupied at '{op.src}'"
                )

        # Recreate any source directories that were removed when emptied
        for rel_dir in reversed(record.removed_empty_dirs):
            (self.media_root / rel_dir).mkdir(parents=True, exist_ok=True)

        # Move everything back in reverse order
        for op in reversed(record.executed_ops):
            src_abs = self.media_root / op.src
            dst_abs = self.media_root / op.dst
            src_abs.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst_abs), str(src_abs))

        # Remove newly created directories if they are now empty
        for rel_dir in reversed(record.created_dirs):
            dir_abs = self.media_root / rel_dir
            if dir_abs.exists() and dir_abs.is_dir():
                try:
                    if not any(dir_abs.iterdir()):
                        dir_abs.rmdir()
                except OSError:
                    pass

        record.undone = True
        record.undone_at = datetime.now(timezone.utc).isoformat()
        self._record_path(record.run_id).write_text(
            record.model_dump_json(indent=2), encoding="utf-8"
        )
        return record
