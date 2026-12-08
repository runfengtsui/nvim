"""Shared helpers for installing user-level tools into ~/.local.

This module is imported by the per-application entry scripts and is not a
command line program by itself.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Literal, Optional
from urllib import request
from urllib.parse import unquote, urlsplit

LOCAL = Path.home() / ".local"
LOCAL_OPT = LOCAL / "opt"
LOCAL_BIN = LOCAL / "bin"

SEMVER_PATTERN = r"^v?(\d+(?:\.\d+){1,3})$"
DATE_PATTERN = r"^v?(\d{4}-\d{2}-\d{2})$"

# Set GITHUB_PROXY to an empty string to download directly from GitHub.
GITHUB_PROXY = os.environ.get("GITHUB_PROXY", "https://gh-proxy.com/").strip()
if GITHUB_PROXY and not GITHUB_PROXY.endswith("/"):
    GITHUB_PROXY += "/"


def get_arch() -> str:
    """Return the architecture name used by the supported release assets."""
    if not sys.platform.startswith("linux"):
        raise RuntimeError("当前脚本仅支持 Linux。")

    machine = os.uname().machine.lower()
    arch = {
        "x86_64": "x64",
        "amd64": "x64",
        "aarch64": "arm64",
        "arm64": "arm64",
    }.get(machine)
    if arch is None:
        raise RuntimeError(
            f"不支持的 CPU 架构: {machine}（仅支持 x86_64/aarch64）"
        )
    return arch


def accelerated_url(url: str) -> str:
    """Return the gh-proxy URL when a GitHub URL is given."""
    if GITHUB_PROXY and (
        url.startswith("https://github.com/")
        or url.startswith("https://api.github.com/")
    ):
        return f"{GITHUB_PROXY}{url}"
    return url


class _ProgressReporter:
    """Throttled progress display for `urlretrieve`.

    The callback is invoked once per data block.  Only report when the
    percentage (or the downloaded size for unknown totals) changes enough
    to keep redirected logs readable.
    """

    def __init__(self, step: float = 1.0) -> None:
        self.step = step
        self.last = -1.0

    def __call__(
        self, block_num: int, block_size: int, total_size: int
    ) -> None:
        downloaded = block_num * block_size
        if total_size > 0:
            progress = min(100.0, downloaded * 100.0 / total_size)
            if progress < 100.0 and progress - self.last < self.step:
                return
            self.last = progress
            message = f"下载进度: {progress:6.2f}%"
        else:
            downloaded_mb = downloaded / (1024 * 1024)
            if downloaded_mb - self.last < self.step:
                return
            self.last = downloaded_mb
            message = f"已下载: {downloaded_mb:.1f} MiB"

        sys.stdout.write(f"\r{message}")
        sys.stdout.flush()


def download(
    url: str,
    directory: Path,
    filename: Optional[str] = None,
) -> Path:
    """Download `url` into `directory` and return the resulting path."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)

    if filename is None:
        filename = unquote(PurePosixPath(urlsplit(url).path).name)
    if not filename:
        raise RuntimeError(f"无法从 URL 推断文件名: {url}")

    destination = directory / filename
    print(f"下载: {url}", flush=True)
    try:
        request.urlretrieve(url, destination, _ProgressReporter())
    finally:
        sys.stdout.write("\n")
        sys.stdout.flush()
    print(f"下载完成: {destination}")
    return destination


