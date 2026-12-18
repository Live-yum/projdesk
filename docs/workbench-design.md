# 项目资料台：界面设计决策

## 来源与取舍

以 [UI UX Pro Max 固定版本 b8120d26](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/tree/b8120d26abb98dd435d8fdc47f780e44475b357b) 作设计参考。仅在隔离目录审阅并运行其本地 Python/CSV 检索，输入通用设计词，不提供项目资料、模板或签名：

```sh
python src/ui-ux-pro-max/scripts/search.py \
  "internal operations dashboard project management document library offline desktop client minimalist enterprise" \
  --design-system --persist --output-dir /tmp/workbench-design -p "Project Workbench" -f markdown
python src/ui-ux-pro-max/scripts/search.py \
  "responsive wrapping tabs focus visible native dialog compact forms" --stack html-tailwind -n 5
python src/ui-ux-pro-max/scripts/search.py \
  "keyboard focus visible mobile touch target inline validation dialog empty state" --domain ux -n 8
```

接受了生成结果的平面样式、左侧项目筛选与右侧工作台、稳定标题层级及就近放置主操作。脚本把这次检索归入 LMS；不套用教育配色、琥珀按钮、远程衬线字体、示例数据、营销主视觉或 Tailwind。CSS 用系统字体、单一深青主色和中性背景；红色只用于需要处理的警示、错误和移除行为。应用没有新增构建或运行依赖。

## 六个功能页

| 页面 | 布局与重点 |
| --- | --- |
| 基础信息 | 项目状态和编号建立扫读顺序；档案、金额和备注按统一网格显示，自定义字段独立于项目档案。 |
| 设备与服务 | 相同记录样式显示设备/服务名称、规格和数量；登记是主操作，编辑和移除是次操作。 |
| 待办 | 筛选、记录和分页对齐；逾期仍明确写出，不以颜色代替文字。 |
| 项目材料 | 搜索和归属在同一筛选区；上传、下载、移除各归其位。 |
| 模板与绑定 | 模板管理和标记配置分层；宽屏并排显示标记、绑定和来源，窄屏纵排，不展开更多原生选项。 |
| 直出与归档 | 区分生成表单与生成记录，不改变签名逐次确认、留空及成品校验。 |

统一空状态、加载文字、提交反馈及对话框视觉；窄屏功能栏按宽度回流，无需左右拖动才能看到入口。较长弹窗在中间区域滚动，顶部标题和底部保存/取消仍可见。原生控件、键盘选中与回焦逻辑保留。对准确的 CSS 色对按相对亮度计算：白字/主按钮 6.89:1，次要文字/淡底 6.08:1，选中标签 8.34:1，焦点环/页面 6.33:1，输入边界/白底 3.80:1，错误文字/错误底 6.56:1。上述是代表性色对，不等于完整无障碍认证。

## 验证

运行后端现有测试 `python -m unittest discover -s tests -v`。浏览器回归仅供开发，首次装测试工具与浏览器需要下载依赖；应用自身不需要 Node 或网络。

```sh
npm install --no-save --no-package-lock playwright@1.66.0
npx playwright install chromium
node scripts/verify_workbench_ui.cjs
MAX_BINDING_OPTIONS=1000 node scripts/bench_template_binding.cjs
```

浏览器脚本用新的临时 SQLite 和本机端口，阻断指向外部的请求；覆盖 1440、390、320 px 的实际入口、键盘与回焦、列表加载/空/失败重试、真实 DOCX/XLSX 上传、绑定、生成以及签名与归档行为。性能脚本继续锁定原生选项数量，不把绝对耗时写死。浏览器验证不能替代 Microsoft Office/WPS 排版验收，也不等同于屏幕阅读器或真机测试。
