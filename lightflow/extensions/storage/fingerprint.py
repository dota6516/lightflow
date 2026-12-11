"""Fingerprint a trusted code installation without importing capabilities."""

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import platform
import stat
import sys
import sysconfig
from typing import Mapping

from lightflow import __version__

from ..errors import ContractError, ErrorCode, pointer
from .digests import content_digest, require_digest


@dataclass(frozen=True)
class InstalledComponent:
  """Trusted package metadata plus the installed package file or directory."""

  version: str
  build_digest: str
  path: Path


def _file_digest(path: Path) -> str:
  digest = hashlib.sha256()
  fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
  with os.fdopen(fd, "rb") as file:
    if not stat.S_ISREG(os.fstat(fd).st_mode):
      raise OSError("Expected a regular installed file.")
    while chunk := file.read(64 * 1024):
      digest.update(chunk)
  return "sha256:" + digest.hexdigest()


def _installed_digest(root: Path) -> str:
  """Hash relative file names and bytes, excluding interpreter-generated caches."""
  try:
    if root.is_symlink():
      raise OSError("Installed component must not be a symbolic link.")
    if root.is_file():
      return _file_digest(root)
    if not root.is_dir():
      raise OSError("Installed component is missing.")
    files = {}
    pending = [root]
    while pending:
      directory = pending.pop()
      for child in directory.iterdir():
        if child.is_symlink():
          raise OSError("Installed component must not contain symbolic links.")
        if child.is_dir():
          if child.name != "__pycache__":
            pending.append(child)
        elif child.suffix not in (".pyc", ".pyo"):
          files[child.relative_to(root).as_posix()] = _file_digest(child)
    if not files:
      raise OSError("Installed component is empty.")
    return content_digest(files)
  except OSError as exc:
    raise ContractError("", "Cannot measure installed code.", ErrorCode.DIGEST_MISMATCH) from exc


def capture_environment(
    runtime_build_digest: str,
    components: Mapping[str, InstalledComponent],
    *,
    execution_config_digest: str | None = None,
) -> str:
  """Measure local runtime and configured dependency/capability installations.

  Component paths and build digests come from trusted deployment configuration.
  The caller supplies the complete component inventory when starting or
  restoring a managed run.
  """
  require_digest(runtime_build_digest, "/runtime_build_digest")
  if execution_config_digest is not None:
    require_digest(execution_config_digest, "/execution_config_digest")
  packages = {}
  for name, component in components.items():
    position = pointer("/components", name)
    if not isinstance(component.version, str) or not component.version.strip():
      raise ContractError(pointer(position, "version"), "Expected an installed package version.")
    packages[name] = {
        "version": component.version,
        "build_digest": require_digest(component.build_digest, pointer(position, "build_digest")),
        "installed_digest": _installed_digest(Path(component.path)),
    }
  material = {
      "fingerprint_version": 1,
      "python": platform.python_implementation(),
      "python_version": platform.python_version(),
      "cache_tag": sys.implementation.cache_tag,
      "abi": sysconfig.get_config_var("SOABI"),
      "os": platform.system(),
      "architecture": platform.machine(),
      "lightflow_version": __version__,
      "runtime_build_digest": runtime_build_digest,
      "runtime_installed_digest": _installed_digest(Path(__file__).resolve().parents[2]),
      "execution_config_digest": execution_config_digest,
      "components": packages,
  }
  return content_digest(material)