def remove_path(path: Path) -> None:
    """Remove a file, symlink, or directory if it exists."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _fetch_json(url: str, user_agent: str, timeout: int = 15) -> object:
    """Fetch and decode a JSON document."""
    req = request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "application/vnd.github+json",
        },
    )
    with request.urlopen(req, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return json.loads(response.read().decode(charset))


@dataclass(frozen=True)
class Release:
    """A resolved GitHub release asset."""

    version: str
    asset: str
    url: str
    latest: bool = False


@dataclass(frozen=True)
class AppSpec:
    """Application-specific configuration for :class:`GitHubInstaller`."""

    name: str
    repo: str
    description: str
    version_pattern: str
    version_help: str
    version_example: str
    asset_name: Callable[[str, str], str]
    install_mode: Literal["directory", "binary"]
    archive: Optional[Literal["tar.gz", "zip"]] = None
    entry: str = ""
    tag_prefix: str = ""
    display_version: str = "{version}"
    platform_label: Optional[Callable[[str], Optional[str]]] = None
    distro_package: Optional[str] = None
    cargo_package: Optional[str] = None
    legacy_hint: Optional[str] = None
    install_root: Path = LOCAL_OPT
    bin_root: Path = LOCAL_BIN

    def __post_init__(self) -> None:
        if self.install_mode == "directory":
            if self.archive is None:
                raise ValueError("目录安装必须指定 archive")
            if not self.entry:
                object.__setattr__(self, "entry", f"bin/{self.name}")
        elif self.install_mode == "binary":
            if self.archive is not None:
                raise ValueError("单文件安装不能指定 archive")
        else:
            raise ValueError(f"未知的安装模式: {self.install_mode}")


class GitHubInstaller:
    """Install GitHub release assets with staged validation and rollback."""

    def __init__(self, spec: AppSpec) -> None:
        self.spec = spec
        self.version_pattern = re.compile(spec.version_pattern)
        self.user_agent = f"{spec.name}-installer"

        self.install_root = spec.install_root
        self.bin_root = spec.bin_root
        self.binary_relpath = spec.entry

        if spec.install_mode == "directory":
            self.install_path: Optional[Path] = (
                spec.install_root / spec.name
            )
            self.link_path: Optional[Path] = spec.bin_root / spec.name
            self.executable_path = self.install_path / spec.entry
        else:
            self.install_path = None
            self.link_path = None
            self.binary_relpath = ""
            self.executable_path = spec.bin_root / spec.name

        staging_root = (
            spec.install_root
            if spec.install_mode == "directory"
            else spec.bin_root
        )
        self.staging_path = staging_root / f".{spec.name}.new"
        self.backup_path = staging_root / f".{spec.name}.old"

    @property
    def link_target(self) -> Path:
        """Return the executable path a managed symlink should point to."""
        if self.install_path is None:
            raise RuntimeError("内部错误: 单文件安装没有符号链接目标")
        return self.install_path / self.binary_relpath

    def _normalize_version(self, value: str) -> str:
        """Validate a release tag/version and remove an optional 'v'."""
        match = self.version_pattern.fullmatch(value.strip())
        if match is None:
            raise RuntimeError(f"无法识别的版本号: {value!r}")
        return match.group(1)

    def _release_for(
        self, version: str, arch: str, latest: bool
    ) -> Release:
        asset = self.spec.asset_name(version, arch)
        url = (
            f"https://github.com/{self.spec.repo}/releases/download/"
            f"{self.spec.tag_prefix}{version}/{asset}"
        )
        return Release(version, asset, url, latest)

    def _latest_release(self, arch: str) -> Release:
        """Query the latest release, with API and page fallbacks."""
        api_url = (
            f"https://api.github.com/repos/{self.spec.repo}/releases/latest"
        )
        errors = []
        seen = set()

        for url in (api_url, accelerated_url(api_url)):
            if url in seen:
                continue
            seen.add(url)
            try:
                data = _fetch_json(url, self.user_agent)
                if not isinstance(data, dict):
                    raise ValueError("响应不是 JSON 对象")
                tag = data.get("tag_name")
                if not tag:
                    raise ValueError("响应中没有 tag_name 字段")
                version = self._normalize_version(tag)
                asset = self.spec.asset_name(version, arch)

                assets = data.get("assets")
                if assets is not None:
                    asset_names = {
                        item.get("name") for item in assets
                    }
                    if asset not in asset_names:
                        raise RuntimeError(f"发布资源中没有 {asset}。")

                return self._release_for(version, arch, latest=True)
            except Exception as exc:
                errors.append(f"{url}: {exc}")

        # Fall back to the release page.  This also works through gh-proxy,
        # which returns the HTML page instead of redirecting to the tag URL.
        page_url = f"https://github.com/{self.spec.repo}/releases/latest"
        for url in (page_url, accelerated_url(page_url)):
            if url in seen:
                continue
            seen.add(url)
            try:
                req = request.Request(
                    url, headers={"User-Agent": self.user_agent}
                )
                with request.urlopen(req, timeout=20) as response:
                    final_url = response.geturl()
                    body = response.read(2_000_000).decode(
                        "utf-8", "ignore"
                    )

                match = re.search(
                    r"/releases/tag/([^/?#\"'<>]+)", final_url
                )
                if match is None:
                    match = re.search(
                        r"/releases/tag/([^/?#\"'<>]+)", body
                    )
                if match is None:
                    raise ValueError("页面中没有 releases/tag 链接")

                version = self._normalize_version(match.group(1))
                return self._release_for(version, arch, latest=True)
            except Exception as exc:
                errors.append(f"{url}: {exc}")

        details = "\n".join(f"  - {item}" for item in errors)
        raise RuntimeError(
            f"无法查询 {self.spec.name} 最新版本。请检查网络，"
            "或使用 --install -v <版本> 指定版本。\n"
            f"{details}"
        )

    def resolve_release(
        self, arch: str, version_arg: Optional[str]
    ) -> Release:
        """Return the requested release, or the latest one."""
        if version_arg:
            version = self._normalize_version(version_arg)
            return self._release_for(version, arch, latest=False)
        return self._latest_release(arch)

    def print_release(self, release: Release, arch: str) -> None:
        """Print the resolved version and its download links."""
        label = "最新版本" if release.latest else "目标版本"
        display = self.spec.display_version.format(version=release.version)
        print(f"{label}: {display}")

        if self.spec.platform_label is not None:
            platform_text = self.spec.platform_label(arch)
            if platform_text:
                print(f"平台: {platform_text}")

        print(f"原始链接: {release.url}")
        proxy_url = accelerated_url(release.url)
        if proxy_url != release.url:
            print(f"加速链接: {proxy_url}")

    def _link_points_to_install(self, link: Path) -> bool:
        """Return True when *link* points at the managed executable."""
        if not link.is_symlink():
            return False
        try:
            return (
                link.resolve(strict=False)
                == self.link_target.resolve(strict=False)
            )
        except (OSError, RuntimeError):
            return False

    def _check_link(self, remove: bool) -> None:
        """Validate the bin symlink, optionally removing a stale one."""
        link_path = self.link_path
        if link_path is None:
            return

        if link_path.is_symlink():
            if not self._link_points_to_install(link_path):
                raise RuntimeError(
                    f"{link_path} 是指向其他位置的符号链接，已停止。"
                )
            if remove:
                link_path.unlink()
                print(f"已清理失效的符号链接: {link_path}")
        elif link_path.exists():
            raise RuntimeError(
                f"{link_path} 已存在且不是符号链接，已停止。"
            )

    def prepare_install(self) -> None:
        """Check that a new user-level install can be created."""
        if self.spec.install_mode == "directory":
            install_path = self.install_path
            if install_path is None:
                raise RuntimeError("内部错误: 目录安装路径未初始化")
            if install_path.is_symlink():
                raise RuntimeError(
                    f"{install_path} 是符号链接，已停止。请手动检查该路径。"
                )
            if install_path.exists():
                raise RuntimeError(
                    f"检测到已有用户级安装: {install_path}\n"
                    "请使用 --update 更新到最新版本。"
                )
            self._check_link(remove=True)
            return

        target = self.executable_path
        if target.is_symlink():
            raise RuntimeError(
                f"{target} 是符号链接，已停止。请手动检查该路径。"
            )
        if target.exists():
            raise RuntimeError(
                f"检测到已有安装: {target}\n"
                "请使用 --update 更新到最新版本。"
            )

    def prepare_update(self) -> None:
        """Check that an existing user-level install can be updated."""
        if self.spec.install_mode == "directory":
            install_path = self.install_path
            if install_path is None:
                raise RuntimeError("内部错误: 目录安装路径未初始化")
            if not install_path.exists():
                raise RuntimeError(
                    f"未检测到用户级安装: {install_path}\n"
                    "请先使用 --install。"
                )
            if install_path.is_symlink():
                raise RuntimeError(
                    f"{install_path} 是符号链接，已停止。请手动检查该路径。"
                )
            self._check_link(remove=False)
            return

        target = self.executable_path
        if target.is_symlink():
            raise RuntimeError(
                f"{target} 是符号链接，已停止。"
                "本脚本只更新普通文件，请手动检查该路径。"
            )
        if target.is_dir():
            raise RuntimeError(
                f"{target} 是目录，已停止。请手动检查该路径。"
            )
        if not target.is_file():
            raise RuntimeError(
                f"未检测到用户级安装: {target}\n"
                "请先使用 --install。"
            )

    def create_link(self) -> None:
        """Create the managed executable symlink."""
        link_path = self.link_path
        if link_path is None:
            return

        self._check_link(remove=True)
        os.symlink(self.link_target, link_path)
        print(f"已创建符号链接: {link_path}")

    def validate_binary(self, binary: Path, version: str) -> str:
        """Run `binary --version` and verify the expected version."""
        try:
            result = subprocess.run(
                [str(binary), "--version"],
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(
                f"无法执行二进制 {binary}: {exc}"
            ) from exc

        output = (result.stdout or result.stderr).strip()
        if result.returncode != 0:
            raise RuntimeError(
                "二进制版本检查失败 "
                f"(退出码 {result.returncode}): {output}"
            )
        if version not in output:
            raise RuntimeError(
                f"二进制版本不匹配: 期望 {version}，"
                f"实际输出 {output!r}"
            )
        return output

    def _extract_archive(self, archive: Path, staging: Path) -> None:
        """Validate and extract a release archive into *staging*."""
        staging.mkdir(parents=True, exist_ok=False)
        try:
            if self.spec.archive == "tar.gz":
                self._extract_tarball(archive, staging)
            elif self.spec.archive == "zip":
                self._extract_zip(archive, staging)
            else:
                raise RuntimeError(
                    f"不支持的压缩包类型: {self.spec.archive}"
                )
        except Exception:
            remove_path(staging)
            raise

    def _extract_tarball(self, archive: Path, staging: Path) -> None:
        """Extract a tar.gz archive after basic safety checks."""
        with tarfile.open(archive, "r:gz") as tar:
            members = tar.getmembers()
            names = {
                PurePosixPath(member.name).as_posix().lstrip("./")
                for member in members
            }
            if self.binary_relpath not in names:
                raise RuntimeError(
                    f"压缩包中缺少 {self.binary_relpath}"
                )

            for member in members:
                member_path = PurePosixPath(member.name)
                if member_path.is_absolute() or ".." in member_path.parts:
                    raise RuntimeError(
                        f"压缩包包含不安全的路径: {member.name}"
                    )

            try:
                tar.extractall(staging, filter="data")
            except TypeError:
                # Python < 3.12 does not support the filter argument.
                tar.extractall(staging)

    def _extract_zip(self, archive: Path, staging: Path) -> None:
        """Extract the single release binary from a zip archive."""
        with zipfile.ZipFile(archive) as zf:
            bad_member = zf.testzip()
            if bad_member is not None:
                raise RuntimeError(f"压缩包已损坏: {bad_member}")

            members = zf.infolist()
            for member in members:
                member_path = PurePosixPath(member.filename)
                if member_path.is_absolute() or ".." in member_path.parts:
                    raise RuntimeError(
                        f"压缩包包含不安全的路径: {member.filename}"
                    )
                mode = member.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise RuntimeError(
                        f"压缩包包含符号链接: {member.filename}"
                    )

            candidates = [
                member
                for member in members
                if not member.is_dir()
                and PurePosixPath(member.filename).name == self.spec.name
            ]
            if len(candidates) != 1:
                raise RuntimeError(
                    "压缩包中应包含唯一的 "
                    f"{self.spec.name} 可执行文件"
                )

            binary = staging / self.binary_relpath
            binary.parent.mkdir(parents=True)
            with zf.open(candidates[0]) as src, binary.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            binary.chmod(0o755)

    def _replace_directory(self, staging: Path) -> None:
        """Replace the installed directory, with rollback on failure."""
        install_path = self.install_path
        if install_path is None:
            raise RuntimeError("内部错误: 目录安装路径未初始化")

        remove_path(self.backup_path)

        if install_path.is_symlink():
            raise RuntimeError(
                f"{install_path} 是符号链接，已停止。请手动检查该路径。"
            )
        self._check_link(remove=True)

        if install_path.exists():
            print(f"删除旧版本: {install_path}")
            install_path.rename(self.backup_path)

        try:
            staging.rename(install_path)
            self.create_link()
        except Exception:
            remove_path(install_path)
            if self.backup_path.exists():
                self.backup_path.rename(install_path)
                try:
                    self.create_link()
                except OSError:
                    pass
            raise

        if self.backup_path.exists():
            try:
                remove_path(self.backup_path)
            except OSError as exc:
                print(
                    f"警告: 无法删除备份 {self.backup_path}: {exc}",
                    file=sys.stderr,
                )

    def _replace_binary(self, staging: Path) -> None:
        """Replace the installed binary, with rollback on failure."""
        target = self.executable_path
        remove_path(self.backup_path)

        if target.is_symlink():
            raise RuntimeError(
                f"{target} 是符号链接，已停止。请手动检查该路径。"
            )
        if target.is_dir():
            raise RuntimeError(
                f"{target} 是目录，已停止。请手动检查该路径。"
            )

        if target.exists():
            print(f"删除旧版本: {target}")
            target.rename(self.backup_path)

        try:
            os.replace(staging, target)
        except Exception:
            if self.backup_path.exists() and not target.exists():
                self.backup_path.rename(target)
            raise

        if self.backup_path.exists():
            try:
                remove_path(self.backup_path)
            except OSError as exc:
                print(
                    f"警告: 无法删除备份 {self.backup_path}: {exc}",
                    file=sys.stderr,
                )

    def install_release(self, release: Release) -> None:
        """Download, validate, and install a release."""
        if self.spec.install_mode == "directory":
            self.install_root.mkdir(parents=True, exist_ok=True)
        self.bin_root.mkdir(parents=True, exist_ok=True)
        remove_path(self.staging_path)

        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                download_url = accelerated_url(release.url)
                downloaded = download(
                    download_url, Path(temp_dir), filename=release.asset
                )

                if self.spec.install_mode == "directory":
                    print(f"解压到暂存目录: {self.staging_path}")
                    self._extract_archive(downloaded, self.staging_path)
                    binary = self.staging_path / self.binary_relpath
                else:
                    shutil.copy2(downloaded, self.staging_path)
                    binary = self.staging_path

                if not binary.is_file():
                    raise RuntimeError(
                        "安装包中缺少可执行文件: "
                        f"{self.binary_relpath or self.spec.name}"
                    )

                if self.spec.install_mode == "directory":
                    binary.chmod(binary.stat().st_mode | 0o111)
                else:
                    binary.chmod(0o755)

                print(f"验证暂存文件: {binary}")
                output = self.validate_binary(binary, release.version)
                print(f"版本检查: {output}")

            if self.spec.install_mode == "directory":
                self._replace_directory(self.staging_path)
            else:
                self._replace_binary(self.staging_path)
        finally:
            if self.staging_path.exists() or self.staging_path.is_symlink():
                try:
                    remove_path(self.staging_path)
                except OSError:
                    pass

    def check_path_shadowing(self) -> None:
        """Warn when another installation wins the PATH lookup."""
        found = shutil.which(self.spec.name)
        if found is None:
            print(
                f"提示: {self.bin_root} 不在 PATH 中，请将其加入 PATH。"
            )
            return

        try:
            found_path = Path(found).resolve(strict=False)
            expected_path = self.executable_path.resolve(strict=False)
        except (OSError, RuntimeError):
            return

        if found_path != expected_path:
            print(
                f"警告: PATH 中优先找到 {found}，"
                f"而不是 {self.executable_path}。",
                file=sys.stderr,
            )

    def warn_system_install(self) -> None:
        """Detect system-level installs and print uninstall hints."""
        candidates = [
            Path("/usr/bin") / self.spec.name,
            Path("/usr/local/bin") / self.spec.name,
            Path("/opt") / self.spec.name,
        ]
        found = [
            path for path in candidates
            if path.exists() or path.is_symlink()
        ]
        if not found:
            return

        print("\n注意: 检测到系统级安装，本脚本不会自动删除:")
        for path in found:
            print(f"  - {path}")

        if self.spec.cargo_package and shutil.which("cargo"):
            print(
                "  如果由 cargo 安装: "
                f"cargo uninstall {self.spec.cargo_package}"
            )

        package = self.spec.distro_package
        if package:
            if shutil.which("pacman"):
                print(
                    f"  如果由 pacman 安装: "
                    f"sudo pacman -Rns {package}"
                )
            elif shutil.which("apt"):
                print(
                    f"  如果由 apt 安装: sudo apt remove {package}"
                )
            elif shutil.which("dnf"):
                print(
                    f"  如果由 dnf 安装: sudo dnf remove {package}"
                )
            else:
                print("  如需卸载，请使用发行版的包管理器。")

        if self.spec.legacy_hint:
            print(f"  {self.spec.legacy_hint}")

    def report_success(self, release: Release) -> None:
        """Print installation summary and verify the installed binary."""
        display = self.spec.display_version.format(version=release.version)
        print(f"\n{self.spec.name} {display} 安装完成。")

        if self.spec.install_mode == "directory":
            print(f"安装目录: {self.install_path}")
            print(f"可执行链接: {self.link_path}")
        else:
            print(f"可执行文件: {self.executable_path}")

        executable = (
            self.link_path
            if self.spec.install_mode == "directory"
            else self.executable_path
        )
        try:
            if executable is None:
                raise RuntimeError("内部错误: 可执行链接未初始化")
            output = self.validate_binary(executable, release.version)
            print(f"版本检查: {output}")
        except RuntimeError as exc:
            print(f"警告: {exc}", file=sys.stderr)

        self.check_path_shadowing()
        self.warn_system_install()

    def _command_check(self, arch: str) -> int:
        release = self.resolve_release(arch, None)
        self.print_release(release, arch)
        return 0

    def _command_install(
        self, arch: str, version_arg: Optional[str]
    ) -> int:
        self.prepare_install()
        release = self.resolve_release(arch, version_arg)
        self.print_release(release, arch)
        self.install_release(release)
        self.report_success(release)
        return 0

    def _command_update(self, arch: str) -> int:
        self.prepare_update()
        release = self.resolve_release(arch, None)
        self.print_release(release, arch)
        self.install_release(release)
        self.report_success(release)
        return 0

    def build_parser(self) -> argparse.ArgumentParser:
        """Build the shared command line parser."""
        script = Path(sys.argv[0]).name
        version_example = self.spec.version_example or "VERSION"
        examples = "\n".join(
            [
                f"  python {script} --install",
                f"  python {script} --install -v {version_example}",
                f"  python {script} --update",
                f"  python {script} --check",
            ]
        )
        parser = argparse.ArgumentParser(
            description=self.spec.description,
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog=f"示例:\n{examples}",
        )

        actions = parser.add_mutually_exclusive_group()
        actions.add_argument(
            "-i",
            "--install",
            action="store_true",
            help="查询并安装最新版；已安装时提示使用 --update",
        )
        actions.add_argument(
            "-u",
            "--update",
            action="store_true",
            help="删除用户级旧版并重新安装最新版",
        )
        actions.add_argument(
            "-c",
            "--check",
            action="store_true",
            help="仅查询最新版本和下载链接，不安装",
        )
        parser.add_argument(
            "-v",
            "--version",
            metavar="VERSION",
            help=self.spec.version_help,
        )
        return parser

    def run(self, argv: Optional[list[str]] = None) -> int:
        """Run the installer command line interface."""
        parser = self.build_parser()
        args = parser.parse_args(argv)

        if not (args.install or args.update or args.check):
            parser.print_help()
            return 0

        if args.version and not args.install:
            parser.error("--version 只能与 --install 一起使用")

        try:
            arch = get_arch()
            if args.check:
                return self._command_check(arch)
            if args.install:
                return self._command_install(arch, args.version)
            return self._command_update(arch)
        except KeyboardInterrupt:
            print("\n已取消。", file=sys.stderr)
            return 130
        except Exception as exc:
            print(f"\n错误: {exc}", file=sys.stderr)
            return 1
