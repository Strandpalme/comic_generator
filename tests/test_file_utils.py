from pathlib import Path

import pytest

from comic.file_utils import atomic_write_bytes


def test_atomic_write_preserves_destination_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "panel.png"
    destination.write_bytes(b"old image")

    def fail_replace(self: Path, target: Path) -> None:
        raise OSError("simulated interrupted rename")

    monkeypatch.setattr(Path, "replace", fail_replace)

    with pytest.raises(OSError, match="simulated"):
        atomic_write_bytes(destination, b"new image")

    assert destination.read_bytes() == b"old image"
    assert list(tmp_path.iterdir()) == [destination]
