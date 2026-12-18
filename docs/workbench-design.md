# Promaga：项目台账的界面设计

## 问题和参考

`3bf91c9` 已统一样式，但实拍还显示一个问题：项目大标题、页面内容、字段和记录都被同样的浅色圆角卡片包住，项目编号和甲乙方在页头与档案重复，真正需要对照的列却不在同一条线上。这轮先改信息结构，再改样式。Promaga 是查材料、登记条目、绑定字段和出件的本地工具，不是产品宣传页。

三份上游文件均按固定提交只读核对；本轮不运行它们的脚本或钩子，不安装技能或引入运行依赖。

- [UI UX Pro Max · UX 指南（b8120d26）](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/blob/b8120d26abb98dd435d8fdc47f780e44475b357b/src/ui-ux-pro-max/data/ux-guidelines.csv)：保留可预期的工作台导航；检查常规文字对比、可见焦点、原生对话框的关闭/回焦及手机宽度。不沿用前次生成稿的远程字体、教育色和多色主按钮。
- [Impeccable · Operate（71fe3b32）](https://github.com/pbakaus/impeccable/blob/71fe3b32d1ecbef3dd3bc081d559de5b2d584f37/.agents/skills/impeccable/reference/operate.md) 与 [Distill](https://github.com/pbakaus/impeccable/blob/71fe3b32d1ecbef3dd3bc081d559de5b2d584f37/.agents/skills/impeccable/reference/distill.md)：用用户熟悉的标准控件、统一排版和相邻动作降低认读成本。把多层卡片换成标题、留白和有意义的细线；颜色只用来区分主操作、状态和错误。
- [Taste Skill · 产品与 Dashboard 指南（bada7b70）](https://github.com/Leonxlnx/taste-skill/blob/bada7b70eb0c0f0d59ebfeac5c3022d54646b0eb/skills/taste-skill/SKILL.md)：从实际任务开始，标题和结果相邻，把说明或操作放在其影响的内容旁。没有需要展示的图片、数字指标和营销故事，所以不添加装饰、栏目序号、反复的眉题或口号；用同一份合成资料在浏览器比对整体和细部。

## 六个视图的取舍

| 视图 | 信息组织 |
| --- | --- |
| 基础信息 | 用区分标签和值的档案清单；编号、状态和甲乙方不在多个面板反复展示。备注单独排，保留自定义字段的编辑入口。 |
| 设备与服务 | 用连续台账看名称、类型、规格、数量、单价，数值适当对齐；编辑/移除跟着它们影响的行。 |
| 待办 | 让待办主题、办理方、截止日期与状态可按列查找。逾期等状态有明确文字；筛选和改状态仍使用原入口。 |
| 项目材料 | 同页筛选、分类和下载；文件名不缩成不明的图标，材料内容仍不在应用里执行或预览。 |
| 模板与绑定 | 一行对应一个标记；位置、方式和实际来源靠在一起。沿用项目字段、按序号取明细、固定文字、留空和图片签名规则。 |
| 直出与归档 | 先生成，再查档案；生成区域明确单次图片授权，清单提供下载和原始凭据，并保留校验摘要。 |

总是把正文和实用控件放在装饰之前。可用宽度不足时让导航换行、行内详情重排，不靠缩小正文把桌面版塞进手机。主按钮不与危险操作共用表现；实际色对示例：主按钮白字 7.56:1，次级文字/纸面 6.97:1，焦点环/页面 7.18:1，输入边界/白底 4.19:1。它们不等同于全面的无障碍认证。API、SQLite 数据、文件名、模板版本、文档内容、授权和归档规则不在本轮改动范围。

## 可复测验收

```sh
python -m unittest discover -s tests -v
# Chromium 和 Playwright 仅用于开发验收，不是 Promaga 的依赖；
# 测试工具首次下载完成后，从本机端口运行，浏览器拒绝外部请求。
npm install --no-save --no-package-lock playwright@1.66.0
npx playwright install chromium
node scripts/verify_workbench_ui.cjs
MAX_BINDING_OPTIONS=1000 node scripts/bench_template_binding.cjs
```

浏览器回归覆盖 1440、390、320 px，语义表头和关键行内动作，弹窗、键盘、焦点、空/加载/失败和重试；以生成的合成 Word/Excel 和合成 PNG 验证授权、留空和旧归档字节不变。绑定基准继续使用结构上限，不把不同机器的耗时写成门槛。浏览器回归不替代屏幕阅读器、手机真机或 Microsoft Office/WPS 排版验收。
