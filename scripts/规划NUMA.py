"""基于已核实资源快照生成候选；只读资源描述，不绑定、不启动任务。"""

import argparse
import json
import math
from pathlib import Path


def 数值(值, 名称, 最小=0, 整数=False):
    if isinstance(值, bool) or not isinstance(值, (int, float)):
        raise ValueError(f"{名称}必须为明确数值，未知值不能当作无限")
    if not math.isfinite(值) or 值 < 最小 or (整数 and int(值) != 值):
        raise ValueError(f"{名称}超出允许范围")
    return int(值) if 整数 else float(值)


def 规划(配置):
    if not 配置.get("采样时间"):
        raise ValueError("缺少采样时间")
    模式 = 配置["输入模式"]
    if 模式 not in ("生成", "文件加载", "框架直传", "混合"):
        raise ValueError("输入模式不受支持")
    并发 = 数值(配置["并发计算实例"], "并发计算实例", 1, True)
    CPU预算 = 数值(配置["CPU预算"], "CPU预算", 0)
    内存预算 = 数值(配置["内存预算GiB"], "内存预算GiB", 0)
    计算内存 = 数值(配置["每例计算峰值GiB"], "计算峰值", 0)
    准备内存 = 数值(配置["每例准备额外GiB"], "准备额外内存", 0)
    输入体积 = 数值(配置["每例输入GiB"], "输入体积", 0)
    if 计算内存 < 输入体积:
        raise ValueError("计算峰值必须包含本例完整输入")
    跨节点模式 = 配置.get("跨节点交接", [])
    if any(x not in ("计算节点直写", "准备节点生成后复制") for x in 跨节点模式):
        raise ValueError("存在不支持的跨节点交接模式")
    节点们 = 配置["节点"]
    if not 节点们:
        raise ValueError("没有已核实节点，需补探测或沿用已验证默认路径")
    已见核, 已见节点 = set(), set()
    for 节点 in 节点们:
        标识 = 数值(节点["编号"], "节点编号", 0, True)
        if 标识 in 已见节点:
            raise ValueError("节点编号重复")
        已见节点.add(标识)
        核 = 节点["CPU"]
        for 编号 in 核:
            数值(编号, "CPU编号", 0, True)
            if 编号 in 已见核:
                raise ValueError("CPU重复；节点集合及SMT代表核应在探测阶段去重")
            已见核.add(编号)
        数值(节点["内存预算GiB"], "节点内存预算", 0)
        if 数值(节点["忙碌比例"], "忙碌比例", 0) > 1:
            raise ValueError("忙碌比例必须在0至1之间")
    候选, 拒绝 = [], []
    for 序号, 档 in enumerate(配置["线程档位"]):
        计算线程 = 数值(档["计算内部线程"], "计算内部线程", 1, True)
        准备工人 = 数值(档["准备工作线程"], "准备工作线程", 0, True)
        准备内部 = 数值(档["准备内部线程"], "准备内部线程", 1, True)
        if 模式 == "框架直传" and 准备工人:
            raise ValueError("框架直传模式不自动创建准备池；确有加载/转换任务请记录为混合")
        计算核数 = 并发 * 计算线程
        准备核数 = 并发 * 准备工人 * 准备内部
        if 计算核数 + 准备核数 > CPU预算:
            拒绝.append({"档位": 序号, "原因": "并发实例的两池总线程超过CPU预算"})
            continue
        for 计算节点 in 节点们:
            for 准备节点 in (节点们 if 准备工人 else [计算节点]):
                同节点 = 计算节点["编号"] == 准备节点["编号"]
                交接们 = ["同节点共享"] if 同节点 else 跨节点模式
                for 交接 in 交接们:
                    标识 = {"档位": 序号, "计算节点": 计算节点["编号"],
                          "准备节点": 准备节点["编号"] if 准备工人 else None,
                          "交接": 交接}
                    核需求 = {计算节点["编号"]: 计算核数}
                    核需求[准备节点["编号"]] = 核需求.get(准备节点["编号"], 0) + 准备核数
                    if any(核需求.get(n["编号"], 0) > len(n["CPU"]) for n in 节点们):
                        拒绝.append(dict(标识, 原因="节点允许的代表物理核不足"))
                        continue
                    计算占用, 准备占用 = 并发 * 计算内存, 并发 * 准备内存
                    if 交接 == "准备节点生成后复制":
                        准备占用 += 并发 * 输入体积
                    内存需求 = {计算节点["编号"]: 计算占用}
                    内存需求[准备节点["编号"]] = 内存需求.get(准备节点["编号"], 0) + 准备占用
                    if (sum(内存需求.values()) > 内存预算 or
                        any(内存需求.get(n["编号"], 0) > n["内存预算GiB"] for n in 节点们)):
                        拒绝.append(dict(标识, 原因="任务或节点内存预算不足"))
                        continue
                    距离代价 = 0.0
                    if not 同节点:
                        try:
                            远 = 数值(准备节点["距离"][str(计算节点["编号"])], "远端距离", 1)
                            近 = 数值(准备节点["距离"][str(准备节点["编号"])], "本地距离", 1)
                        except KeyError:
                            拒绝.append(dict(标识, 原因="缺少方向对应的NUMA距离"))
                            continue
                        距离代价 = 并发 * 输入体积 * max(0, 远 / 近 - 1)
                    计算CPU = 计算节点["CPU"][:计算核数]
                    起点 = 计算核数 if 同节点 else 0
                    准备CPU = 准备节点["CPU"][起点:起点 + 准备核数]
                    忙碌 = (计算核数 * 计算节点["忙碌比例"] + 准备核数 * 准备节点["忙碌比例"]) / (计算核数 + 准备核数)
                    内存压力 = max(内存需求.get(n["编号"], 0) / n["内存预算GiB"]
                               if n["内存预算GiB"] else 0 for n in 节点们)
                    实例 = []
                    for i in range(并发):
                        宽 = 准备工人 * 准备内部
                        实例.append({"计算CPU": 计算CPU[i * 计算线程:(i + 1) * 计算线程],
                                     "准备CPU": 准备CPU[i * 宽:(i + 1) * 宽]})
                    候选.append(dict(标识, 线程=dict(档), 实例=实例,
                        节点内存GiB=内存需求, 总CPU=计算核数 + 准备核数,
                        总内存GiB=sum(内存需求.values()),
                        排序依据=[int(not 同节点), 距离代价, 忙碌, 内存压力, 计算核数 + 准备核数],
                        状态="静态可行，绑定与性能待验证"))
    候选.sort(key=lambda x: (x["排序依据"], x["档位"], x["计算节点"], x["准备节点"] or 0, x["交接"]))
    return {"采样时间": 配置["采样时间"], "状态": "有待测候选" if 候选 else "没有可证实可行的候选",
            "选择含义": "同节点优先的启发式排序；不是实测最优，不预留CPU或内存",
            "候选": 候选, "拒绝": 拒绝,
            "无解处理": "降低线程档位或并发后重算；单例计算内存仍超过任一节点时，另评估分片或多节点内存策略，禁止强行绑定"}


def main():
    参数 = argparse.ArgumentParser(description=__doc__)
    参数.add_argument("--输入", required=True, type=Path)
    参数.add_argument("--输出", required=True, type=Path)
    args = 参数.parse_args()
    try:
        结果 = 规划(json.loads(args.输入.read_text(encoding="utf-8-sig")))
        with args.输出.open("x", encoding="utf-8") as 文件:
            json.dump(结果, 文件, ensure_ascii=False, indent=2)
            文件.write("\n")
    except (ValueError, KeyError, TypeError, OSError) as 异常:
        参数.exit(2, f"规划失败：{异常}\n")


if __name__ == "__main__":
    main()
