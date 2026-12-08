#!/usr/bin/env python
"""Install or update the tree-sitter CLI in ~/.local without sudo."""

from installer import AppSpec, GitHubInstaller, SEMVER_PATTERN


SPEC = AppSpec(
    name="tree-sitter",
    repo="tree-sitter/tree-sitter",
    description="安装或更新 tree-sitter CLI 到 ~/.local。",
    version_pattern=SEMVER_PATTERN,
    version_example="0.27.2",
    version_help="安装指定版本（如 0.27.2），仅与 --install 一起使用",
    asset_name=lambda version, arch: (
        f"tree-sitter-cli-linux-{arch}.zip"
    ),
    install_mode="directory",
    archive="zip",
    entry="bin/tree-sitter",
    tag_prefix="v",
    display_version="v{version}",
    platform_label=lambda arch: f"linux-{arch}",
    distro_package="tree-sitter-cli",
    cargo_package="tree-sitter-cli",
    legacy_hint=(
        "若为旧脚本安装: sudo rm -rf /opt/tree-sitter "
        "/usr/local/bin/tree-sitter"
    ),
)


if __name__ == "__main__":
    raise SystemExit(GitHubInstaller(SPEC).run())
