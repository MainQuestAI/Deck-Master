# First deck / 第一份方案

This self-contained sample proposes an inventory pilot for the fictional Cloudsprig Tea chain. All names and numbers are invented. Each language has source material and a brief: [English material](en/material.md), [English brief](en/brief.md), [Chinese material](zh/material.md), [Chinese brief](zh/brief.md).

After [installation](../../README.md#install), open Codex at the repository root and type:

> Create an editable Deck Master project in ./first-deck. Use examples/first-run/en/material.md and follow examples/first-run/en/brief.md to write a six-page proposal with speaker notes for each page. I want to open the draft with deck serve ./first-deck. Stop before generating images or building a PPTX.

Run `deck serve ./first-deck` and open the local URL printed in the terminal to read the draft.

## 中文

本样例为虚构连锁店“云芽茶站”提出库存试点方案，材料自包含，所有名称与数字均为虚构。文件包括[中文材料](zh/material.md)、[中文任务说明](zh/brief.md)及对应的[英文材料](en/material.md)与[英文任务说明](en/brief.md)。

[安装](../../README.zh-CN.md#安装)后，在仓库根目录打开 Codex，输入：

> 请用 Deck Master 在 ./first-deck 新建可继续编辑的项目。按 examples/first-run/zh/brief.md 的要求，用 examples/first-run/zh/material.md 写 6 页方案和逐页讲稿。先交付能用 deck serve ./first-deck 打开的可读稿，本轮不生图、不构建 PPTX。

运行 `deck serve ./first-deck`，打开终端打印的本机地址查看草稿。

若本机已有旧版 `deck` 并采用独立 `--prefix` 与 `--skills-root` 隔离安装（见[并存隔离安装说明](../../docs/getting-started.md#side-by-side-isolated-install-coexisting-with-an-older-deck)），请在会话中指向隔离后的四个职责目录，并将上述 `deck` 替换为 `"$DECK_PREFIX/bin/deck"`（如 `"$DECK_PREFIX/bin/deck" serve ./first-deck`），确认新建与重开均使用同一套 2.0 安装。
