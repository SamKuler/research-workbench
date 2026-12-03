# PPTist 来源与许可

幻灯片编辑器源自 [PPTist](https://github.com/pipipi-pikachu/PPTist)，基线提交为 `f3b57809f553d80782357639e292a475fe71a9ca`。

PPTist 及此目录的修改按 [GNU AGPL v3](LICENSE) 提供。此目录提供编辑器对应源代码与构建配置。主要修改包括同源工作台集成、项目只读演示、结果图与文献引用、PPTX 来源备注、窄视口移动编辑、富文本输入同步和外部演示服务移除。内置模板原有的图库图片位以本地图片占位，可在编辑器中替换。

使用 `npm ci` 安装锁定依赖，使用 `npm run build` 生成 `dist/`，部署路径为 `/slide-editor/`。
