# 重点工作流与性能复测

## 为什么先改查找（历史取舍）

曾验证单项目的到期清单。新版界面不加载或显示待办，已有记录及原 API 仍可保留，下面的早期选择仅作历史背景。

- [OpenProject 项目列表](https://www.openproject.org/docs/user-guide/projects/project-lists/) 示范搜索、筛选与排序；其[工作包列表配置](https://www.openproject.org/docs/user-guide/work-packages/work-package-table-configuration/)提供附件文件名筛选。[Trello 看板筛选](https://support.atlassian.com/trello/docs/filtering-for-cards-on-a-board/)则把关键词、状态和标签放在同一个查找入口。Promaga 先服务找项目、找甲乙方材料、找之前发过的 Word/Excel，而不是复制大型项目管理视图。
- [Vikunja 过滤器](https://vikunja.io/help/filters/)的逾期和接下来七天，与资料移交、设备到货和验收最贴合。因此只加入标题、归属、截止日期、完成状态及备注，不引入人员帐号、通知、审批或甘特图。
- 后续可以评估 [Basecamp 项目与清单模板](https://5.basecamp-help.com/article/1094-project-and-list-templates) 的结构复用做法。若实施，复用的是清单结构和默认状态，不复制真实附件、签名或既有成品。上述依据是同类产品的设计和 Promaga 的工作流，不是使用频率统计。

## 实现

SQLite 新建紧凑的项目摘要（不含设备/服务明细、自定义字段和备注），与项目写入同事务更新；旧库一次性回填。按项目更新顺序、状态及资料/归档类型建立适用索引。日常列表使用参数化字面检索和有界分页，展开某项目才读取它的完整台账，列表不读取附件或成品 BLOB。跨标签页的待办编辑/删除使用记录版本，不以旧表单覆盖新结果。对不同页面之间新插入/删除造成的位置变化不提供长时间冻结的翻页快照；同一请求的计数及页面在同一 SQLite 快照内取出。

## 复现比较

以下命令从包含基准脚本的代码树运行。保持机器、负载、版本和系统缓存条件一致。基准生成合成数据，不从真实项目数据库导出；不要传用中的数据库。

```sh
git worktree add --detach ../promaga-baseline 4b3db78
python scripts/bench_workbench.py --source ../promaga-baseline --seed-only /tmp/promaga-v1-fixture.sqlite3
python scripts/bench_workbench.py --source ../promaga-baseline --from-db /tmp/promaga-v1-fixture.sqlite3
python scripts/bench_workbench.py --from-db /tmp/promaga-v1-fixture.sqlite3 --extras
python scripts/bench_workbench.py --from-db /tmp/promaga-v1-fixture.sqlite3 --extras
python scripts/bench_workbench.py --source ../promaga-baseline --from-db /tmp/promaga-v1-fixture.sqlite3
```

每段给 SQLite 合成库做独立副本，走实际 loopback HTTP。列表计时覆盖服务端返回、客户端读完整响应并解码到可取前 20 条。查看 `lookup_first_20_ids_sha256` 核对可见顺序完全一致，`returned_project_count` 与响应字节区分「全量结果」和「分页」。`first_ms` 不是冷磁盘值。CI 不把毫秒数写死，回归锁定列表不读全项目 JSON/文件 BLOB、按页有界、现有资料迁移与旧成品校验一致。

本轮 Linux/Python 3.12/SQLite 3.55、1,200 项目×100 明细、目标项目 150 份材料。A→B→B→A 四段各 30 次，旧首页 P95 251–256 ms（366,107 字节，返回全部 1,200 条），新首页 1.59–2.43 ms（6,154 字节，只返回前 20 条），首 20 条的有序 ID 哈希一致。目标项目详情响应 50,658→29,633 字节，材料可另行翻页。只对这组隔离首屏负载负责；未把减少返回量说成全量提速。本轮没有改 Word/Excel 渲染算法、8 MiB 文件下载路径或生产容量。

## 模板标记较多时的浏览器复测

仅用于开发验收，可选安装 Playwright 和 Chromium；应用部署不需要 Node 或 Playwright。第一次准备测试工具时需要联网。以 120 条合成明细和 36 个已绑定标记反复打开真实「模板与绑定」页：

```sh
(cd web && npm ci --ignore-scripts --no-audit --no-fund && npm run build)
(cd web && npm exec -- playwright install chromium)
node scripts/bench_template_binding.cjs
```

脚本也接受待对照源码目录作为参数：`node scripts/bench_template_binding.cjs ../promaga-listing-baseline`。旧版可额外用 `MAX_BINDING_OPTIONS=1000` 限原生选项数量；真实 Ant 版本直接检查实际组件、字段选项及绑定规模，不锁毫秒数。每次新建临时 SQLite，不读真实资料。现行测量是浏览器点击到可用，另等两个渲染帧，不能直接与过去同步 DOM 回调的毫秒数相比，更不是文档生成时间。

迁移前历史记录（原生下拉）：同机 Chromium 160、1440×900、相同合成数据与已保存字段，按 A→B→B→A 各打开 6 次：原生下拉选项由 52,740 降至 540；同步切入的组内中位数由 1,702–1,759 ms 降至 48–49 ms，等待两个浏览器帧后的组内中位数由 1,777–1,850 ms 降至约 67 ms。另用实际页面验证既有绑定不变、修改到第 200 条以及不存在的序号留空，Word/Excel 均读取同一字段契约。此项不改变 SQLite、模板格式或文档渲染速度。
