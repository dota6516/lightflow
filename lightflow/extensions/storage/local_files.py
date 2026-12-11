"""Bounded local reads under a trusted POSIX directory."""

from contextlib import ExitStack
import os
from pathlib import Path
import stat

from ..errors import ContractError, ErrorCode


def read_local_file(root: Path, parts: tuple[str, ...], max_bytes: int) -> bytes:
  """Open each component relative to its parent without following symlinks."""
  if not parts or any(not part or part in (".", "..") or "/" in part for part in parts):
    raise ContractError("", "Invalid relative file locator.")
  if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW"):
    raise ContractError("", "Local definition storage requires POSIX directory-relative opens.",
                        ErrorCode.STATE_CONFLICT)
  dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
  file_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
  try:
    with ExitStack() as stack:
      directory = os.open(root, dir_flags)
      stack.callback(os.close, directory)
      for part in parts[:-1]:
        directory = os.open(part, dir_flags, dir_fd=directory)
        stack.callback(os.close, directory)
      fd = os.open(parts[-1], file_flags, dir_fd=directory)
      file = stack.enter_context(os.fdopen(fd, "rb"))
      if not stat.S_ISREG(os.fstat(fd).st_mode):
        raise ContractError("", "Expected a regular file.", ErrorCode.STATE_CORRUPT)
      data = file.read(max_bytes + 1)
  except OSError as exc:
    raise ContractError("", "Cannot read the local definition file.", ErrorCode.STATE_CORRUPT) from exc
  if len(data) > max_bytes:
    raise ContractError("", "Local definition file exceeds its byte limit.",
                        ErrorCode.RESOURCE_LIMIT)
  return data


def sync_directory(directory: Path) -> None:
  """Sync directory entries after publishing immutable content."""
  fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
  try:
    os.fsync(fd)
  finally:
    os.close(fd)
