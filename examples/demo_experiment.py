"""Send a deterministic synthetic experiment to Research Workbench."""

from __future__ import annotations

import argparse
import math
import time

from research_workbench import Client


def main() -> None:
    parser = argparse.ArgumentParser(description="在 Research Workbench 上运行合成样例")
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--task-id")
    parser.add_argument("--experiment-id", help="已有子实验 ID")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--delay", type=float, default=1)
    args = parser.parse_args()
    if args.count < 1 or not math.isfinite(args.delay) or args.delay < 0:
        parser.error("--count 须为正整数，--delay 须为非负有限数")

    config = {
        "demo": True,
        "source_metric_definition": {
            "score": "Synthetic positive-class probability",
            "native_score": "Synthetic sample score",
            "weight": "Synthetic sample weight",
        },
    }
    cases = [(True, True, 0.9), (True, False, 0.4), (False, True, 0.6), (False, False, 0.1)]
    with Client.from_env() as client:
        with client.run(args.project_id, "合成样例 · 检测实验", args.count, config, args.task_id,
                        experiment_id=args.experiment_id) as run:
            print(f"合成样例运行 ID：{run.id}", flush=True)
            run.heartbeat(stage="生成合成记录")
            correct = 0
            for step in range(1, args.count + 1):
                time.sleep(args.delay)
                label, prediction, suspicion = cases[(step - 1) % len(cases)]
                correct += int(label == prediction)
                run.log_records(
                    [
                        {
                            "sample_id": f"synthetic-{step:04d}",
                            "y_true": label,
                            "y_pred": prediction,
                            "score": suspicion,
                            "native_score": 0.5 + 0.1 * (step % 6),
                            "weight": 0.2 if label else 1.0,
                        }
                    ]
                )
                run.log_metrics({"synthetic_accuracy": correct / step}, step)
                run.heartbeat(
                    stage="上报合成记录",
                    completed=step,
                    cost_usd=step / 1000,
                    input_tokens=step * 100,
                    output_tokens=step * 25,
                )
                print(f"已上报 {step}/{args.count}", flush=True)
            run.heartbeat(stage="合成样例已上报")
        print("合成样例已完成。")


if __name__ == "__main__":
    main()
