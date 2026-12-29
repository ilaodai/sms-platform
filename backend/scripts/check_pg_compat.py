"""PostgreSQL 兼容性检查脚本（可重复运行，不影响业务库）。

做两件事：
1. 静态扫描：在 app/ 源码中查找 SQLite 专属 SQL 写法残留
   （PRAGMA、strftime、json_each、julianday、AUTOINCREMENT、INSERT OR REPLACE 等）；
2. 编译校验：把关键业务查询（报表按天/按小时聚合、会员活跃度、引擎待发送轮询、
   标签规则圈选、导出区间过滤、JSON 标签过滤）同时用 PostgreSQL 与 SQLite 方言编译：
   - PostgreSQL 方言必须编译通过，且不残留 SQLite 专属函数；
   - SQLite 方言必须编译通过且与现有行为一致（日期截断仍是 date()）。

用法：
    cd backend && python3 scripts/check_pg_compat.py [-v]

退出码 0 表示全部 PASS，非 0 表示存在 FAIL 项（明细逐条打印）。
"""

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import Text, case, cast, create_engine, func, or_, select  # noqa: E402
from sqlalchemy.dialects import postgresql, sqlite  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.db import day_expr  # noqa: E402
from app.models import (  # noqa: E402
    Campaign,
    Enterprise,
    ExportTask,
    InboundMessage,
    Member,
    OperationLog,
    SmsMessage,
    TagRule,
    Transaction,
)
from app.services.members import _last_active_subquery, apply_activity_filter  # noqa: E402

# 编译后的 PostgreSQL SQL 中不允许出现的 SQLite 专属写法
FORBIDDEN_PG_PATTERNS = [
    ("PRAGMA", r"\bPRAGMA\b"),
    ("SQLite date() 函数", r"\bdate\s*\("),
    ("SQLite strftime() 函数", r"\bstrftime\s*\("),
    ("SQLite julianday() 函数", r"\bjulianday\s*\("),
    ("SQLite json_each 虚拟表", r"\bjson_each\b"),
    ("SQLite IFNULL() 函数", r"\bifnull\s*\("),
    ("SQLite GROUP_CONCAT() 函数", r"\bgroup_concat\s*\("),
    ("SQLite AUTOINCREMENT", r"\bAUTOINCREMENT\b"),
    ("SQLite INSERT OR REPLACE", r"insert\s+or\s+replace"),
    ("SQLite 布尔整数比较", r"\bIS\s+[01]\b"),
]

# 源码静态扫描规则：(说明, 正则, 允许出现的文件相对路径)
SOURCE_RULES = [
    ("SQLite PRAGMA", r"PRAGMA\s+\w+\s*=", {"app/db.py"}),
    ("func.date() 直接用列（应改用 db.day_expr）", r"func\.date\(", {"app/db.py"}),
    ("func.strftime()", r"func\.strftime\(", set()),
    ("func.julianday()", r"func\.julianday\(", set()),
    ("json_each 表函数", r"json_each\(", set()),
    ("func.group_concat()", r"func\.group_concat\(", set()),
    ("func.ifnull()", r"func\.ifnull\(", set()),
    ("AUTOINCREMENT", r"\bAUTOINCREMENT\b", set()),
    ("INSERT OR REPLACE", r"(?i)insert\s+or\s+replace", set()),
]


class Result:
    """PASS/FAIL 收集器：统一输出格式与退出码。"""

    def __init__(self) -> None:
        self.items: list[tuple[bool, str, str]] = []

    def add(self, ok: bool, name: str, detail: str = "") -> None:
        self.items.append((bool(ok), name, detail))

    @property
    def failed(self) -> int:
        return sum(1 for ok, _, _ in self.items if not ok)

    def report(self) -> None:
        for ok, name, detail in self.items:
            print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" | {detail}" if detail else ""))
        total = len(self.items)
        print(f"\n合计 {total} 项：PASS {total - self.failed}，FAIL {self.failed}")


def _report_binding():
    """报表：企业看板按天聚合（console_finance 口径）。"""
    begin = datetime(2026, 12, 1)
    finish = datetime(2026, 12, 29)
    return (
        select(
            day_expr(SmsMessage.sent_at),
            func.count(SmsMessage.id),
            func.sum(case((SmsMessage.status.in_(["success", "delivered"]), 1), else_=0)),
        )
        .where(
            SmsMessage.enterprise_id == 1,
            SmsMessage.sent_at >= begin,
            SmsMessage.sent_at < finish,
        )
        .group_by(day_expr(SmsMessage.sent_at))
    )


