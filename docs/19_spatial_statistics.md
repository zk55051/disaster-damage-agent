# 19 空间统计工具与后续分析接入

最新接续见 [20 N02 完成核对](20_n02_status_and_continuation.md)：本批实现已验收，N02整体尚未完成。后续已实施两个坐标工具和三个条件矢量工具，见 [21](21_coordinate_tools.md)、[24](24_vector_analysis_tools.md)；独立 measurement_v2 后续已接入 length/perimeter，E1 余 nearest 和 road_centerline_extraction。详见[原生验证与量测报告](codex_reports/N02_quick_tunnel_and_measurements.md)。Windows 回环及临时 HTTPS 合成接入实测见 [22](22_windows_public_entry.md)。

2026-11-23，W。接续 [18](18_chart_and_public_preparation.md)，本批在独立 spatial_stats_v2 中增加 ras.count_pixels 和 vec.max_polygon，为 18 工具；原 8/15/16 工具样例与默认配置保留。仅使用合成数据、FakeBridge 和未修改的固定 analysis CPU 服务；执行记录见 [报告](codex_reports/N02_spatial_stats_v2.md)。

复用已有私有规划账本复核：18 工具名称齐备覆盖 57/239（23.85%），上一批 16 工具的 47/239 同时复核通过。这是名称覆盖，原始矢量直连等语义限制仍须后续完成，未据此宣称可实际完成 57 题。

W 已执行定向 78 项及完整离线/固定 DORA CPU 回归 1856 项，全部通过；完整回归另有 2 项按标记未选中、103 条警告，未运行 GPU、真实题或外网测试。旧契约、13 个 Schema 和 34 个既有兼容函数保持，详见报告及私有最终检查记录。

## 1. 已实现的契约

|工具|输入与检查|结果与来源|
|---|---|---|
|ras.count_pixels|已提交 raster_mask；classes 明确非空且属于该掩膜类别表，P5 可去重；原始光学影像不当作掩膜|counts、total、classes 必须存在且非 null；合法零保留；category=stat，A2 仍须回溯到成功感知和明确 classes|
|vec.max_polygon|本批仅接受已入账派生 vector；topk 严格 int，P8 enforce 时必须正数；像素 frame 需有来源 GSD，世界 frame 沿原版量测|max_area_m2、topk_polygons、total_polygons 必须存在且非 null；max_pixel_count 可空，不列入必需输出；max_area_m2 显式声明面积角色，A2 仍验证损毁来源|

两份计算函数按固定 analysis.py 的完整函数体复制，保留出处和 Apache-2.0；只移除 MCP 注册装饰器，保留本地同源错误信封。计数工具额外在 FakeBridge 的调用适配层把不存在文件还原成 FileNotFoundError：本地 rasterio 与原版 skimage 的缺文件异常不同，避免 FakeBridge 把同一个原版缺输入分支误报成 stub。没有改变既有 imread 或旧兼容函数。

原版 max_polygon 的 max_pixel_count 对无像元元数据的非空图层可为 null，合法空图层则为 0；不以全面放宽 Q1/null 检查处理。缺失矢量文件会被原版读取 helper 当成空图层，直接原版/兼容测试保留这个行为；网关仍在 S0 核文件存在和原始 SHA，缺失/变更回执文件不能借此变成合法零结果。

## 2. GSD 与派生矢量限制

新 v2 可选参数语义 require_bound_gsd=true，必须同时是 kind=gsd、only_if_frame=pixel。默认 false 时序列化省略，旧契约字节保持；启用值参与新契约哈希。它不改变原版静态必填性：工具仍允许不显式传 GSD，由 P6 从明确的来源影像绑定；若来源不存在，enforce 组返回 E-04，shadow 组只记同一事件并继续原调用。世界 frame 的原版投影量测不强行添加 GSD。

限制的源码依据是 analysis.py L2191–2193：无已有 area_m2 且像素 GSD 缺失时，原版会用几何面积并沿用 max_area_m2 字段名。仅相信字段名称会给像素平方赋予平方米角色。本批不修改 DORA，也不让调用者任意填一个正数替代来源。

vector_in 的 accepts=[vector] 在本批表示仅接受已提交 Artifact；留空继续原有“派生 vector 或 vector_layer 原始输入”规则。新增限制避免将尚未复核的原始 GeoJSON 默认 CRS、面积属性直接纳入新面积来源；原始输入直连的 max_polygon 路径仍待后续明确验证，并未据此剔除候选题或声明业务覆盖完成。即使输入是已入账派生矢量，若仅来自 OSM 缓冲而没有损毁感知，G3 A2 仍拒绝终端答案。

## 3. 剩余九个 analysis 工具的执行顺序

