# Promaga：项目台账的界面设计

## 问题和参考

`3bf91c9` 已统一样式，但实拍还显示一个问题：项目大标题、页面内容、字段和记录都被同样的浅色圆角卡片包住，项目编号和甲乙方在页头与档案重复，真正需要对照的列却不在同一条线上。这轮先改信息结构，再改样式。Promaga 是查材料、登记条目、绑定字段和出件的本地工具，不是产品宣传页。

三份上游文件均按固定提交只读核对；本轮不运行它们的脚本或钩子，不安装技能或引入运行依赖。

- [UI UX Pro Max · UX 指南（b8120d26）](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/blob/b8120d26abb98dd435d8fdc47f780e44475b357b/src/ui-ux-pro-max/data/ux-guidelines.csv)：保留可预期的工作台导航；检查常规文字对比、可见焦点、原生对话框的关闭/回焦及手机宽度。不沿用前次生成稿的远程字体、教育色和多色主按钮。
- [Impeccable · Operate（71fe3b32）](https://github.com/pbakaus/impeccable/blob/71fe3b32d1ecbef3dd3bc081d559de5b2d584f37/.agents/skills/impeccable/reference/operate.md) 与 [Distill](https://github.com/pbakaus/impeccable/blob/71fe3b32d1ecbef3dd3bc081d559de5b2d584f37/.agents/skills/impeccable/reference/distill.md)：用用户熟悉的标准控件、统一排版和相邻动作降低认读成本。把多层卡片换成标题、留白和有意义的细线；颜色只用来区分主操作、状态和错误。
- [Taste Skill · 产品与 Dashboard 指南（bada7b70）](https://github.com/Leonxlnx/taste-skill/blob/bada7b70eb0c0f0d59ebfeac5c3022d54646b0eb/skills/taste-skill/SKILL.md)：从实际任务开始，标题和结果相邻，把说明或操作放在其影响的内容旁。没有需要展示的图片、数字指标和营销故事，所以不添加装饰、栏目序号、反复的眉题或口号；用同一份合成资料在浏览器比对整体和细部。

## 五个视图的取舍

| 视图 | 信息组织 |
| --- | --- |
| 基础信息 | 用区分标签和值的档案清单；编号、状态和甲乙方不在多个面板反复展示。备注单独排，保留自定义字段的编辑入口。 |
| 设备与服务 | 用连续台账看名称、类型、规格、数量、单价，数值适当对齐；编辑/移除跟着它们影响的行。 |
| 项目材料 | 同页筛选、分类和下载；文件名不缩成不明的图标，材料内容仍不在应用里执行或预览。 |
| 模板与绑定 | 可一次选择多份模板，逐一显示结果；一行对应一个标记，原有类型不变。 |
| 直出与归档 | 只生成当前显式选择的一份模板并立即提供独立下载；档案筛选、下载凭据和校验摘要原样保留。 |

总是把正文和实用控件放在装饰之前。可用宽度不足时让导航换行、行内详情重排，不靠缩小正文把桌面版塞进手机。主按钮不与危险操作共用表现；实际色对示例：主按钮白字 7.56:1，次级文字/纸面 6.97:1，焦点环/页面 7.18:1，输入边界/白底 4.19:1。它们不等同于全面的无障碍认证。API、SQLite 数据、文件名、模板版本、文档内容、授权和归档规则不在本轮改动范围。

桌面不再给整个工作台设置固定最大宽度；项目栏在视口左侧，窄屏仍可从 Ant Drawer 切换项目。旧待办不再从前端加载，历史 SQLite 数据与接口保留。

## 真实组件迁移

以 [Ant Design Vue 4.2.6](https://github.com/vueComponent/ant-design-vue/releases/tag/4.2.6) 和 [Vue 3.5.47](https://github.com/vuejs/core/releases/tag/v3.5.47) 实现原有五页，保留上述纸面台账结构，而不套入组件库演示布局。

| 组件 | 实际使用 |
| --- | --- |
| [Table](https://github.com/vueComponent/ant-design-vue/blob/4.2.6/components/table/index.en-US.md) | 设备服务、项目材料、成品归档；窄屏将低优先列的**值**呈现在行内，不移除业务信息或操作。 |
| [Form](https://github.com/vueComponent/ant-design-vue/blob/4.2.6/components/form/index.en-US.md)、Input、InputNumber、Select | 项目编辑、设备、过滤、字段绑定和生成表单；文件选择继续用真正的文件控件。 |
| [Modal](https://github.com/vueComponent/ant-design-vue/blob/4.2.6/components/modal/index.en-US.md) | 新增/编辑、材料模板上传及移除确认；阻止编辑时误点遮罩触发关闭，取消和提交后回到可操作位置。 |
| [Empty](https://github.com/vueComponent/ant-design-vue/blob/4.2.6/components/empty/index.en-US.md)、[Alert](https://github.com/vueComponent/ant-design-vue/blob/4.2.6/components/alert/index.en-US.md)、Button | 清楚区分无记录、读取失败和操作结果；标明行内操作及危险确认。 |

保留语义页签的键盘顺序，未引入远端字体、CDN、外部 UI 数据或 Node 服务。除客户端资产静态托管，SQLite 数据、API、业务规则、模板版本、办公室文档内容、逐次签名授权和归档未变。初次进入台账或 Office 分支才加载对应的本地组件资源。模板较长时每页只挂载 12 个标记，整份草稿不丢；保存跨页生效，出错时跳到首错所在页。

## 可复测验收

```sh
python -m unittest discover -s tests -v
(cd web && npm ci --ignore-scripts --no-audit --no-fund && npm run build && node check-build.mjs)
(cd web && npm exec -- playwright install chromium)
node scripts/verify_workbench_ui.cjs
node scripts/bench_template_binding.cjs
```

Chromium 回归从本地 HTTP 启动真实 bundle，阻止外部请求，核对三种宽度、键盘回焦、三张业务表、表单与重试、实际 DOCX/XLSX 两格式生成及旧成品校验。浏览器模拟窄屏不替代手机真机、屏幕阅读器、Safari 或 Microsoft Office/WPS 的验收。

### 前端成本

对照 `b64fe32` 原生界面，同一台 Linux/Chromium 160、本机 HTTP、同一份合成 SQLite，每臂新浏览器上下文、每轮按 A→B→B→A 共 12 次。基础页两份 JS/CSS 实际响应体从 48,555 字节到约 183,000 字节（新版 gzip）；两轮从导航到项目标题可见、字体就绪和两个帧的中位数，旧版为约 110–115 ms，新版约 202–204 ms。该指标描述特定的合成短测，不等于生产延迟或文档生成速度。总 bundle 约 842 KiB 原始、266 KiB gzip；超过此前原生实现，换取真正的 Ant 组件。体积和绑定结构有自动化门槛，时间报告不设固定值。
