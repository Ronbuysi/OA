# -*- coding: utf-8 -*-
"""清理电商视觉工作台的预览缓存（命令行版）。

逻辑与工作台「设置」页里的「清理预览缓存」按钮完全一致 —— 都调用
visual_workbench.maintenance，不会出现两边行为不一样的情况。
这个脚本只是给它套了个命令行外壳，方便不开工作台也能清。

只删「源文件已经不在磁盘上」的预览图：那些图再也不会被用到，也不可能重新生成。
图片还在的预览一律保留。

用法：
    python tools/clean_preview_cache.py            # 只预览，不删任何东西
    python tools/clean_preview_cache.py --yes      # 真正执行
    python tools/clean_preview_cache.py --yes --no-db   # 只清缓存文件，不动数据库
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# 直接跑脚本时（没装包）也能 import 到源码
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from visual_workbench import maintenance  # noqa: E402

APP_NAME = "VisualWorkbench"


def app_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return Path(base) / APP_NAME


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="清理工作台的预览缓存")
    parser.add_argument("--yes", action="store_true", help="真正执行（不加则只做检查）")
    parser.add_argument("--no-db", action="store_true", help="不清理数据库里的死记录")
    args = parser.parse_args(argv)

    data = app_data_dir()
    db_path = data / "workbench.sqlite3"
    cache_dir = data / "previews"

    print("=" * 62)
    print("电商视觉工作台 · 预览缓存清理")
    print("=" * 62)
    print(f"  数据目录 : {data}")

    plan = maintenance.build_cleanup_plan(db_path, cache_dir)
    if not plan.cache_files and plan.blocked:
        print(f"  {plan.blocked_reason}")
        return 1

    print(f"  缓存现状 : {plan.cache_files:,} 个文件 / {maintenance.fmt_size(plan.cache_bytes)}")
    print(f"  可用记录 : {plan.available_records:,} 条，"
          f"源文件真实存在 {plan.alive_records:,} 条")

    if plan.blocked:
        print()
        print(f"  ⚠ {plan.blocked_reason}")
        print("    为避免误删，已中止，没有改动任何文件。")
        return 1

    print()
    print(f"  可清理的数据库死记录 : {len(plan.dead_rows):,} 条")
    print(f"  可清理的缓存文件     : {len(plan.dead_cache):,} 个 / "
          f"{maintenance.fmt_size(plan.dead_bytes)}")
    print(f"  清理后预计剩余       : {plan.cache_files - len(plan.dead_cache):,} 个 / "
          f"{maintenance.fmt_size(plan.cache_bytes - plan.dead_bytes)}")

    if not args.yes:
        print()
        print("  【只检查，未删除】确认无误后加 --yes 再跑一次"
              "（或直接双击「清理预览缓存.bat」）。")
        return 0

    if not plan.dead_cache and not plan.dead_rows:
        print()
        print("  没有需要清理的东西，收工。")
        return 0

    print()
    print("  正在清理…")
    removed, rows, backup = maintenance.apply_cleanup(
        db_path, plan, include_db=not args.no_db,
        progress=lambda done, total: print(f"    已删 {done:,}/{total:,}"))
    if backup:
        print(f"  数据库已备份 → {backup.name}")
    print(f"  完成：删除 {removed:,} 个缓存文件，清理 {rows:,} 条记录")

    files, size = maintenance.cache_usage(cache_dir)
    print()
    print("=" * 62)
    print("完成")
    print("=" * 62)
    print(f"  缓存 : {plan.cache_files:,} 个 / {maintenance.fmt_size(plan.cache_bytes)}"
          f"  →  {files:,} 个 / {maintenance.fmt_size(size)}")
    print(f"         释放 {maintenance.fmt_size(plan.cache_bytes - size)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
