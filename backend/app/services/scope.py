"""企业子账号数据范围：按会员分组/标签限制可见数据。

规则（与前端子账号「数据范围」配置一致）：
1. 仅 role=enterprise 且配置了 sub_role 的子账号生效；企业主账号（owner）与平台管理员不受限；
2. 分组与标签同时配置时取并集：会员属于任一分组，或带有任一标签即可见；
3. 分组与标签都为空表示不限制，子账号可见本企业全部会员。

统一入口：member_scope_clause / apply_member_scope 用于会员查询，
message_scope_clause / inbound_scope_clause 用于发送记录与上行会话，
visible_phone_set 用于内存过滤（收件人解析等）。
"""

import json

from sqlalchemy import Text, and_, cast, or_, select

from ..models import InboundMessage, Member, SmsMessage


def scope_of(user) -> tuple[list[int], list[str]] | None:
    """解析账号的数据范围：返回 (分组 id 列表, 标签列表)，None 表示不受限制。"""
    if user is None or user.role != "enterprise" or not user.sub_role:
        return None
    if user.sub_role == "owner":
        return None
    group_ids: list[int] = []
    for value in user.scope_group_ids or []:
        text = str(value).strip()
        if text.isdigit() and int(text) not in group_ids:
            group_ids.append(int(text))
    tags: list[str] = []
    for value in user.scope_tags or []:
        text = str(value).strip()
        if text and text not in tags:
            tags.append(text)
    if not group_ids and not tags:
        return None
    return group_ids, tags


def scope_summary(user) -> str:
    """数据范围摘要，供接口返回（前端另有本地化展示）。"""
    scope = scope_of(user)
    if scope is None:
        return "全部"
    group_ids, tags = scope
    parts = []
    if group_ids:
        parts.append(f"{len(group_ids)} 个分组")
    if tags:
        parts.append(f"{len(tags)} 个标签")
    return " / ".join(parts)


def _tag_clause(tag: str):
    """标签匹配：JSON 列中的中文可能被转义为 \\uXXXX，两种编码都要匹配（与会员列表一致）。"""
    tags_text = cast(Member.tags, Text)
    escaped = json.dumps(tag, ensure_ascii=True)[1:-1]
    raw = json.dumps(tag, ensure_ascii=False)[1:-1]
    return or_(tags_text.like(f"%{escaped}%"), tags_text.like(f"%{raw}%"))


def member_scope_clause(user):
    """会员可见范围的 SQL 条件；返回 None 表示不限制。"""
    scope = scope_of(user)
    if scope is None:
        return None
    group_ids, tags = scope
    clauses = []
    if group_ids:
        clauses.append(Member.group_id.in_(group_ids))
    clauses.extend(_tag_clause(tag) for tag in tags)
    return or_(*clauses)


def apply_member_scope(query, user):
    """在会员查询上追加数据范围条件（不受限时原样返回）。"""
    clause = member_scope_clause(user)
    return query if clause is None else query.where(clause)


def visible_member_ids(enterprise_id: int, user):
    """可见会员 id 子查询；None 表示不限制。"""
    clause = member_scope_clause(user)
    if clause is None:
        return None
    return select(Member.id).where(
        Member.enterprise_id == enterprise_id, Member.deleted_at.is_(None), clause
    )


def visible_member_phones(enterprise_id: int, user):
    """可见会员手机号子查询；None 表示不限制。"""
    clause = member_scope_clause(user)
    if clause is None:
        return None
    return select(Member.phone).where(
        Member.enterprise_id == enterprise_id, Member.deleted_at.is_(None), clause
    )


def visible_phone_set(db, enterprise_id: int, user) -> set[str] | None:
    """可见会员手机号集合；None 表示不限制（供收件人解析等内存过滤使用）。"""
    phones = visible_member_phones(enterprise_id, user)
    if phones is None:
        return None
    return set(db.scalars(phones).all())


def phone_visible(db, enterprise_id: int, user, phone: str) -> bool:
    """判断手机号是否在账号可见范围内；不受限时恒为 True。"""
    clause = member_scope_clause(user)
    if clause is None:
        return True
    return (
        db.scalar(
            select(Member.id)
            .where(
                Member.enterprise_id == enterprise_id,
                Member.deleted_at.is_(None),
                clause,
                Member.phone == phone,
            )
            .limit(1)
        )
        is not None
    )


def message_scope_clause(user, enterprise_id: int):
    """发送记录可见条件：按 member_id 关联可见会员，无 member_id 的按手机号匹配；
    返回 None 表示不限制。"""
    member_ids = visible_member_ids(enterprise_id, user)
    if member_ids is None:
        return None
    phones = visible_member_phones(enterprise_id, user)
    return or_(
        SmsMessage.member_id.in_(member_ids),
        and_(SmsMessage.member_id.is_(None), SmsMessage.phone.in_(phones)),
    )


def apply_message_scope(query, user, enterprise_id: int):
    """在发送记录查询上追加数据范围条件（不受限时原样返回）。"""
    clause = message_scope_clause(user, enterprise_id)
    return query if clause is None else query.where(clause)


def inbound_scope_clause(user, enterprise_id: int):
    """上行会话可见条件：按手机号匹配可见会员；返回 None 表示不限制。"""
    phones = visible_member_phones(enterprise_id, user)
    return None if phones is None else InboundMessage.phone.in_(phones)
