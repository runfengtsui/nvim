#!/usr/bin/env python
"""Install or update the Marksman Markdown language server in ~/.local/bin."""

import os
import platform
import subprocess
from pathlib import Path

from installer import AppSpec, DATE_PATTERN, GitHubInstaller


def detect_libc() -> str:
    """Return 'glibc' or 'musl' for selecting the Marksman binary."""
    override = os.environ.get("MARKSMAN_LIBC", "").strip().lower()
    if override:
        if override not in ("glibc", "musl"):
            raise RuntimeError(
                "MARKSMAN_LIBC 只能设置为 glibc 或 musl。"
            )
        return override

    try:
        libc_name, _ = platform.libc_ver()
    except Exception:
        libc_name = ""
    if "musl" in libc_name.lower():
        return "musl"

    for directory in (Path("/lib"), Path("/usr/lib")):
        try:
            if any(directory.glob("ld-musl-*")):
                return "musl"
        except OSError:
            pass

    try:
        result = subprocess.run(
            ["ldd", "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        text = f"{result.stdout}\n{result.stderr}".lower()
        if "musl" in text:
            return "musl"
    except (OSError, subprocess.SubprocessError):
        pass

    return "glibc"


_LIBC = None


def get_libc() -> str:
    """Return the cached libc selection, probing only when needed."""
    global _LIBC
    if _LIBC is None:
        _LIBC = detect_libc()
    return _LIBC


def asset_name(version: str, arch: str) -> str:
    """Return the release asset name for the current platform."""
    suffix = "-musl" if get_libc() == "musl" else ""
    return f"marksman-linux{suffix}-{arch}"


def platform_label(arch: str) -> str:
    """Return the platform description shown by --check."""
    return f"linux-{arch} ({get_libc()})"


SPEC = AppSpec(
    name="marksman",
    repo="artempyanykh/marksman",
    description="安装或更新 marksman 到 ~/.local/bin。",
    version_pattern=DATE_PATTERN,
    version_example="2026-02-08",
    version_help="安装指定版本（YYYY-MM-DD），仅与 --install 一起使用",
    asset_name=asset_name,
    install_mode="binary",
    platform_label=platform_label,
    distro_package="marksman",
    cargo_package="marksman",
    legacy_hint=(
        "若为旧安装: sudo rm -rf /opt/marksman "
        "/usr/local/bin/marksman"
    ),
)


if __name__ == "__main__":
    raise SystemExit(GitHubInstaller(SPEC).run())
