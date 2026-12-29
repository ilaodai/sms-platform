#!/usr/bin/env python3
"""SQLite → PostgreSQL 数据迁移脚本（PostgreSQL 切换演练用）。

只读源库、可重复执行、按依赖顺序搬迁、逐表核对行数，并在迁移后重置自增序列。

用法：
    cd backend
    # 语法/基线演练：不连接目标库，用 PostgreSQL 方言编译真实的 INSERT/SELECT 并打印
    python3 scripts/migrate_to_pg.py --dry-run \
        --source sqlite:///data/sms.db \
        --target postgresql+psycopg://sms:sms@127.0.0.1:5432/sms

    # 真实迁移（目标库需先执行过 alembic upgrade head）
    python3 scripts/migrate_to_pg.py \
        --source sqlite:///data/sms.db \
        --target postgresql+psycopg://sms:sms@127.0.0.1:5432/sms

    # 可选：--batch-size 500 控制每批行数；--tables users,enterprises 只迁指定表
    #      --verify-only 只做行数对比（切换前复核用，不写入）

说明：
1. 源库以只读方式打开（sqlite3 URI mode=ro），不会写入/修改 SQLite，现有 SQLite 服务不受影响；
2. 冲突策略为 ON CONFLICT DO NOTHING，配合按依赖顺序插入，迁移可重复执行（幂等）；
3. 跳过 service_locks / captcha_codes（临时数据）与 alembic_version（由 alembic 自己维护）；
4. 迁移完成后对每张表的整型主键执行 setval，避免新写入撞主键（PG 序列不会跟随手工插入的 id）。

=====================================================================
切换步骤（上线顺序；以下命令假定在 backend/ 目录执行）
=====================================================================
【0. 切换前备份】（SQLite 服务照常对外服务，本步骤不停机）
    bash scripts/backup.sh                                   # 项目备份脚本（含 sqlite3 .backup）
    cp data/sms.db "backup/sms-$(date +%Y%m%d-%H%M).db"      # 兜底再拷一份原始文件
    # 记录行数基线，切换后逐表比对（dry-run 同时把 INSERT/SELECT 用 PG 方言编译一遍）
    python3 scripts/migrate_to_pg.py --dry-run --source sqlite:///data/sms.db \
        --target postgresql+psycopg://sms:sms@127.0.0.1:5432/sms > /tmp/pg-baseline.txt

【1. 建库与建表】
    createdb -h 127.0.0.1 -U sms sms                            # 或用已有空库
    export DATABASE_URL="postgresql+psycopg://sms:sms@127.0.0.1:5432/sms"
    alembic upgrade head                                        # 建出全部表与索引（head=0004_notify_template）
    alembic current                                             # 必须显示 0004_notify_template (head)

【2. 迁移数据】（可在切换窗口前预跑一次，切换时再跑一次做增量）
    python3 scripts/migrate_to_pg.py --source sqlite:///data/sms.db --target "$DATABASE_URL"

【3. 校验行数】
    脚本输出「源行数 / 迁移前 / 迁移后 / 新增 / 冲突跳过」，差异必须全为 0 才继续；
    复核可再跑 `--verify-only`：只比行数不写库，适合切换窗口内快速确认。
    业务口径建议另跑一次平台对账（金额与条数），并抽查
    SELECT count(*), max(id) FROM sms_messages; 与 SQLite 侧对齐。

【4. 切换（停写窗口，建议 < 10 分钟）】
    a. 停写：systemctl stop sms-api（或 docker compose stop api），SQLite 不再产生新数据；
    b. 再跑一次步骤 2（增量补齐停写前的最后一批），并用 --verify-only 复核行数；
    c. 把 DATABASE_URL 指向 PostgreSQL（写进 .env / docker-compose.yml / systemd unit）；
    d. 启动服务：uvicorn app.main:app --host 0.0.0.0 --port 8000（或 systemctl start sms-api）；
    e. 冒烟：bash scripts/pg_smoke.sh "$DATABASE_URL"（health → 登录 → 会员/报表/预估）；
    f. 观测：curl -s localhost:8000/api/health、/api/metrics，重点看 5xx 与慢查询日志；
    g. 原 SQLite 文件设为只读并保留至少一个结算周期，不要删除。

【5. 回滚到 SQLite】
    1) systemctl stop sms-api（先停应用，避免双向写入）；
    2) export DATABASE_URL="sqlite:///$(pwd)/data/sms.db"（或把 .env 的 DATABASE_URL 改回原值）；
       存量 SQLite 库由 init_db 的 create_all + COLUMN_PATCHES 兜底，无需回退 alembic 版本；
    3) systemctl start sms-api；curl /api/health 应为 200，抽查登录/会员列表/报表；
    4) 数据回灌：本脚本只支持 SQLite→PG 单向。若 PG 期间有新写入，需按表用
       psql 的 COPY 命令导出后手工导入 SQLite，或从步骤 0 的备份恢复并重放业务日志；
       因此切换窗口内必须停止写入，把回滚的数据损失压到最小。
    5) 回滚后把 PG 库置为只读（ALTER DATABASE sms SET default_transaction_read_only=on），
       确认无遗漏后再回收实例。
=====================================================================
"""

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import (  # noqa: E402
    JSON,
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    create_engine,
    func,
    inspect,
    select,
    text,
)
from sqlalchemy.dialects import postgresql  # noqa: E402
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app import models  # noqa: E402,F401  导入即注册全部 ORM 表
from app.db import Base  # noqa: E402

