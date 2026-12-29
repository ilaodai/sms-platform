#!/usr/bin/env python3
"""操作日志哈希链补齐脚本（可重复执行）。

历史日志的 prev_hash / entry_hash 为空时，按 id 升序重算并回填，
使全表串成一条 HMAC-SHA256 哈希链；已有哈希的行保持原样不动，
避免把篡改痕迹「修好」。

用法（在 backend/ 目录执行）：
    python3 scripts/backfill_audit.py --dry-run   # 只统计待补齐条数，不写库
    python3 scripts/backfill_audit.py             # 正式补齐并提交
"""

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db import SessionLocal, init_db  # noqa: E402
from app.services import audit  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="操作日志哈希链补齐")
    parser.add_argument("--dry-run", action="store_true", help="只统计不写库")
    args = parser.parse_args()

    # 兜底建表/补列：迁移已执行时无副作用
    init_db()
    with SessionLocal() as db:
        result = audit.backfill(db, dry_run=args.dry_run)
        if not args.dry_run:
            db.commit()
    mode = "试运行" if result["dry_run"] else "已提交"
    print(
        f"[{mode}] 日志总数 {result['checked']} 条，本次补齐 {result['filled']} 条，"
        f"前序哈希与链不一致的已有记录 {result['skipped_mismatch']} 条"
    )
    if result["skipped_mismatch"]:
        print("提示：以上已有哈希的记录不参与补齐，如确认曾手工改库，请重新生成或人工核查。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
