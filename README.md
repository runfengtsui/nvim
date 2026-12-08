# Neovim 配置
## 依赖
### 环境/基础工具

- Neovim >= 0.12: 使用内置 `vim.pack` 管理插件。
- Rust 工具链 (`cargo`/`rustc`): 构建 blink.cmp 的 Rust 模糊匹配器。
- `node` + `npm`: 安装和运行 `pyright` 的前提。
- `fish`（可选）: 优先作为终端 shell，找不到时回退到 `bash`。

### 编辑增强工具

- `tree-sitter-cli`: 编译 treesitter 解析器。
- `ripgrep`: Telescope.nvim 的 `live_grep` 使用。
- `yazi`: 文件管理器，由 yazi.nvim 调用。

### LaTeX 相关

- TeX 发行版（`latexmk` + `xelatex`）: vimtex 的默认编译器与 LaTeX 引擎。
- `nvr`（neovim-remote）: vimtex 的 SyncTeX 正反向搜索。
- PDF 阅读器: Windows 使用 `SumatraPDF`, Linux 使用 `zathura`。

## 安装
### 基础环境

- Rust: `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh`（Windows 可先 `scoop install rustup`）。

### LSP

1. `lua-language-server`:
    - Linux: `python3 scripts/lua-language-server.py --install`
    - Windows: `scoop install lua-language-server`
2. `marksman`:
    - Linux: `python3 scripts/marksman.py --install`
    - Windows: `scoop install marksman`
3. `clangd`:
    - Ubuntu/Debian: `apt install clangd`
    - Windows: `scoop install clangd`
4. `pyright`: `npm install -g pyright`
5. `julials`: 在指定环境 `~/.julia/environments/nvim-lspconfig` 中使用包管理器安装 `LanguageServer.jl`、`SymbolServer.jl` 和 `StaticLint.jl`:
```bash
julia --project=~/.julia/environments/nvim-lspconfig -e 'using Pkg; \
  Pkg.add("LanguageServer"); Pkg.add("SymbolServer"); Pkg.add("StaticLint")'
```
更新仍需在这个包环境中使用 `Pkg.update()` 命令。

### 编辑增强工具

1. `tree-sitter-cli`:
    - Linux: `python3 scripts/tree-sitter.py --install`
    - Windows: `scoop install tree-sitter`
2. `ripgrep`:
    - Ubuntu/Debian: `apt install ripgrep`
    - Windows: `scoop install ripgrep`
3. `yazi`: Windows `scoop install yazi`; Linux 参考 [官方安装说明](https://yazi-rs.github.io/docs/installation)。

### LaTeX

1. TeX 发行版:
    - Ubuntu/Debian: `apt install texlive-xetex latexmk`
    - Windows: 安装 MiKTeX 或 TeX Live, 并安装 SumatraPDF。
2. `nvr`: `python3 -m pip install --user neovim-remote`
3. `zathura`（Linux PDF 阅读器）: `apt install zathura zathura-pdf-mupdf`

## TODO

* 如何检测当前环境, 设置代码段在特定的环境中触发
