# 贵州、湖南灾害场景复现

水城使用 DORA v1.1 的多光谱滑坡模型。华容使用经典同轨雷达变化检测。榕江的结果来自影像目录核查。这里归档 N15 的 24 份、N15b 的 14 份历史 Python 脚本，以及根据阶段实测记录生成 N17 场景体检卡的程序。[N15 报告](../../docs/codex_reports/N15.md) · [N15b 报告](../../docs/codex_reports/N15b.md)

## 从现有回执重画三张卡

从仓库根运行以下命令。程序只使用本机已有的 Pillow、两份数字回执和两张原三联图。使用已安装的微软雅黑字体。Linux 可用 `--regular` 和 `--bold` 指定有中文字形的字体文件，换字体会改变成图字节。

```powershell
& 'D:/anaconda3/envs/codex/python.exe' research/scene_checks/render_cards.py --prep-root ../prep --out ../prep/N17/D
```

输出包括 `shuicheng.png`、`huarong.png`、`rongjiang.png` 和记录数据来源、灯色、指标、像素尺寸与文件 SHA-256 的 `scene_cards.json`。两张遥感图沿用 N15b 叠加图中的方框、圆圈和比例尺。榕江根据距灾害最近的前后两次过境日期绘制时间轴。水城的面积比和云中占比从分子分母计算。华容与榕江的这两个比较项不适用，登记为 null。[灯色规则](../../prompts/codex/N17_trust_check_and_region_confidence.md)

## 输入与身份

每份历史脚本的 SHA-256 和 19 个原始输入清单、数字回执或派生底图的 SHA-256 见归档指纹。清单路径以工作区的 `prep/` 为根，清单内部记录产品 ID、波段、卫星日期、下载来源、逐文件或逐范围的 SHA-256。COG 分块的摘要仅代表实际下载的字节区间。[归档指纹](fingerprints.json)

| 处理分支 | 输入清单与来源 | 关键 SHA-256 |
| --- | --- | --- |
| 水城光学与地形 | N15 的 `B/input_manifest_s2.json`、`B/input_manifest_dem.json`、`B/stack_receipt.json`。Sentinel-2B L1C 2019-07-01、07-31，搭配 Copernicus GLO-30。 | 两期 14 带栈依次为 `4fe5402ce8275a9ba4d5da6f0d77a654e0d5c0f3ebf0539816f0f7ffa07391ab`、`cd0ef15c3b4946f936422be3ef1831622bfec9038d448bd9aa1038d08a05c90b`。 |
| 滑坡模型与正对照 | N15 的 `weight_receipt.json` 和 N15b 的 `B/reference_manifest.json`、`B/input_manifest.json`。DORA v1.1，Landslide4Sense 日本两处的光谱、坡度、高程共六件。 | 多光谱权重 `02c01364b04139a830ee405b2932ce2d25e8c92b91987204bc468bfad1de4f51`；双时相权重 `2ab331d873ff54ff28225fcb05292c6624f4bfb006c070603e69d2199506cd3a`。 |
| 华容、榕江 | N15 的 `aoi.json`、`C/aoi_huarong.json` 和 N15b 的 `C/acquisition.json`、`C/input_manifest.json`、`C/pairing.json`。Microsoft Planetary Computer、ESA CDSE、ASF 目录，华容使用 Sentinel-1A IW VV RTC、GLO-30 与 ESA WorldCover 2021。 | 华容冻结方框 `e7d6fe51c128ef2a363b447b3140eb4d7870ec37b75f4cec9e4a3e9554ff7b2a`；华容最终洪水掩膜 `78609c5439c599122a92d5e9f2fe4acec4d563eec66be5a4205d9ced71ac1f12`。 |
| 三站 GVLM | N15 的 `D/archive.json` 和 `D/input_manifest.json`。作者发布的 v1.1 包、双期高分 RGB，另由独立评测读取相应标签。 | ZIP 字节与 SHA 记在 `archive.json`；各站原图、网格的摘要见 `input_manifest.json`。 |
| 体检卡 | N15b 的 `B/numbers.json`、`C/numbers.json`、`B/shuicheng_triptych.png`、`C/triptych.png`。 | 脚本启动时逐件核对 SHA-256，四项与指纹清单一致。 |

## 历史计算命令

历史脚本按其所在位置推导工作区、读写 `prep/N15` 与 `prep/N15b`，数据盘使用 `D:/dda/n15`。重算时在独立工作区恢复相同布局及 N15 的已有冻结文件、原始采集回执和输入缓存，再把本目录下两个 `scripts/` 分别复制到该工作区的 `prep/N15/scripts/`、`prep/N15b/scripts/`。固定 DORA checkout 位于 `disaster-damage-agent/third_party/DORA`，提交为 `0463254facde24302fa4fef360975f6d1f195eee`。发行清单位于工作区 `DORA/data/manifest.json`。数据盘路径需要对应的独立副本或独立环境；部分脚本会向固定路径写掩膜、报告或验收回执。

