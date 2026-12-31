# 云顶之弈智能体 · 一期

面向回放研究的非商业源码公开版本。可以从一笔购买开始，观察策略怎样预留金币、检查商店变化，并根据回执决定是否继续。

## 离线运行

在解压后的 tft-agent 目录执行以下命令。已用 Python 3.12 验证，仅使用标准库。Windows 也可双击 demo.cmd。

```sh
python -X utf8 -B demo.py
```

商店第二格的示例棋子售价 3 金，当前有 13 金，要求至少保留 10 金。演示用同一笔购买分别模拟单帧、扣款异常、稳定成交三种回执，依次输出 wait、conflict、confirmed。最后验证商店变化时旧指令失效，以及剩余 10 金时拒绝付费刷新。

演示在独立进程中临时提供最小赛季数据，调用 orders/atomic_ops.py、engine.py 和 receipt.py。全程无需游戏客户端、网络、模型或录像，不采集屏幕，不发送键鼠操作。

## 源码导读

| 入口 | 用途 |
| --- | --- |
| tft.py、kb.py、data/ | 赛季查询、知识库与数据构建脚本 |
| vision/、standings/ | 截图分析、对手和排名信息识别 |
| commander/、orders/round_coach.py | 局面提取、策略与回合建议 |
| orders/atomic_ops.py、orders/receipt.py | 解析动作、测算费用、核对成交 |
| orders/standard_port.py、orders/trial_port.py、orders/match_controller.py | Windows 实机执行和对局控制 |
| orders/test_*.py、work/ | 回归测试、实验、录制与剪辑辅助源码 |

## 使用边界

本包收录一期 498 份自研源码及脚本。历史演示启动脚本已改接合成示例。原始对局、账号、日志、Git 历史、第三方代码、运行库、模型、模板库与赛季数据文件均未附带。源码中保留识别算法使用的微型字形与图标特征及公开资料出处。原机专用路径已改为相对路径或系统环境变量。试炼样例的时间戳和关联文件名已统一平移，保留相对间隔。使用自备素材时，请同步设置文件名和时间范围。

完整视觉、历史回放及实机模块依赖额外数据与环境，例如 data/season/normalized、data/rules、识别模板、NumPy、OpenCV、Pillow 和 Windows 接口。部分辅助脚本会访问网络、录屏、写文件或实际控制键鼠，请先阅读源码，仅在获准环境使用。演示通过只代表上述合成场景通过。

## 许可

项目自研代码采用 [PolyForm Noncommercial 1.0.0](LICENSE)。允许按许可条款非商业使用、修改和分享。请随分发副本保留许可和相关声明。第三方商标、游戏内容及外部资料的权利归各自权利人所有。本项目与游戏官方无隶属关系。