# 迁移顺序：被引用的表在前，引用方在后（FK 依赖顺序）。
# enterprises 必须最先（users.enterprise_id、members.enterprise_id 等均为其外键）。
TABLE_ORDER: list[tuple[str, str]] = [
    ("enterprises", "企业租户：全部业务表的外键来源"),
    ("users", "账号：enterprise_id → enterprises"),
    ("member_groups", "会员分组：enterprise_id → enterprises"),
    ("members", "会员资料：enterprise_id / group_id → enterprises / member_groups"),
    ("signatures", "短信签名：enterprise_id → enterprises"),
    ("sms_templates", "短信模板：enterprise_id → enterprises"),
    ("channels", "短信通道：无外键，引擎依赖"),
    ("sensitive_words", "敏感词库：无外键"),
    ("settings", "平台设置：字符串主键，无自增序列"),
    ("sms_packages", "套餐定义：先于 enterprise_packages（其 package_id 指向套餐 id）"),
    ("campaigns", "群发任务：enterprise_id → enterprises"),
    ("sms_messages", "发送明细：campaign_id → campaigns，enterprise_id → enterprises"),
    ("transactions", "资金流水：enterprise_id → enterprises"),
    ("operation_logs", "操作日志：enterprise_id 无 FK，按业务顺序排在流水之后"),
    ("recharge_requests", "充值申请：enterprise_id → enterprises"),
    ("payment_orders", "在线支付订单：enterprise_id → enterprises"),
    ("enterprise_packages", "企业已购套餐：enterprise_id → enterprises，package_id → sms_packages.id"),
    ("opt_outs", "退订黑名单：enterprise_id → enterprises"),
    ("api_keys", "开放接口密钥：enterprise_id → enterprises"),
    ("api_call_logs", "开放接口调用日志：无 FK"),
    ("inbound_messages", "上行短信：enterprise_id → enterprises"),
    ("auto_reply_rules", "上行自动回复规则：enterprise_id → enterprises"),
    ("notifications", "站内消息：enterprise_id → enterprises"),
    ("invoice_requests", "开票申请：enterprise_id → enterprises"),
    ("campaign_schedules", "周期群发计划：enterprise_id → enterprises"),
    ("export_tasks", "导出任务：enterprise_id → enterprises"),
    ("alert_logs", "平台告警：无 FK"),
    ("short_links", "短信短链：enterprise_id → enterprises"),
    ("report_subscriptions", "报表订阅：enterprise_id → enterprises"),
    ("report_views", "报表分析视图：enterprise_id → enterprises"),
    ("tag_rules", "会员标签规则：enterprise_id → enterprises"),
    ("tickets", "工单：enterprise_id → enterprises"),
    ("ticket_replies", "工单对话：ticket_id → tickets"),
    ("reconcile_reports", "对账报告：无 FK"),
    ("notify_templates", "通知模板：无 FK，0004 迁移新增表，放在最后"),
]