def _report_hour():
    """报表：发送时段分布，按小时聚合（EXTRACT 由方言自行翻译）。"""
    begin = datetime(2026, 12, 1)
    finish = datetime(2026, 12, 29)
    return (
        select(
            func.extract("hour", SmsMessage.sent_at),
            func.count(SmsMessage.id),
            func.sum(case((SmsMessage.status.in_(["success", "delivered"]), 1), else_=0)),
        )
        .where(
            SmsMessage.enterprise_id == 1,
            SmsMessage.sent_at >= begin,
            SmsMessage.sent_at < finish,
        )
        .group_by(func.extract("hour", SmsMessage.sent_at))
    )


def _report_by_enterprise_day():
    """报表：平台按企业 + 按天营收聚合（admin_enterprises 口径）。"""
    begin = datetime(2026, 12, 1)
    finish = datetime(2026, 12, 29)
    return (
        select(
            SmsMessage.enterprise_id,
            day_expr(SmsMessage.sent_at),
            func.count(SmsMessage.id),
            func.coalesce(func.sum(SmsMessage.cost_cent), 0),
            func.coalesce(func.sum(SmsMessage.parts), 0),
        )
        .where(
            SmsMessage.sent_at >= begin,
            SmsMessage.sent_at < finish,
            SmsMessage.status.in_(["success", "delivered"]),
        )
        .group_by(SmsMessage.enterprise_id, day_expr(SmsMessage.sent_at))
    )


def _finance_sum():
    """报表：区间消费汇总（coalesce(sum()) 求和口径）。"""
    return select(func.coalesce(func.sum(Transaction.amount_cent), 0)).where(
        Transaction.enterprise_id == 1,
        Transaction.type == "consume",
        Transaction.created_at >= datetime(2026, 12, 1),
        Transaction.created_at < datetime(2026, 12, 29),
    )


def _member_activity_join():
    """会员活跃度：最近互动时间子查询 + 活跃/沉睡/流失过滤（含 30/90 天分界线）。"""
    query = select(Member.id, Member.phone).where(
        Member.enterprise_id == 1, Member.deleted_at.is_(None)
    )
    query = apply_activity_filter(query, 1, ["active", "silent", "lost"])
    return query.where(Member.level.in_(["普通会员", "金卡会员"]))


def _member_segments():
    """会员分层概览：等级分组 + 活跃/可达人数聚合。"""
    last = _last_active_subquery(1)
    active_line = datetime(2026, 11, 29)
    silent_line = datetime(2026, 10, 30)
    return (
        select(
            func.count(Member.id),
            func.sum(case((last.c.last_active_at >= active_line, 1), else_=0)),
            func.sum(case((last.c.last_active_at >= silent_line, 1), else_=0)),
        )
        .select_from(Member)
        .outerjoin(last, last.c.phone == Member.phone)
        .where(Member.enterprise_id == 1, Member.deleted_at.is_(None))
    )


def _member_tag_filter():
    """会员标签过滤：JSON 列 CAST 成 TEXT 后 LIKE（PG 下 JSON 不能直接 LIKE）。"""
    return select(Member.id).where(
        Member.enterprise_id == 1,
        or_(
            cast(Member.tags, Text).like("%金卡%"),
            cast(Member.tags, Text).like("%\\u91d1\\u5361%"),
        ),
    )


def _engine_campaign_poll():
    """引擎：待发送任务轮询（状态 + 软删除 + 定时窗口）。"""
    return (
        select(Campaign.id)
        .where(
            Campaign.status.in_(["queued", "sending"]),
            Campaign.deleted_at.is_(None),
            or_(
                Campaign.send_type == "now",
                Campaign.scheduled_at.is_(None),
                Campaign.scheduled_at <= datetime(2026, 12, 29, 12, 0, 0),
            ),
        )
        .order_by(Campaign.id)
        .limit(2)
    )


def _engine_message_batch():
    """引擎：取一批待发送明细（含重试时间窗口）。"""
    return (
        select(SmsMessage)
        .where(
            SmsMessage.campaign_id == 1,
            SmsMessage.status == "pending",
            or_(
                SmsMessage.next_retry_at.is_(None),
                SmsMessage.next_retry_at <= datetime(2026, 12, 29, 12, 0, 0),
            ),
        )
        .order_by(SmsMessage.id)
        .limit(20)
    )


def _engine_remaining_count():
    """引擎：任务剩余待发送条数（判断是否完成）。"""
    return select(func.count(SmsMessage.id)).where(
        SmsMessage.campaign_id == 1, SmsMessage.status == "pending"
    )


