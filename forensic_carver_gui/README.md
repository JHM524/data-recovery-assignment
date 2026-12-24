# PNG碎片文件恢复与取证记录工具

本项目用于数字取证课程期末作业。软件从原始镜像读取块数据，恢复连续、有序间隙及乱序双区段PNG文件，导出图片、来源区间、校验值与实验统计。

## 环境

Python 3.9或以上，全部软件功能仅使用标准库，无需安装第三方包。建议在Windows终端或PyCharm中运行。

## 最简单的运行方法

在PyCharm中直接运行 `forensic_carver.py`，无需设置参数。也可以在脚本所在目录执行以下命令。

```text
python forensic_carver.py
```

程序在脚本目录自动生成带时间戳的 `results_...` 文件夹，运行七种场景、每种10个镜像和三种搜索模式。控制台打印21行汇总。运行耗时因电脑而异。

指定结果目录时使用以下命令。目录必须尚不存在，可更换输出名称重新运行。

```text
python forensic_carver.py benchmark --out my_results --trials 10
```

## 将这些运行结果发回用于完善报告

1. `my_results/summary.json`，含运行环境、搜索参数和全部汇总结果。
2. `my_results/summary.csv`，可直接用Excel查看。
3. 完整控制台输出，最好附一张运行完成截图。
4. 一张 `my_results/cases/reverse_00/unordered/` 内恢复PNG的打开截图。
5. 学号、姓名及上传源码后得到的公开Git仓库链接。

`details.json`保存每次搜索的详细结果。`cases`内包含镜像、原始PNG、每种模式的恢复PNG和manifest记录，便于核对。噪声场景没有原文件，恢复率显示为空值，重点观察误候选数量。

## 单个镜像恢复演示

```text
python forensic_carver.py generate --scenario reverse --seed 0 --out reverse_case
python forensic_carver.py carve --image reverse_case/image.bin --mode unordered --out recovered_case
```

运行后打开 `recovered_case` 内的PNG和 `manifest.json`。其中 `source_extents`按文件逻辑顺序记录源镜像字节区间，`offset`从0开始，`length`表示实际使用字节数。双区段乱序恢复的第二区间偏移可以小于第一区间。末段填充被截去。

默认参数为512字节块、单文件最多16块、最多200000次候选验证、单镜像最多读取64 MiB。搜索仅检测块起点的PNG签名。放宽参数会增加计算时间。

```text
python forensic_carver.py carve --image disk.bin --out recovered_large --mode unordered --block-size 512 --max-file-blocks 32 --max-candidates 1000000 --max-image-mib 64
python forensic_carver.py --help
```

## 搜索模式

- `contiguous`只验证文件头之后的连续区段。
- `ordered`同时检查连续候选和间隔至少一块的有序双区段候选。
- `unordered`同时检查连续候选及任意物理顺序的两个不重叠区段。

达到候选预算会保留已有恢复结果，并将 `search_complete`置为false。true表示在给定模式、块对齐和文件长度上限内搜索完成。它不表示整个镜像中的所有文件均已找到。

退出代码0表示操作正常完成，1表示输入或文件操作错误，2表示搜索预算耗尽，3表示单镜像恢复时前后输入摘要不一致。恢复数量为0也可能正常完成。

## 运行回归检查

```text
python -m unittest -v test_carver.py
```

检查覆盖三种模式、来源区间重建、多文件、候选预算、格式边界、CRC、解压长度及IDAT块连续性。

## 实验统计口径

每种场景默认10个镜像，每个24块。五种基础场景每镜像1个目标，噪声场景0个目标，多文件场景2个目标。因此总计70个镜像，每种模式评价70个目标文件。目标总数包含损坏前的原文件，损坏场景用来评价无法精确恢复时的拒绝行为。三种模式共210次搜索。

`exact_recovered`依据与原文件逐字节比较得到，`false_candidates`依据返回文件摘要是否属于原文件集合统计，`validation_calls`为实际验证次数，`elapsed_ms`仅计搜索、验证及搜索内摘要处理，排除样本生成、文件写入及运行环境收集。旧版作业的12块镜像和计时口径不同，应使用新版结果填写期末报告。

## 文件格式与局限

支持8位非交错灰度、RGB、灰度加透明度及RGBA PNG，滤波类型0至4。验证结构、块CRC、完整解压和扫描行长度。辅助块只检查通用边界、类型名、CRC和对IDAT连续性的影响，未完整验证所有辅助块语义。调色板、交错、其他位深、APNG、多于两段及损坏修复超出当前范围。输入只读打开，软件保存前后SHA-256摘要。该记录可用于一致性核查，完整证据保全还需记录采集和交接过程。

## 上传公开Git仓库

在GitHub或Gitee创建公开仓库，上传 `forensic_carver.py`、`test_carver.py`和本文件。可附运行后的summary文件。复制真实仓库链接填入报告。源码发布需要使用你自己的账号完成，当前交付包尚未发布到公开仓库。

最终报告应补齐个人信息、实际运行结果、截图和仓库链接，导出后按 `学号_姓名.pdf`命名，提交截止日期为2026年12月28日。
