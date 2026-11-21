# DORA batch1 补丁（只生成，未应用）

固定 DORA `0463254facde24302fa4fef360975f6d1f195eee`。补丁由
`ddagent.dora_bridge.patch_status.generate_batch1_patch` 使用 `difflib.unified_diff`
从原文件字节生成，仅修改 `dora/tools/segmentation/inference.py` 两个函数的
`batch_size: int = 2` 默认值为 `1`；不改变窗口、步长、精度或模型。

按 00 R-2/R-3 先测原版；显存不足时由人决定是否应用。应用后必须重新测掩膜
SHA256；有差异则报告像素差异率。W 的两小时止损窗口包含原版和 batch1 试跑。
T06 的实现、CLI 和测试都不对真正子模块应用补丁。

人在仓库根执行（W PowerShell / L bash 通用，一行一条命令）：

```text
git -C third_party/DORA diff --exit-code
git -C third_party/DORA apply --check ../../patches/dora_batch1.patch
git -C third_party/DORA apply ../../patches/dora_batch1.patch
```

撤销命令会丢弃该文件的本地修改，仅在确认该文件只有本补丁时由人执行：

```text
git -C third_party/DORA checkout -- dora/tools/segmentation/inference.py
```

状态核对：W 用 `D:/anaconda3/envs/ict/python.exe -m ddagent dora patch-status`，
L 用项目环境的 `python -m ddagent dora patch-status`。
状态为 `none` / `batch1` / `unknown`；unknown 不应作为原版或补丁版复现。
精确 SHA256 常量与临时副本应用测试在源码及 `tests/unit/test_patch_status.py`。
状态识别分别固定 Git blob 的 LF 和 Windows autocrlf 的 CRLF 字节身份；混合
换行、其他内容或额外改动仍是 unknown。补丁自身使用 LF，两种换行均在临时
Git 副本中实测应用并比对预期 SHA256。
