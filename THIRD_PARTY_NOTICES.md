# 第三方许可

`slide-editor/` 中的幻灯片编辑器源自 [PPTist](https://github.com/pipipi-pikachu/PPTist)，基线提交为 `f3b57809f553d80782357639e292a475fe71a9ca`。PPTist 与编辑器修改按 GNU Affero General Public License v3 提供。上游许可和修改说明见 [编辑器许可](slide-editor/LICENSE)与[来源说明](slide-editor/UPSTREAM.md)。

公开源码见 [SamKuler/research-workbench](https://github.com/SamKuler/research-workbench)，运行中的工作台另提供 [对应版本源码下载](/source/workbench-source.tar.gz)，其中包含工作台和编辑器源码、构建配置及依赖锁文件。JavaScript 与 Python 依赖按各自的上游许可提供，具体版本可从各组件的锁文件查询。

## Reka UI

主站的选择菜单、折叠面板与弹层使用 [Reka UI](https://reka-ui.com/)。其 MIT 许可如下：

```text
MIT License

Copyright (c) 2023 UnoVue <https://github.com/unovue>

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## PptxGenJS

演示稿导出使用 MIT 许可的 [PptxGenJS](https://github.com/gitbrent/PptxGenJS)。`slide-editor/patches/pptxgenjs+3.12.0.patch` 修正图表内嵌工作簿将数值 0 写为空单元格的问题，安装时由 patch-package 应用。
