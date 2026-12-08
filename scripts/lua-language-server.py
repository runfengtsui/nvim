#!/usr/bin/env python
"""Install or update lua-language-server in ~/.local without sudo."""

from installer import AppSpec, GitHubInstaller, SEMVER_PATTERN


SPEC = AppSpec(
    name="lua-language-server",
    repo="LuaLS/lua-language-server",
    description="安装或更新 lua-language-server 到 ~/.local。",
    version_pattern=SEMVER_PATTERN,
    version_example="3.19.2",
    version_help="安装指定版本（如 3.19.2），仅与 --install 一起使用",
    asset_name=lambda version, arch: (
        f"lua-language-server-{version}-linux-{arch}.tar.gz"
    ),
    install_mode="directory",
    archive="tar.gz",
    entry="bin/lua-language-server",
    distro_package="lua-language-server",
    legacy_hint=(
        "若为旧脚本安装: sudo rm -rf /opt/lua-language-server "
        "/usr/local/bin/lua-language-server"
    ),
)


if __name__ == "__main__":
    raise SystemExit(GitHubInstaller(SPEC).run())