# 跳过迁移的表及原因（汇总里打印，便于审计口径）
SKIP_TABLES: dict[str, str] = {
    "service_locks": "临时互斥锁，重启即失效，迁移过去会造成脏锁",
    "captcha_codes": "验证码短生命周期数据（分钟级），迁移无意义",
    "alembic_version": "由 alembic 自行维护，手工写入会破坏版本号一致性",
}

DEFAULT_BATCH_SIZE = 500


class Failure:
    """单条失败明细：表 / 批次 / 行主键 / 异常，最后统一打印。"""

    def __init__(self, table: str, batch: int, row_key: Any, error: str) -> None:
        self.table = table
        self.batch = batch
        self.row_key = row_key
        self.error = error

    def __str__(self) -> str:
        return f"{self.table} 第 {self.batch} 批 行 {self.row_key}: {self.error}"


def _sqlite_path(source_url: str) -> Path:
    """从 sqlite:/// 连接串解析文件路径，并确认文件存在。"""
    url = make_url(source_url)
    if not url.drivername.startswith("sqlite"):
        raise SystemExit(f"--source 必须是 sqlite 连接串，当前为 {url.drivername}")
    if not url.database or url.database == ":memory:":
        raise SystemExit("--source 不能是内存库，必须指向 sms.db 文件")
    path = Path(url.database)
    if not path.is_absolute():
        path = (BACKEND_DIR / path).resolve()
    if not path.exists():
        raise SystemExit(f"源库文件不存在：{path}")
    return path


def _convert(value: Any, column, where: str) -> Any:
    """按目标列类型转换 SQLite 原始值（SQLite 无类型约束，可能读到字符串或 0/1）。

    转换失败抛 ValueError 并带上「表.列」，由调用方记入失败明细，便于人工修数。
    """
    if value is None:
        return None
    column_type = column.type
    try:
        if isinstance(column_type, JSON):
            if isinstance(value, (dict, list)):
                return value
            text_value = str(value).strip()
            # 历史上由 ALTER 补列产生的空串按空容器处理
            return json.loads(text_value) if text_value else []
        if isinstance(column_type, Boolean):
            if isinstance(value, str):
                return value.strip().lower() not in ("", "0", "false", "f", "no")
            return bool(value)
        if isinstance(column_type, DateTime):
            if isinstance(value, datetime):
                return value
            raw = str(value).strip()
            if not raw:
                return None
            # SQLite 里是 'YYYY-MM-DD HH:MM:SS[.ffffff]'，兼容带 Z / T 的写法
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if isinstance(column_type, Integer):
            return value if isinstance(value, int) else int(value)
        if isinstance(column_type, Float):
            return value if isinstance(value, float) else float(value)
        if isinstance(column_type, (String, Text)):
            return value if isinstance(value, str) else str(value)
    except Exception as exc:  # noqa: BLE001  转换失败转成带上下文的错误
        raise ValueError(f"{where} 值无法转换为 {column_type}: {value!r} ({exc})") from exc
    return value


def _iter_batches(
    conn: sqlite3.Connection,
    table_name: str,
    table,
    columns: list[str],
    batch_size: int,
    failures: list[Failure],
):
    """按主键顺序流式读取源表，逐批 yield (批次号, 已转换的行)，不整表载入内存。"""
    pk_names = [column.name for column in table.primary_key.columns]
    order_by = f' ORDER BY {", ".join(pk_names)}' if pk_names else ""
    cursor = conn.execute(f'SELECT {", ".join(columns)} FROM "{table_name}"{order_by}')
    batch_index = 0
    while True:
        raw_rows = cursor.fetchmany(batch_size)
        if not raw_rows:
            return
        batch_index += 1
        batch: list[dict[str, Any]] = []
        for raw in raw_rows:
            row_key = raw[0] if raw else None
            record: dict[str, Any] = {}
            for name, value in zip(columns, raw):
                try:
                    record[name] = _convert(value, table.columns[name], f"{table_name}.{name}")
                except ValueError as exc:
                    failures.append(Failure(table_name, batch_index, row_key, str(exc)))
                    record = {}
                    break
            if record:
                batch.append(record)
        yield batch_index, batch


