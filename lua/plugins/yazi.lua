vim.pack.add({
  { src = "https://github.com/mikavilpas/yazi.nvim" },
})

local openers = require("yazi.openers")

require("yazi").setup({
  -- 默认在 yazi 中选中文件时用 tabedit 打开，而不是当前窗口的 edit
  open_file_function = openers.open_file_in_tab,
  hooks = {
    -- 多选文件时，每个文件也各开一个 tab，而不是放进 :args
    yazi_opened_multiple_files = function(chosen_files)
      for _, file in ipairs(chosen_files) do
        openers.open_file_in_tab(file)
      end
    end,
  },
  keymaps = {
    show_help = "<f1>",
  },
})

vim.keymap.set({ "n", "v" }, "<leader>e", "<cmd>Yazi<cr>", {
  desc = "Open yazi at the current file",
})
vim.keymap.set("n", "<leader>E", "<cmd>Yazi cwd<cr>", {
  desc = "Open yazi in nvim's working directory",
})
vim.keymap.set("n", "<C-Up>", "<cmd>Yazi toggle<cr>", {
  desc = "Resume the last yazi session",
})
