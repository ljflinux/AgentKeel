"""统计目录下 *.py 文件的物理行数（loc-report 技能的捆绑脚本）。

设计原则（对应 SKILL.md 的定位）：确定性、零依赖、单文件——
行数统计这类活，代码比 token 便宜且不会数错（Anthropic Skills 工程
博客的论点：排序/统计交给代码执行，不消耗 token 生成）。

用法：python loc.py <目录> [--top N]
"""
import argparse
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser(description="统计目录下 Python 文件行数")
    ap.add_argument("directory", nargs="?", default=".",
                    help="要统计的目录（默认当前目录）")
    ap.add_argument("--top", type=int, default=15,
                    help="只显示最大的 N 个文件（默认 15）")
    args = ap.parse_args()

    root = Path(args.directory)
    if not root.is_dir():
        raise SystemExit(f"错误：{root} 不是目录")

    counts = [(p, len(p.read_text(encoding="utf-8", errors="replace")
                     .splitlines()))
              for p in root.rglob("*.py") if ".git" not in p.parts]
    if not counts:
        raise SystemExit(f"{root} 下没有 .py 文件")

    counts.sort(key=lambda x: x[1], reverse=True)
    for p, n in counts[:args.top]:
        print(f"{n:>7,}  {p.relative_to(root)}")
    hidden = len(counts) - min(args.top, len(counts))
    if hidden > 0:
        print(f"      …（其余 {hidden} 个文件未显示）")
    print("─" * 40)
    print(f"合计 {len(counts)} 个文件，{sum(n for _, n in counts):,} 行")


if __name__ == "__main__":
    main()
