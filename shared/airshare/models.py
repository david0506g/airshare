"""Transfer data structures and their UI-safe serialisation."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class TransferFile:
    index: int
    name: str
    relative_path: str
    size: int
    status: str = "pending"
    received: int = 0
    dest_path: Optional[str] = None
    error: str = ""

    def public(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "relative_path": self.relative_path,
            "size": self.size,
            "status": self.status,
            "received": self.received if self.status != "done" else self.size,
            "error": self.error,
        }


@dataclass
class Transfer:
    id: str
    direction: str  # "out" or "in"
    peer_id: str
    peer_name: str
    peer_platform: str
    peer_address: str
    files: List[TransferFile]
    status: str
    message: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    accepted_at: Optional[float] = None
    completed_at: Optional[float] = None
    expires_at: Optional[float] = None
    error: str = ""
    # Internal: never serialised directly.
    remote_id: str = ""
    remote_token: str = ""
    save_dir: str = ""
    uploading_index: Optional[int] = None

    @property
    def total_size(self) -> int:
        return sum(max(0, item.size) for item in self.files)

    @property
    def transferred(self) -> int:
        total = 0
        for item in self.files:
            if item.status == "done":
                total += item.size
            elif item.received:
                total += min(item.received, item.size)
        return total

    @property
    def done_files(self) -> int:
        return sum(1 for item in self.files if item.status == "done")

    @property
    def progress(self) -> int:
        total = self.total_size
        if total <= 0:
            return 100 if self.status == "completed" else 0
        return max(0, min(100, int(self.transferred * 100 / total)))

    @property
    def is_finished(self) -> bool:
        return self.status in {"completed", "declined", "failed", "canceled", "expired"}

    @property
    def needs_attention(self) -> bool:
        return self.direction == "in" and self.status == "pending"

    def public(self) -> Dict[str, Any]:
        folder_name = Path(self.save_dir).name if self.save_dir else ""
        return {
            "id": self.id,
            "direction": self.direction,
            "peer_id": self.peer_id,
            "peer_name": self.peer_name,
            "peer_platform": self.peer_platform,
            "peer_address": self.peer_address,
            "status": self.status,
            "message": self.message,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "accepted_at": self.accepted_at,
            "completed_at": self.completed_at,
            "expires_at": self.expires_at,
            "error": self.error,
            "files": [item.public() for item in self.files],
            "total_size": self.total_size,
            "transferred": self.transferred,
            "progress": self.progress,
            "done_files": self.done_files,
            "file_count": len(self.files),
            "folder_name": folder_name,
            "uploading_index": self.uploading_index,
        }

    def archive(self) -> Dict[str, Any]:
        """A compact, persistent record (still not exposed directly)."""
        folder_name = Path(self.save_dir).name if self.save_dir else ""
        dest_paths = {item.index: item.dest_path for item in self.files if item.dest_path}
        return {
            "id": self.id,
            "direction": self.direction,
            "peer_name": self.peer_name,
            "peer_platform": self.peer_platform,
            "status": self.status,
            "message": self.message,
            "created_at": self.created_at,
            "completed_at": self.completed_at or self.updated_at,
            "total_size": self.total_size,
            "file_count": len(self.files),
            "files": [
                {
                    "index": item.index,
                    "name": item.name,
                    "relative_path": item.relative_path,
                    "size": item.size,
                    "status": item.status,
                }
                for item in self.files
            ],
            "folder_name": folder_name,
            "save_dir": self.save_dir,
            "dest_paths": dest_paths,
        }

    @classmethod
    def from_archive(cls, data: Dict[str, Any]) -> Dict[str, Any]:
        """History entries stay in their compact shape; add safe UI fields."""
        entry = dict(data)
        entry.pop("save_dir", None)
        entry.pop("dest_paths", None)
        entry.setdefault("transferred", entry.get("total_size", 0))
        entry.setdefault("progress", 100 if entry.get("status") == "completed" else 0)
        entry.setdefault("done_files", entry.get("file_count", 0))
        entry.setdefault("peer_address", "")
        entry.setdefault("accepted_at", None)
        entry.setdefault("expires_at", None)
        entry.setdefault("error", "")
        entry["history"] = True
        return entry
