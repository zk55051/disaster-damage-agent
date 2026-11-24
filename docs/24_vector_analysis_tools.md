# 24 条件矢量结果开发契约

2026-11-24，接续 19/21。新增独立 `vector_analysis_v2`，在 coordinate_v2 的 20 工具上加入 `vec.centroid`、`vec.filter_by_area`、`vec.clip`，显式上限 23。旧契约、13 个运行时 Schema、Observation、实验提示词/预算和登记保持。

新增可选 `vector_result=centroid|filter_by_area|clip` 仅允许 v2，参与契约哈希，并与固定工具名、参数和输出声明配对验证。不能靠任意删减必需输出来接受 null。

- centroid：只接已提交派生矢量；feature_idx 严格整数，允许 -1 或现有索引。空矢量仅接受原版的 centroid_x/y=null 和准确空说明；非空按真实 CRS 验证经纬度或像素坐标，以及实际所选要素与 geometry_type。可选 raster_path 缺省或 null 表示未提供；提供时仍经 S0/SHA/P4，须具有真实 CRS/非奇异 affine。世界矢量允许重投影到参考栅格；像素矢量只能使用相同来源网格。坐标为辅助结果，category=calc，不作为终端损毁统计来源。
- filter_by_area：只接已提交派生矢量；GSD 按来源绑定，像素 frame 无来源则拒绝。原版会优先使用要素 pixel_size_m 属性，故执行前须核属性与来源 GSD 一致，不能仅相信传入参数。Q2 复核筛选阈值、输出几何/属性与 CRS。空输入原版回显原路径：保留 raw，不移动/覆盖原产物，另物化带来源的空产物；公开回显仍指原输入，新的产物从 artifacts 取得。
- clip：两个输入均为已提交派生矢量；P7 核框架，像素网格须相同，世界 CRS 可由原版重投影。分别验证空输入、空 ROI、ROI union 空三个 null 分支，只允许对应实际条件；独立重算裁剪几何、输入/输出计数和属性。null 仅物化显式空产物，回执记来源及物化说明。

所有分支均在原有文件作用域、哈希、mtime、原子提交和 A2 来源检查内执行。FakeBridge 采用固定 DORA analysis.py 完整函数体及 Apache-2.0 出处；本批先用合成 Guard/FakeBridge、固定原生 CPU 与持久化验证，真实 dev/平台影像和工具覆盖另验收。实现及实际结果见后续报告。

已通过43项工具定向（含8项固定原生CPU）、后续配置/证据定向与最终1953项W完整离线/固定DORA CPU回归，Ruff/diff通过。23工具名称齐备覆盖69/239，20工具57/239复算一致；不是业务成功率。命令及边界见[本批报告](codex_reports/N02_minimal_mcp_and_real_local.md)。旧六份契约导出与交接HEAD基线逐字节相同，13核心Schema亦保持。

固定原版filter_by_area在全筛空后，将完整pixel_size_m Series赋给空表会重新产生null geometry要素。当前Q2明确拒绝该无效文件、不签回执，不修改DORA或伪造成功。此分支尚不支持正常业务使用；合法空输入回显与clip的各空分支已经分别通过。余length/perimeter/nearest的表格和双产物、road_centerline_extraction道路依赖继续按19推进。