|下一组|固定源码情况|接入前必须解决|
|---|---|---|
|ras.sample_point、vec.pixel_to_world|前者有影像/掩膜与越界 stub；后者无 CRS 时仍返回 unknown 和仿世界数值|明确影像和派生栅格兼容类型；row/col 严格整数及边界；世界坐标必须有真实地理参考，不能凭经纬度字段名建立来源|
|vec.centroid|输出随 CRS 分 latitude/longitude 或 pixel_row/pixel_col；可选参考栅格；合法空返回 null 坐标|条件结果字段、像素网格来源、参考栅格兼容性和空结果的单独验证；不得把任意 null 当成功|
|vec.filter_by_area|必填 GSD；世界 frame 用投影面积；空输入回显原路径|确认属性中的 pixel_size_m 与回执的绑定，输出路径回显不能直接变成新产物；合法空分支保留来源|
|vec.clip|空输入、空 ROI、union 空分别返回 null；普通分支输出新文件|双输入 frame；分别验证空输入，不能沿用“所有输入都空”概括；原始/派生文件与可信输出目录分开|
|vec.length、vec.perimeter|返回 CSV 表；空输入省略表路径；length 对多边形主动报错|表格产物的类型/哈希/下载契约和合法空；像素量测 GSD；几何类型不能由模型标签冒充|
|vec.nearest|CSV 与可选连接线、单侧空、无有效几何；像素/米距离可能 null|两个输入的 frame/尺度一致性、双产物原子提交、各条件输出和真实链接 frame；现有固定 Record 尚无已验收表格路径|
|vec.road_centerline_extraction|依赖骨架化和多个路网 helper；显式 intact/damaged 类别；输出 LineString|先完成道路感知类别契约、原版路网 helper、空路网与地理参考一致性；不把建筑 {1,2,3} 无条件套用|

以上均只读核对固定源码，没有开放九个工具或下载新依赖。先做坐标结果和裁剪条件语义，再处理表格与路网；每个独立开发契约逐参数验证、合成持久化和原版 stdio 验收后才计入已实现工具面。95% 的至少 49 工具目标和全部 239 分母保持，G0、真实 dev、事件与缺件、平台配额和 Q008 仍按原依赖推进。

2026-11-24继续核对剩余表格工具：固定analysis.py L2850–2878、L2895–2920在空输入时省略table_path，而非返回一个可读取CSV；非空表会保留原要素属性并增加id/length_m或perimeter_m。ArtifactKind已有table，缺的是Q2表格验证/条件结果与下载接入，不需要改变13Schema的kind枚举。下一版本应独立声明条件表语义，只在实际核为空时物化明确空表；非空核列、行、有限数值、ID关联、逐几何量测与汇总，不以CSV存在就签成功回执。

nearest的固定实现名为vec_polygon_nearest（L3315–3447）；单侧空和无有效几何分开返回table_path/links_geojson=null，正常输出CSV和连接线两份产物。世界输入会经过_metric_frame投影，连接线构造却显式crs=None（L3424），因此不能简单继承原输入CRS，也不能把这些坐标当像素；需独立核实际量测框架、最近点/稳定平局/排名与两个产物一致性，再设计显式规范化回执或保留严格拒绝。双产物继续共用事务，任一失败均不得部分签回执。本段是下一批源码约束，不计入已实现工具数，没有改DORA或当前23工具契约。

本批长度和周长契约采用独立的 measurement_v2。非空输入分别限于线和面；从已登记的输入几何在固定源码使用的量测坐标系中逐行复算米值，核对 CSV 中全部属性、原行序和总和。表格不携带文件 CRS，feature_count 仍仅用于矢量；来源经 inputs 边追到矢量回执。合法空输入保留原版省略 table_path 的原始返回，只在本地物化带列名的空 CSV 并记录原因。两项使用 stat 类别并沿用原有终端答案来源检查。最近距离双产物另行验收。

## 4. 域名邮箱和云账号补充

用户确认可登录现有阿里云/万网域名控制台，且域名用于邮箱转发。已只读保存公开 MX/TXT 和候选子域查询结果；这不是完整 DNS 区域备份，也不能证明候选名称没有其他类型/通配符记录。后续先查看整区记录及邮箱服务配置，再仅新增独立项目子域；保留 NS、MX、SPF/DKIM/DMARC 以及邮件相关 CNAME/TXT，避免整区迁移。邮箱记录作用依据[阿里云 DNS 说明](https://www.alibabacloud.com/help/en/dns/pubz-add-parsing-record)，精确域名和邮件提供方保留在私有证据。

用户另有腾讯云账号但暂时无法登录；尚未确认已有服务器/GPU、额度、地区或可用状态，不当作可直接部署资源。当前没有变更 DNS、创建云资源、安装或启动隧道，平台原草稿继续保留。
