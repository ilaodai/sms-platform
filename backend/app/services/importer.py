import csv
import io

from openpyxl import load_workbook

from ..utils import is_valid_phone, normalize_phone

HEADER_ALIASES = {
    "name": ["姓名", "名字", "会员姓名", "客户姓名", "真实姓名", "name", "membername"],
    "phone": ["手机号", "手机", "手机号码", "电话", "联系电话", "号码", "phone", "mobile", "tel"],
    "gender": ["性别", "gender", "sex"],
    "birthday": ["生日", "出生日期", "birthday", "birth"],
    "tags": ["标签", "会员标签", "tags", "tag", "标记"],
    "remark": ["备注", "说明", "remark", "note", "描述"],
}


def _normalize_header(text: str) -> str:
    return str(text or "").strip().lower().replace(" ", "").replace("_", "")


def _map_headers(headers: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for index, header in enumerate(headers):
        key = _normalize_header(header)
        for field, aliases in HEADER_ALIASES.items():
            if field in mapping:
                continue
            if key in [a.lower() for a in aliases]:
                mapping[field] = index
                break
    return mapping


def _read_csv(content: bytes) -> list[list]:
    text = None
    for encoding in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("CSV 文件编码无法识别，请另存为 UTF-8 或 GBK")
    return [row for row in csv.reader(io.StringIO(text)) if any(str(cell).strip() for cell in row)]


def _read_xlsx(content: bytes) -> list[list]:
    """解析 xlsx：上传内容不可信，损坏、伪造或空文件统一转成可提示的 ValueError。"""
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            sheet = workbook.worksheets[0]
            rows = []
            for row in sheet.iter_rows(values_only=True):
                if row and any(str(cell).strip() for cell in row if cell is not None):
                    rows.append(["" if cell is None else str(cell) for cell in row])
            return rows
        finally:
            workbook.close()
    except Exception as exc:  # noqa: BLE001  第三方解析库对脏数据抛出的异常类型不可枚举
        raise ValueError("Excel 文件解析失败，请上传标准的 .xlsx 文件") from exc


def parse_import_file(content: bytes, filename: str) -> tuple[list[dict], list[dict]]:
    """解析导入文件，返回 (合法会员列表, 错误行明细)。

    错误行包含行号、原始手机号与原因，便于前端提示用户修正后重新导入。
    """
    lower = (filename or "").lower()
    if lower.endswith(".csv"):
        raw_rows = _read_csv(content)
    elif lower.endswith((".xlsx", ".xlsm")):
        raw_rows = _read_xlsx(content)
    else:
        raise ValueError("仅支持 .csv 或 .xlsx 文件")

    if len(raw_rows) < 2:
        raise ValueError("文件中没有可导入的数据（需要表头 + 至少一行数据）")

    headers = [str(h) for h in raw_rows[0]]
    mapping = _map_headers(headers)
    if "phone" not in mapping:
        raise ValueError("未识别到手机号列，请确保表头包含“手机号”或“phone”")

    rows: list[dict] = []
    errors: list[dict] = []
    seen: set[str] = set()
    for line_no, raw in enumerate(raw_rows[1:], start=2):
        def get(field: str) -> str:
            idx = mapping.get(field)
            if idx is None or idx >= len(raw):
                return ""
            return str(raw[idx]).strip()

        raw_phone = get("phone")
        phone = normalize_phone(raw_phone)
        if not phone:
            errors.append({"row": line_no, "phone": raw_phone, "reason": "手机号为空"})
            continue
        if not is_valid_phone(phone):
            errors.append({"row": line_no, "phone": raw_phone, "reason": "手机号格式不正确"})
            continue
        if phone in seen:
            errors.append({"row": line_no, "phone": phone, "reason": "文件内手机号重复"})
            continue
        seen.add(phone)
        extra = {}
        used_index = set(mapping.values())
        for index, header in enumerate(headers):
            if index in used_index or index >= len(raw):
                continue
            value = str(raw[index]).strip()
            if value:
                extra[header] = value
        tags = [t.strip() for t in get("tags").replace("，", ",").replace("、", ",").split(",") if t.strip()]
        rows.append(
            {
                "name": get("name")[:50],
                "phone": phone,
                "gender": get("gender")[:10],
                "birthday": get("birthday")[:20],
                "tags": tags,
                "remark": get("remark")[:200],
                "extra": extra,
            }
        )
    return rows, errors