def _insert_statement(table):
    """PG 的 INSERT ... ON CONFLICT DO NOTHING：主键/唯一键冲突跳过，迁移可重复执行。"""
    return pg_insert(table).on_conflict_do_nothing()


def _count(conn, table) -> int:
    return int(conn.execute(select(func.count()).select_from(table)).scalar() or 0)


def _reset_sequence(conn, table_name: str, table, dry_run: bool) -> str:
    """重置自增序列到 max(id)+1，避免应用侧新插入撞主键。

    只处理「单列整型主键」的表（settings 这类字符串主键没有序列，直接跳过）。
    pg_get_serial_sequence 同时兼容 SERIAL 与 IDENTITY；返回 NULL 表示该列没绑序列。
    """
    pk_columns = list(table.primary_key.columns)
    if len(pk_columns) != 1 or not isinstance(pk_columns[0].type, Integer):
        return ""
    pk = pk_columns[0].name
    find_seq_sql = f"SELECT pg_get_serial_sequence('{table_name}', '{pk}')"
    setval_sql = (
        f'SELECT setval(:seq, COALESCE((SELECT MAX("{pk}") FROM "{table_name}"), 0) + 1, false)'
    )
    if dry_run:
        return f"{find_seq_sql}  →  {setval_sql}（seq 为 NULL 时跳过）"
    sequence = conn.execute(text(find_seq_sql)).scalar()
    if not sequence:
        return "无序列（非 SERIAL/IDENTITY 主键），跳过"
    conn.execute(text(setval_sql), {"seq": sequence})
    return f"setval({sequence}, max({pk})+1)"


def _compile_with_pg_dialect(stmt, literal: bool = True) -> str:
    """用 PostgreSQL 方言编译语句：只验证语法与 DDL 兼容性，不连接、不执行。"""
    dialect = postgresql.dialect()
    try:
        return str(stmt.compile(dialect=dialect, compile_kwargs={"literal_binds": literal}))
    except Exception:  # noqa: BLE001  JSON 等类型无法内联字面量时退回参数化编译
        return str(stmt.compile(dialect=dialect))


def _print_dry_run_sql(table_name: str, table, sample_rows: list[dict[str, Any]], batch_size: int) -> None:
    """dry-run 输出：源库 SELECT 计数语句 + 真实使用的 INSERT 语句（PG 方言）。"""
    print(f"    SELECT: {' '.join(_compile_with_pg_dialect(select(func.count()).select_from(table)).split())}")
    if sample_rows:
        insert_sql = " ".join(
            _compile_with_pg_dialect(_insert_statement(table).values(sample_rows[:2])).split()
        )
        print(f"    INSERT: {insert_sql[:400]}{'...' if len(insert_sql) > 400 else ''}")
    print(f"    批大小: {batch_size} 行/批，冲突策略 ON CONFLICT DO NOTHING")


def _check_cover_all_tables() -> None:
    """防止 models.py 新增表后忘记登记：未覆盖的表直接报错退出。"""
    known = {name for name, _ in TABLE_ORDER} | set(SKIP_TABLES)
    missing = sorted(set(Base.metadata.tables) - known)
    if missing:
        raise SystemExit(
            "以下表既不在迁移顺序也不在跳过清单中，请补充 TABLE_ORDER/SKIP_TABLES："
            + ", ".join(missing)
        )


def _check_source_columns(source: sqlite3.Connection, table_name: str, columns: list[str]) -> list[str]:
    """核对源表列：SQLite 侧缺列（存量库未补列）时给出明确提示，而不是让 SELECT 直接报错。"""
    existing = {row[1] for row in source.execute(f'PRAGMA table_info("{table_name}")')}
    return [name for name in columns if name not in existing]


