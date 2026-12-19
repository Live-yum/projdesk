# Promaga · 项目与交付材料工作台

把项目资料集中存一份，再用已有的 Word 或 Excel 母版生成独立交付文件。浏览器界面由 Vue 3 和 Ant Design Vue 构建，后端继续使用 Python 标准库和 SQLite。不依赖 Office、外部数据库或云服务。构建完成后，办公电脑不用安装 Node 或连接互联网。

## 启动

在项目根目录执行以下命令。启动后打开 **http://127.0.0.1:8765**。Compose 默认只向本机发布端口，运行数据保存在命名卷 `promaga-data`。

### 首次启动或更新源码后重建

```sh
docker compose up -d --build
```

首次构建需要联网获取基础镜像和锁定的 npm 包。Node 只负责在构建阶段编译前端，运行镜像只有 Python 服务与本地静态文件。

### 日常启动和停止

已有 `promaga:local` 镜像且源码未更新时，Kiri 和其他 Docker 环境都可以跳过构建。

```sh
docker compose up -d --no-build --wait
docker compose ps
```

状态显示 `healthy` 即可访问。停止服务用 `docker compose down`。**不要加 `--volumes`，否则会删除数据卷。**

### Windows 上使用 Kiri 时构建报错

如果构建在 `load metadata` 或 `could not fetch content descriptor` 处报 `not found`，可在 PowerShell 中执行下面整段命令。它按 Dockerfile 锁定的 SHA256 摘要拉取镜像，再用本地标签构建。替换只在内存中生效，保留原文件。更新源码后若仍遇到相同错误，重新执行这段命令。

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $engine = docker --context default info --format '{{.ID}}'
    if ($LASTEXITCODE -ne 0 -or !$engine) { throw '无法连接 default 引擎' }
    $kiri = docker --context kiri info --format '{{.ID}}'
    if ($LASTEXITCODE -ne 0 -or $engine -ne $kiri) {
        throw '请确认 Kiri 已启动，且 default 和 kiri 指向同一个引擎'
    }

    $df = Get-Content Dockerfile -Raw
    foreach ($m in [regex]::Matches($df, '(?m)^FROM ((\w+):\S+@sha256:([a-f0-9]{64}))')) {
        $ref = $m.Groups[1].Value
        $tag = 'projdesk-base-' + $m.Groups[2].Value + ':' + $m.Groups[3].Value.Substring(0, 12)
        docker --context kiri pull $ref
        if ($LASTEXITCODE) { throw "拉取失败 $ref" }
        docker --context kiri tag $ref $tag
        if ($LASTEXITCODE) { throw "添加标签失败 $tag" }
        $df = $df.Replace($ref, $tag)
    }

    $df | docker --context default buildx build --builder default --load -t promaga:local -f - .
    if ($LASTEXITCODE) { throw '构建失败' }
    docker --context kiri compose up -d --no-build --wait
}
```

### 离线启动

先在联网机完成构建，用 `docker save -o promaga-local.tar promaga:local` / `docker load -i promaga-local.tar` 搬到相同系统架构的离线机，再用 `docker compose up -d --no-build`。

### 直接使用 Python 启动

也可在 Linux、macOS 或 Windows 上使用 **Python 3.12+**，无需安装 PyPI 包。干净源码首次构建前端需 **Node 24**：

```sh
cd web
npm ci --ignore-scripts --no-audit --no-fund
npm run build
cd ..
python -m promaga
```

预构建离线启动：在联网机完成上述构建，将生成的 `promaga/ui_dist`（完整目录）和**同一提交**的 Python 源码复制到离线机。可直接运行 `python -m promaga`，或用 `python -m promaga --ui-dir ./离线前端` 指到可信的本地构建目录。在相同系统与架构上预热 npm 缓存后也可用 `npm ci --offline --ignore-scripts` 重新安装。只分发构建文件，勿带数据库、材料、模板、签名或 npm 缓存。

Windows 若用 Python 启动器：`py -3.12 -m promaga`。可指定 `--data ./work-data` 和 `--port 8766`。默认数据库为 `./data/promaga.sqlite3`。**目前是单机个人工作台，未提供账号和多人权限；不要把端口开放给局域网或公网。** 数据库没有额外加密，请按敏感项目资料管理目录及备份。

## 日常查找和待办

- 左栏按项目名称、编号、订单号、甲乙方或客户搜索，可叠加项目状态。项目、材料和历史成品默认每页 20 项，不要求浏览器一次读完所有记录。
- 项目材料可按文件名/分类搜索并选择归属；历史成品可按文件名/模板及 Word/Excel 过滤。较早的归档仍可翻页下载，成品内容及校验凭据不因筛选改变。
- 在「项目待办」登记资料移交、设备到货、交付或验收，指定归属与截止日期；可完成、重开，并查看逾期或含今天的未来 7 天。按浏览器日历筛选，不发通知、不启用外部服务。

本版继续使用 SQLite。首次打开旧库会在一个事务内建立项目摘要和索引，现有项目、资料、模板及成品不被替换。建议升级前按下文备份；若要退回旧版，使用升级前的备份。见[工作流取舍和性能复测方法](docs/workflow-and-performance.md)。

## 用自己的模板

1. 「新建项目」先选对甲方或对乙方，填写项目名称、甲乙方名称、合同号、订单号、订单金额和订单税率。编号可留空自动生成，日期、旧「项目金额」、备注及自定义字段仍可维护。两种金额相互独立，税率填写 0–100（例如 13 表示 13%），不自动推算含税金额或税额。项目创建后，在「设备与服务」逐项填写可选的明细金额和税率，原数量、单价照常保留；设备可选 PNG 或 JPEG 图片，在本机处理后保存，可在所属条目查看、替换或移除。服务不需要图片，材料下载不受影响。
2. 在 Word 正文、表格、页眉或页脚，或在 Excel **单元格的文本**中给待填位置输入 `{{项目名称}}`、`{{甲方}}`、`{{手写备注}}`、`{{授权签名}}`。先存成 **.docx / .xlsx**；「模板」页可下载两份示例。一个标记不能跨 Word 段落或跨 Excel 单元格。
3. 上传，核对识别到的字段和位置。为每个字段选 **项目字段 / 固定文字 / 手写留白 / 签名图**。可用自定义字段、设备或服务摘要、项数与合计；Excel 原有公式仍由电子表格软件计算。相同标签可在一份模板内出现多次，按同一个值填。还可绑定项目方向、合同号、订单金额、订单税率，或具体设备／服务条目的明细金额与税率。Excel 的税率按百分数原值填入（13% 写成数字 13，不是 0.13），模板不要给该值直接套百分比格式。项目没有录入的旧数据会留空。设备图片不自动套进 Office 文件。
4. 在「直出与归档」的模板表内，点某行「生成」立即生成这一件。也可跨页勾选模板，再点表格上方「生成」逐件处理（每批最多 20 份）。每件成功后可单独点「下载本次生成文件」，不用去归档筛选；明确失败项可单独重试，回执不明须先核对生成记录，不会自动重发。普通和批量生成默认留空签名位置。需要盖入图片时，主动点该行的「带签名生成」，选择 PNG 并确认本次使用已获授权；换图后需重新确认。Excel 的签名标记须独占一个单元格，Word 在标记处内联放图。PNG 是静态图片，不是数字证书签名、代签或法律签名验证。
5. 成品按项目留档，保留文件字节、SHA-256 与模板映射版本。改项目、改映射或重新出件不覆盖旧成品；换母版文件时作为新模板上传。

## 边界与本地备份

- 材料、模板每份最大 **12 MiB**；签名图每张最大 **2 MiB**，一次最多 8 张，支持常见非交错 PNG。资料是下载附件，不在应用内打开执行。Office 母版拒绝宏、外部链接、OLE/ActiveX 和外部数据连接，不办脱网渲染工具无法可靠处理的活跃模板。
- 原格式直出；未参与填充的 Office 包部件不会重新生成。既有版式、图表和公式用合成件验证；内容增长可能改变分页，复杂母版请用自己的 WPS / Microsoft Office 打开验收。本版不执行模板代码，不提供动态插行/分页、PDF 直出、审批流或多人协作。需要逐行绑定时，在「读取项目字段」下选择设备、服务或全部明细，填写 1–200 的条目序号，再选名称、规格、数量等字段。已有 `equipment.1.name`、`service.2.spec` 等绑定无需重设；超出某项目现有明细的序号会留空。也可直接填入全部设备/服务的摘要。无需以不实精度自动转换任何金额大写。
- 本机备份：`python -m promaga --data ./data --backup ./promaga-backup.sqlite3`，不会覆盖已有备份。容器：`docker compose exec -T promaga python3 -m promaga --backup /data/promaga-backup.sqlite3`，再 `docker compose cp promaga:/data/promaga-backup.sqlite3 ./promaga-backup.sqlite3`。备份含附件、设备照片与成品，按项目资料保管。恢复前先停服务，保留现库及关联文件，将备份放到干净的数据目录并命名 `promaga.sqlite3` 后启动。

## 测试与选型

```sh
python -m unittest discover -s tests -v
```

GitHub Actions 在 Linux、Windows、macOS 运行 Python 合成回归，另在 Linux 用 Chromium 测实际 Ant 界面，并构建本地 Docker、核对容器重建后数据保留。所有样例由源码合成，私有资料不入仓库。读 [选型与兼容性说明](docs/architecture.md)。
