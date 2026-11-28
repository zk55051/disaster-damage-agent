# N09 · xBD 开发集损毁分割实测

## 样本范围

主分析登记 17 个 tier1 开发瓦片，覆盖 Florence 飓风 9 个、Michael 飓风 4 个和 Santa Rosa 山火 4 个。精度测量以两期原图逐像素对齐为前提。[测量协议](37_seg_accuracy_protocol.md)

## 未纳入的瓦片

| 排除项 | 瓦片数 | 与训练数据的关系 |
| --- | ---: | --- |
| tier1 开发候选，划分未知 | 28 | 官方 test 与 hold 的完整成员清单均无匹配，可能属于 xBD train。 |
| tier3 开发候选 | 18 | 均未在官方 test 或 hold 找到，可能属于 tier3 补充训练数据。 |

这 46 个瓦片与 DORA 损毁模型训练数据的关系未知。本轮均予排除，不补录或替换。N08 演示用的 Santa Rosa 00000084 在上述 28 块内；该演示影像的 xBD 划分未知，可能属训练数据。Florence 00000534 在官方 hold 中，属于主分析计划。[归档核对](codex_reports/N09.md)
