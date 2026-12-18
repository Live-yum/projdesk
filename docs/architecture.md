# 选型与兼容性说明

项目所需的是维护一份台账、识别自有 Office 母版字段、完全离线产出静态成品。跨文件 OLE/外部工作簿引用把历史成品绑定到移动的路径和数据，不作为主流程。保留调研中的三条做法：规范数据源、只读母版、独立成品版本。

## 为什么没有选 NocoBase 3

- 核查时 NocoBase 3 的 [2026-12-17.2](https://github.com/nocobase/nocobase/releases/tag/nocobase-v3-beta%2F2026-12-17.2) 为预发布。它支持 SQLite 和 Docker 自托管，但这只解决应用底座。
- [模板打印文档](https://docs.nocobase.com/core/using-plugins/automation/template-print/) 明确说明该扩展是 Agent Skills；官方 npm 包 `@nocobase/app-plugin-template-print@0.0.2-beta.4` 的归档与公开 integrity 一致，内容只有说明、指南与包元数据，没有渲染运行时、可视模板管理或通用上传接口。文档的 DOCX 发票示例是固定示例，不是生产可用的双格式套打。未安装、部署或启动 NocoBase 实例。
- [旧版 no-code 插件](https://nocode.docs.nocobase.com/plugins/) 的办公模板打印是另一套模块，其授权与 Core 不应混用。[NocoBase 许可条款](https://www.nocobase.com/license/) 另有产品说明。该结论不是对商业授权的法律意见。

## 实现范围

单一 Python 进程服务本地构建的 Vue 3 / Ant Design Vue 中文界面和 JSON。Node 仅在构建机上使用；浏览器不加载 CDN，SQLite 管项目、材料、模板及独立输出，二进制和元数据在同一数据库事务内提交。外部书签和输入字段都不当代码执行；Office 包验证后只编辑 [OOXML](https://ecma-international.org/publications-and-standards/standards/ecma-376/) 所需的 XML 部件及签名媒体关系。正则仅匹配字面 `{{字段}}`，写入作为文本或数值，不把用户输入升级为工作表公式。模板内原有普通公式保持不变。

验证分为：格式/边界单测、保存到下载的实际 loopback API、可重开的第三方合成文件读回、浏览器工作流与跨平台/容器 CI。LibreOffice、Microsoft Office、WPS 的分页与布局不是同一契约；复杂真实原件需要由用户用自己的软件确认。运行时不联系 Office、NocoBase 或任何外部渲染服务。

前端由锁文件构建，Python 只按受限路径提供带内容指纹的 JS/CSS；预压缩和原始文件成对交付。页面给 Ant Design Vue 的组件样式使用每个响应独立的 nonce。Ant 4.2.6 与图标包并非所有样式注入都会继承 ConfigProvider 的 nonce，因此构建仅给固定版本的样式创建点补上该值，找不到匹配点会构建失败；不改全局 DOM API，也不开放内联脚本、动态求值或外部连接。API、数据库、模板处理与成品仍是此前的 Python 路径。