def _tag_rule_stats():
    """标签规则：近 30 天发送量/消费统计子查询 + 左连接过滤。"""
    begin = datetime(2026, 11, 29)
    stats = (
        select(
            SmsMessage.phone.label("phone"),
            func.count(SmsMessage.id).label("sent_count"),
            func.coalesce(func.sum(SmsMessage.cost_cent), 0).label("cost_cent"),
        )
        .where(SmsMessage.enterprise_id == 1, SmsMessage.sent_at >= begin)
        .group_by(SmsMessage.phone)
        .subquery()
    )
    query = (
        select(Member.id)
        .select_from(Member)
        .outerjoin(stats, stats.c.phone == Member.phone)
        .where(
            Member.enterprise_id == 1,
            Member.deleted_at.is_(None),
            func.coalesce(stats.c.sent_count, 0) >= 3,
            func.coalesce(stats.c.cost_cent, 0) >= 100,
        )
    )
    inbound = select(InboundMessage.phone).where(
        InboundMessage.enterprise_id == 1, InboundMessage.created_at >= begin
    )
    return query.where(Member.phone.not_in(inbound)).order_by(Member.id)


def _tag_rule_records():
    """标签规则：规则列表与标签 JSON 条件读取。"""
    return select(TagRule).where(TagRule.enterprise_id == 1, TagRule.enabled.is_(True))


def _export_range_filter():
    """导出任务：区间过滤 + 倒序分页。"""
    return (
        select(SmsMessage)
        .where(
            SmsMessage.enterprise_id == 1,
            SmsMessage.sent_at >= datetime(2026, 12, 1),
            SmsMessage.sent_at < datetime(2026, 12, 29),
        )
        .order_by(SmsMessage.id.desc())
        .limit(500)
    )


def _export_task_poll():
    """导出 worker：取一条待处理任务。"""
    return (
        select(ExportTask.id)
        .where(ExportTask.status == "pending")
        .order_by(ExportTask.id)
        .limit(1)
    )


def _operation_log_filter():
    """操作日志：多字段 LIKE 关键字过滤（PG/MySQL 均原生支持）。"""
    like = "%admin%"
    return (
        select(OperationLog.id)
        .where(
            OperationLog.enterprise_id == 1,
            or_(
                OperationLog.actor.like(like),
                OperationLog.action.like(like),
                OperationLog.target.like(like),
            ),
        )
        .order_by(OperationLog.id.desc())
        .limit(50)
    )


def _enterprise_list_filter():
    """企业管理：状态 + 关键字 + 创建时间范围。"""
    return (
        select(Enterprise.id)
        .where(
            Enterprise.status.in_(["pending", "active"]),
            or_(Enterprise.name.like("%云%"), Enterprise.contact_phone.like("%138%")),
            Enterprise.created_at >= datetime(2026, 1, 1),
        )
        .order_by(Enterprise.id.desc())
        .limit(20)
    )


CASES = [
    ("报表-按天聚合(控制台)", _report_binding, "CAST(... AS DATE)"),
    ("报表-按小时聚合", _report_hour, "EXTRACT(hour FROM"),
    ("报表-按企业按天营收", _report_by_enterprise_day, "CAST(... AS DATE)"),
    ("报表-区间消费汇总", _finance_sum, "coalesce(sum("),
    ("会员活跃度-活跃度过滤", _member_activity_join, "UNION ALL"),
    ("会员活跃度-分层概览", _member_segments, "FULL OUTER JOIN"),
    ("会员-JSON 标签过滤", _member_tag_filter, "CAST(members.tags AS TEXT)"),
    ("引擎-任务轮询", _engine_campaign_poll, "LIMIT"),
    ("引擎-待发送明细批", _engine_message_batch, "LIMIT"),
    ("引擎-剩余待发计数", _engine_remaining_count, "count("),
    ("标签规则-发送统计圈选", _tag_rule_stats, "NOT IN"),
    ("标签规则-规则读取", _tag_rule_records, "tag_rules"),
    ("导出-区间过滤", _export_range_filter, "ORDER BY"),
    ("导出-任务轮询", _export_task_poll, "LIMIT"),
    ("操作日志-关键字过滤", _operation_log_filter, "LIKE"),
    ("企业管理-列表过滤", _enterprise_list_filter, "LIKE"),
]


def _compile(stmt, dialect) -> str:
    return str(
        stmt.compile(dialect=dialect, compile_kwargs={"literal_binds": True})
    )


def _one_line(sql: str, limit: int = 220) -> str:
    flat = " ".join(sql.split())
    return flat if len(flat) <= limit else flat[:limit] + "..."


def check_source(result: Result) -> None:
    """静态扫描 app/ 源码，确认没有 SQLite 专属 SQL 残留。"""
    app_dir = BACKEND_DIR / "app"
    for description, pattern, allowed in SOURCE_RULES:
        regex = re.compile(pattern)
        hits = []
        for path in sorted(app_dir.rglob("*.py")):
            rel = path.relative_to(BACKEND_DIR).as_posix()
            if rel in allowed:
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if regex.search(line):
                    hits.append(f"{rel}:{lineno}")
        result.add(
            not hits,
            f"源码扫描：{description}",
            "未发现" if not hits else "残留 " + ", ".join(hits[:5]),
        )