def main() -> int:
    parser = argparse.ArgumentParser(description="SQLite → PostgreSQL 数据迁移")
    parser.add_argument(
        "--source",
        default=f"sqlite:///{BACKEND_DIR / 'data' / 'sms.db'}",
        help="源 SQLite 连接串，默认 backend/data/sms.db",
    )
    parser.add_argument(
        "--target",
        default="postgresql+psycopg://sms:sms@127.0.0.1:5432/sms",
        help="目标 PostgreSQL 连接串（--dry-run 下只用于展示，不连接）",
    )
    parser.add_argument("--dry-run", action="store_true", help="只编译/打印 SQL 与源行数，不写目标库")
    parser.add_argument("--verify-only", action="store_true", help="只对比行数，不写入目标库")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE, help="每批行数，默认 500")
    parser.add_argument("--tables", default="", help="只处理指定表，逗号分隔（仍按依赖顺序执行）")
    args = parser.parse_args()

    if args.batch_size < 1:
        raise SystemExit("--batch-size 必须大于 0")
    _check_cover_all_tables()

    source_path = _sqlite_path(args.source)
    selected = {name.strip() for name in args.tables.split(",") if name.strip()}
    unknown = selected - {name for name, _ in TABLE_ORDER}
    if unknown:
        raise SystemExit(f"--tables 含未知或被跳过的表：{', '.join(sorted(unknown))}")
    order = [(name, note) for name, note in TABLE_ORDER if not selected or name in selected]

    print("== 迁移配置 ==")
    print(f"源库  : {args.source}  →  {source_path}")
    print(f"目标库: {args.target}")
    print(f"模式  : {'dry-run（只编译 SQL，不连接）' if args.dry_run else ('verify-only（只核对行数）' if args.verify_only else '真实迁移')}")
    print(f"批大小: {args.batch_size}")
    print(f"表数量: {len(order)}；跳过 {', '.join(f'{name}（{reason}）' for name, reason in SKIP_TABLES.items())}")

    failures: list[Failure] = []
    summary: list[tuple[str, int, int, int, str]] = []
    # 只读打开源库：mode=ro 保证脚本不可能写坏正在服务的 SQLite
    source_conn = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True)
    target_engine = None
    target_conn = None
    try:
        if not args.dry_run:
            target_engine = create_engine(args.target, pool_pre_ping=True, future=True)
            target_conn = target_engine.connect()
            existing = set(inspect(target_conn).get_table_names())
            missing = [name for name, _ in order if name not in existing]
            if missing:
                raise SystemExit("目标库缺少表（请先执行 alembic upgrade head）：" + ", ".join(missing))

        print("\n== 逐表处理 ==")
        header = f"{'表名':<22}{'源行数':>8}{'迁移前':>8}{'迁移后':>8}{'新增':>8}{'冲突跳过':>10}  状态"
        print(header)
        print("-" * 96)

        for table_name, _note in order:
            table = Base.metadata.tables[table_name]
            columns = [column.name for column in table.columns]
            missing_columns = _check_source_columns(source_conn, table_name, columns)
            if missing_columns:
                failures.append(
                    Failure(table_name, 0, "-", f"源表缺列 {missing_columns}（存量库需先启动一次应用补列）")
                )
                print(f"{table_name:<22}{'-':>8}{'-':>8}{'-':>8}{'-':>8}{'-':>10}  FAIL")
                summary.append((table_name, 0, -1, -1, "FAIL"))
                continue

            source_rows = int(
                source_conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
            )

            if args.dry_run:
                # 取前两行作为 INSERT 字面量样本，验证类型映射在 PG 方言下可编译
                sample_rows: list[dict[str, Any]] = []
                for _batch_index, batch in _iter_batches(
                    source_conn, table_name, table, columns, 2, failures
                ):
                    sample_rows = batch
                    break
                _print_dry_run_sql(table_name, table, sample_rows, args.batch_size)
                print(f"{table_name:<22}{source_rows:>8}{'-':>8}{'-':>8}{'-':>8}{'-':>10}  DRY-RUN")
                summary.append((table_name, source_rows, -1, -1, "DRY-RUN"))
                continue

            assert target_conn is not None
            before = _count(target_conn, table)
            # 计数用的只读事务先结束，下面才能显式开启写入事务
            target_conn.rollback()
            status = "OK"
            if not args.verify_only:
                insert_stmt = _insert_statement(table)
                # 每表一个事务，批内用 SAVEPOINT 隔离：单批失败不会让整表回滚，
                # 也不会把 PG 事务打成 aborted 状态
                with target_conn.begin():
                    for batch_index, batch in _iter_batches(
                        source_conn, table_name, table, columns, args.batch_size, failures
                    ):
                        if not batch:
                            continue
                        savepoint = target_conn.begin_nested()
                        try:
                            target_conn.execute(insert_stmt, batch)
                            savepoint.commit()
                        except Exception as exc:  # noqa: BLE001  记录失败明细后继续下一批
                            savepoint.rollback()
                            failures.append(
                                Failure(
                                    table_name,
                                    batch_index,
                                    batch[0].get("id"),
                                    f"{type(exc).__name__}: {exc}",
                                )
                            )
                            status = "FAIL"
                try:
                    sequence_note = _reset_sequence(target_conn, table_name, table, False)
                    target_conn.commit()
                    if sequence_note:
                        print(f"    序列：{sequence_note}")
                except Exception as exc:  # noqa: BLE001
                    target_conn.rollback()
                    failures.append(
                        Failure(table_name, 0, "-", f"序列重置失败 {type(exc).__name__}: {exc}")
                    )
                    status = "FAIL"

            after = _count(target_conn, table)
            target_conn.rollback()
            imported = max(after - before, 0)
            skipped = max(source_rows - imported, 0)
            if after < source_rows:
                status = "FAIL"
            print(
                f"{table_name:<22}{source_rows:>8}{before:>8}{after:>8}{imported:>8}{skipped:>10}  {status}"
            )
            summary.append((table_name, source_rows, after, imported, status))

        if args.dry_run:
            print("\n== 序列重置（dry-run 仅打印 SQL）==")
            sample_note = ""
            targets = []
            for table_name, _note in order:
                note = _reset_sequence(None, table_name, Base.metadata.tables[table_name], True)
                if note:
                    targets.append(table_name)
                    sample_note = sample_note or f"{table_name}: {note}"
            if targets:
                print(f"涉及 {len(targets)} 张整型主键表，SQL 模板如下（表名替换即可）：")
                print(f"  {sample_note}")
                print(f"  其余：{', '.join(targets[1:])}")

        print("\n== 行数核对 ==")
        total_source = sum(item[1] for item in summary)
        total_target = sum(item[2] for item in summary if item[2] >= 0)
        mismatch = [name for name, src, dst, _imp, status in summary if status != "DRY-RUN" and dst != src]
        for table_name, source_rows, after, _imported, status in summary:
            if status != "DRY-RUN" and after != source_rows:
                print(f"[不一致] {table_name}: 源 {source_rows} / 目标 {after}")
        if args.dry_run:
            print(f"合计：源 {total_source} 行（dry-run 未写目标库）")
        else:
            print(f"合计：源 {total_source} 行 / 目标 {total_target} 行；不一致表 {len(mismatch)} 张")
    finally:
        source_conn.close()
        if target_conn is not None:
            target_conn.close()
        if target_engine is not None:
            target_engine.dispose()

    if failures:
        print(f"\n== 失败明细（共 {len(failures)} 条，最多展示 20 条）==")
        for item in failures[:20]:
            print(f"[FAIL] {item}")

    if args.dry_run:
        print("\n结论：DRY-RUN 完成（PostgreSQL 方言编译通过，未连接目标库）。")
        return 0 if not failures else 1
    if failures or mismatch:
        print("\n结论：FAIL —— 存在失败明细或行数不一致，禁止切换。")
        return 1
    print("\n结论：PASS —— 全部表行数一致；可进入切换窗口（重启应用并把 DATABASE_URL 指向 PostgreSQL）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