以下是在复现实验工作区根运行的主要计算顺序。各框对应一个分支。`$py` 为 `D:/anaconda3/envs/ict/python.exe`。原采集脚本可能联网，模型发行品的获取遵循作者访问条件。N17 制卡仅走上文离线命令。

**N15 水城。** 已有模型权重及两期波段时，沿用冻结 AOI、下载元数据及原始筛选回执。从输入栈重算预测与云重叠时按以下顺序运行。重建原始输入采集使用 `select_shuicheng.py select`、`verify_shuicheng_catalog.py`、`select_shuicheng.py bands`。堆叠脚本可按范围读取地形数据。

```powershell
$py = 'D:/anaconda3/envs/ict/python.exe'
& $py prep/N15/scripts/stack_shuicheng.py
& $py prep/N15/scripts/infer_shuicheng.py cpu
& $py prep/N15/scripts/evaluate_shuicheng.py
& $py prep/N15/scripts/diagnose_shuicheng_cloud.py
```

**N15 水情与 GVLM。** 原洪水窄时窗按 `flood_catalog.py`、`flood_archives.py`、`huarong_catalog.py`、`confirm_archive_gap.py` 查询。GVLM 已有完整归档时运行 `gvlm_download.py` 核字节，再准备两个网格。队列对三站各跑两种尺度，并调独立评分进程。该队列需要独占 GPU。

```powershell
& $py prep/N15/scripts/gvlm_download.py
& $py prep/N15/scripts/gvlm_prepare.py --warp
& $py prep/N15/scripts/gvlm_run_queue.py
```

**N15b 水城。** `fetch_references.py` 是原正对照采集入口。已核对的六件样例位于下列目录。首次运行完成日本正对照和两期尺度判断，生成 `scale_pending.json`；第二次按当时已登记的混合分支复用灾前掩膜，仅重算灾后。

```powershell
$reference = 'D:/dda/n15/n15b/raw/images/landslide4sense'
& $py prep/N15b/scripts/landslide_run.py $reference
& $py prep/N15b/scripts/landslide_run.py $reference resume-post
& $py prep/N15b/scripts/landslide_figures.py
& $py prep/N15b/scripts/independent_b_check.py
```

**N15b 洪水。** `c_catalog.py inventory`、`c_catalog.py nearest` 原先分别获取冻结窗口及榕江前后最近过境的三方目录资料。`c_assets.py` 读取华容影像、DEM 和地类的 COG 范围。已有对应清单、回执及配准格网时，可从分类和独立核验步骤重算。

```powershell
& $py prep/N15b/scripts/c_select.py
& $py prep/N15b/scripts/c_assets.py
& $py prep/N15b/scripts/c_result.py
& $py prep/N15b/scripts/c_audit.py
& $py prep/N15b/scripts/independent_c_check.py
```

归档保留了历史 `acceptance.py`、`merge_notes.py`、`finish_site_report.py` 等管理脚本。它们用于当次文档、回执和特定 Git 状态的写回，日后重画卡片直接使用 `render_cards.py`。人工盲绘比较须有真实勾画和计时输入，原实测中的空值继续按缺测解释。

## 许可与署名

- 数据下载、模型与项目脚本各有不同来源。DORA 源码按 Apache-2.0 引用；两个滑坡权重分别适用发行资料的 NVIDIA Source Code License 和 CC BY-NC-SA 4.0。注明 DORA v1.1、相应模型作者与训练数据。日本样例的再发布许可未由六件影像元数据确认。[源码许可](../../licenses/DORA-Apache-2.0.txt) · [DORA 发行数据卡](https://huggingface.co/datasets/Kingdrone-Junjue/DORA)
- 水城卡注明改编的 Copernicus Sentinel 2019 数据和 Copernicus WorldDEM-30 的完整来源。现场参考点及面积来自 Li Song 等的水城研究。[文献 DOI](https://doi.org/10.1007/s10346-022-01956-x) · [Copernicus DEM 来源和使用义务](https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM)
- 华容卡注明 Sentinel-1 RTC，Catalyst / Microsoft Planetary Computer，CC BY 4.0，以及改编的 Copernicus Sentinel 2024 数据。ESA WorldCover 2021 v200 按 CC BY 4.0 署名，地形同上。榕江卡注明三家公开目录。[RTC 数据集](https://planetarycomputer.microsoft.com/api/stac/v1/collections/sentinel-1-rtc) · [WorldCover 署名](https://esa-worldcover.org/en/data-access)
- GVLM v1.1 限非商业科研，署名 Zhang、Yu、Pun、Shi（2023），感谢 Google Earth 与 ESA。此处归档计算代码，影像、标签及权重保存在仓库以外。[作者说明](https://github.com/zxk688/GVLM) · [论文 DOI](https://doi.org/10.1016/j.isprsjprs.2023.01.018)
