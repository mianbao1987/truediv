# TrueDiv 国服结算工具

Windows 用户可直接使用[国服桌面测试版](cn-desktop.md)。以下说明适用于离线复盘 CLI。

这是基于 [TrueDiv 1.1.18](https://github.com/NatanB4/truediv/tree/v1.1.18) 开发的命令行预览版。它按国服快照重算每张图的通货估值和成本，分别报告图内、整场的估算净时薪。支持直接读取 TrueDiv 已结束的场次，或导入成对的背包截图和数量表。

原版桌面客户端、悬浮窗和安装包仍使用原版逻辑。此版本尚未在 Windows 国服与手柄界面上验证自动读图。使用者需要已有记录，或提供进出地图的背包数据。

## 快速开始

在仓库根目录运行。下面以 Windows PowerShell 和 Python 3.12 为例。示例的掉落、时间和成本都是虚构输入。把个人文件放到 Git 已忽略的 `cn-local` 目录里。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m truediv.cn refresh cn-local/prices.json
.\.venv\Scripts\python.exe -m truediv.cn report cn-local/prices.json examples/cn-session.json
```

macOS 或 Linux 可使用 `python3.12 -m venv .venv` 和 `.venv/bin/python`。示例赛季为 `conquerors_of_wraeclast`，若已换季请将配置中的 `season` 改为本次刷新显示的标识。

### 从现有 TrueDiv 场次重算

先结束场次。将 [成本示例](../examples/cn-strategy.json) 复制到本地，填入实际赛季与该批地图的成本。下一条命令中的数据库路径需要换成自己的 TrueDiv 数据库路径，建议在客户端关闭后使用一致的备份副本。

```powershell
Copy-Item examples/cn-strategy.json cn-local/strategy.json
.\.venv\Scripts\python.exe -m truediv.cn history cn-local/prices.json "C:\path\to\runs.db" cn-local/strategy.json
```

默认使用最近结束的一场。可追加 `--session-id 7` 指定场次。数据库以只读模式打开，不迁移数据库。工具只使用每张图已合并的数量、排除名单、时长和进入次数，忽略原来的单价与策略成本。同图重进只扣一次成本。没有关闭、缺读、过期基线、未确认的估计堆叠或赛季不匹配的记录会阻止本次结算。此入口假定整场沿用同一套成本。切换策略时请分场或使用下面的逐图文件。

### 从背包截图或数量表结算

把 [两图示例](../examples/cn-session.json) 复制到 `cn-local/session.json`。整场 `seconds` 包含回城、清包和选图，每张图的 `seconds` 只计图内。每次进入对应一组 `before` 和 `after`，同图中途回城再进就把第二组追加到原图的 `trips`。

```json
{
  "season": "conquerors_of_wraeclast",
  "seconds": 300,
  "costs": [
    {"kind":"manual","label":"地图和洗图","price":10,"unit":"ex"},
    {"kind":"tablet","label":"石板","price":50,"uses":5,"unit":"ex"}
  ],
  "maps": [
    {"name":"第一张图","seconds":250,"trips":[
      {"before":"进图前.png","after":"回城后.png"}
    ]}
  ]
}
```

```powershell
.\.venv\Scripts\python.exe -m truediv.cn report cn-local/prices.json cn-local/session.json
```

- 将 PNG 文件和记录文件放在同一个目录里。仅提供裁剪到完整 12×5 格子的背包图，建议原始大小 630×262 像素。截图要在存仓前完成，避免光标、悬浮信息和搜索高亮。识别器只覆盖基础目录中的物品。提示复核时，可以直接把图片名替换成核实后的整个背包数量表，如 `{"exalted":8,"breach-splinter":16}`。
- 数量表使用 [本地目录](../data/cache/catalog.json) 的物品 ID。空背包填 `{}`。每次仅计同一种物品的正增量，图内花掉、存仓或交易会影响结果。无法推断具体拾取时刻及属于哪个裂隙。
- `manual` 为每图成本。`tablet` 按单块价格乘 `quantity` 再除以 `uses` 分摊。单位为 `ex` 或 `div`。地图可单独指定 `costs` 覆盖整场默认值，明确零成本填 `[]`。
- 报表只累计已估物品，缺价保留数量并列入「待估ID」。不足一分钟的时薪显示为 null。市场中间价与实际成交价可能不同。

## 数据来源与隐私

仅主动运行 `refresh` 时请求 [POE 国服通货数据库](https://poecurrency.top/) 的[公开接口](https://poecurrency.top/api.html)，分别查询赛季和二代汇总行情。请遵守网站的个人非商业使用范围。网站约每小时更新一次，建议为不同批次保留不同文件名。刷新成功后同名价格快照会被替换。设置 `TRUEDIV_PRICE_FEED_URL=off` 会禁止刷新。

估值取双向首档中点。导入时排除错误标记、重复英文名、单边空价、超过六小时、未来时间或最高价大于最低价 1.5 倍的报价。以神圣石兑崇高石换算，直接以 D 计价的物品保留原单位。历史报告始终按指定的快照重算，不混入国际服价格。价格文件、图片和数据库应留在本机。

`report` 与 `history` 不联网。工具不要求登录、账号 Cookie、按键模拟或进程访问。新增测试可运行 `python -m pytest tests/test_cn.py`。