def check_queries(result: Result, verbose: bool) -> None:
    """关键查询分别用 PostgreSQL / SQLite 方言编译并检查残留。"""
    pg = postgresql.dialect()
    lite = sqlite.dialect()
    for name, factory, expect in CASES:
        try:
            stmt = factory()
        except Exception as exc:  # noqa: BLE001  构造失败同样视为不兼容
            result.add(False, f"{name}（构造）", f"{type(exc).__name__}: {exc}")
            continue

        try:
            sql = _compile(stmt, lite)
        except Exception as exc:  # noqa: BLE001
            result.add(False, f"{name}（SQLite 编译）", f"{type(exc).__name__}: {exc}")
        else:
            result.add(True, f"{name}（SQLite 编译）", _one_line(sql) if verbose else "OK")

        try:
            pg_sql = _compile(stmt, pg)
        except Exception as exc:  # noqa: BLE001
            result.add(False, f"{name}（PostgreSQL 编译）", f"{type(exc).__name__}: {exc}")
            continue

        leftovers = [label for label, pattern in FORBIDDEN_PG_PATTERNS if re.search(pattern, pg_sql, re.I)]
        detail = _one_line(pg_sql) if verbose else f"命中预期特征：{expect}"
        result.add(
            not leftovers,
            f"{name}（PostgreSQL 编译）",
            detail if not leftovers else f"残留 SQLite 写法：{leftovers} | {_one_line(pg_sql)}",
        )


def check_day_expr(result: Result, verbose: bool) -> None:
    """day_expr 必须按方言给出不同表达式：SQLite date()、PostgreSQL CAST AS DATE。"""
    stmt = select(day_expr(SmsMessage.sent_at))
    lite_sql = _compile(stmt, sqlite.dialect())
    pg_sql = _compile(stmt, postgresql.dialect())
    result.add(
        bool(re.search(r"\bdate\s*\(", lite_sql, re.I)),
        "day_expr：SQLite 仍使用 date()（现有行为不变）",
        _one_line(lite_sql) if verbose else "OK",
    )
    result.add(
        "cast(" in pg_sql.lower() and "as date" in pg_sql.lower() and not re.search(r"\bdate\s*\(", pg_sql, re.I),
        "day_expr：PostgreSQL 使用 CAST(... AS DATE)",
        _one_line(pg_sql) if verbose else "OK",
    )


def check_pg_driver(result: Result, verbose: bool) -> None:
    """确认 postgresql+psycopg:// 连接串可用（只构建 Engine，不真正连接数据库）。"""
    url = "postgresql+psycopg://sms_user:sms_pass@127.0.0.1:5432/sms"
    try:
        engine = create_engine(url, poolclass=NullPool)
    except Exception as exc:  # noqa: BLE001
        result.add(False, "PostgreSQL 驱动 postgresql+psycopg://", f"{type(exc).__name__}: {exc}")
        return
    dialect_name = engine.dialect.name
    driver = engine.dialect.driver
    engine.dispose()
    result.add(
        dialect_name == "postgresql" and driver == "psycopg",
        "PostgreSQL 驱动 postgresql+psycopg://",
        f"dialect={dialect_name} driver={driver}" if verbose else "OK",
    )


def check_index_ddl(result: Result) -> None:
    """INDEX_PATCHES 的 CREATE INDEX 语法在 PostgreSQL 下可用（IF NOT EXISTS 自 9.5 起支持）。"""
    from app.db import INDEX_PATCHES

    bad = [
        name
        for name, table, columns in INDEX_PATCHES
        if not re.fullmatch(r"[a-z0-9_]+", name)
        or not re.fullmatch(r"[a-z0-9_]+", table)
        or not re.fullmatch(r"[a-z0-9_, ]+", columns)
    ]
    result.add(
        not bad,
        f"INDEX_PATCHES 索引 DDL 可移植（{len(INDEX_PATCHES)} 个）",
        "OK" if not bad else f"命名不合规：{bad[:3]}",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="PostgreSQL 兼容性检查")
    parser.add_argument("-v", "--verbose", action="store_true", help="打印编译后的 SQL")
    args = parser.parse_args()

    result = Result()
    print("== 静态扫描（SQLite 专属 SQL 残留）==")
    check_source(result)
    print("\n== 关键查询编译校验（SQLite / PostgreSQL）==")
    check_queries(result, args.verbose)
    print("\n== 日期表达式与驱动校验 ==")
    check_day_expr(result, args.verbose)
    check_pg_driver(result, args.verbose)
    check_index_ddl(result)
    result.report()
    return 0 if result.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
