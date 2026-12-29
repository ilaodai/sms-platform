#!/usr/bin/env python3
"""多租户短信平台读接口压测脚本（仅使用标准库 + 已安装的 httpx）。

设计原则：
1. 只压读接口与「仅计算、不落库」的 /api/console/estimate，避免产生发送、扣费与业务数据；
2. 登录限流为同 IP 每分钟 20 次，脚本只登录一次并复用 token，遇到 401 才用锁串行刷新一次；
3. 线程池闭合模型（closed-loop）：固定并发数持续打满指定时长，按路径统计 QPS 与分位延迟。

用法示例：
    python3 scripts/load_test.py --concurrency 10 --duration 20
    python3 scripts/load_test.py --token "$SMS_TOKEN" --json
    python3 scripts/load_test.py --path /api/console/members --path POST:/api/console/estimate
"""

import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

# 默认读取接口：企业控制台常用列表与看板
DEFAULT_PATHS = [
    "/api/console/members",
    "/api/console/messages",
    "/api/console/reports/overview",
    "/api/console/dashboard",
    "/api/console/campaigns",
    "POST:/api/console/estimate",
]

# 管理端只读接口：仅在拿到管理员 token 时默认加入
ADMIN_DEFAULT_PATHS = [
    "/api/admin/monitor",
    "/api/admin/screen",
    "/api/admin/dashboard",
]

# 允许压测的写方法路径白名单：estimate 仅做收件人与费用试算，不写库
SAFE_POST_PATHS = {"/api/console/estimate"}

# estimate 使用手输号码，_collect_candidates 只在内存中构造 Member，不会插入数据库
ESTIMATE_BODY = {
    "content": "【压测】您的验证码为 123456，5 分钟内有效，请勿泄露。",
    "recipient": {"phones": ["13800000001", "13800000002", "13800000003"]},
}

DEMO_USER = ("demo", "demo123")
ADMIN_USER = ("admin", "admin123")


def percentile(values, ratio):
    """线性插值分位数，与后端 observability.percentile 口径保持一致。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * ratio
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return float(ordered[low] + (ordered[high] - ordered[low]) * (position - low))


def parse_path(raw):
    """解析 --path：支持 "GET:路径" 与 "POST:路径"，缺省为 GET。"""
    text = raw.strip()
    method = "GET"
    if ":" in text:
        head, tail = text.split(":", 1)
        if head.strip().upper() in ("GET", "POST"):
            method = head.strip().upper()
            text = tail.strip()
    if not text.startswith("/"):
        raise SystemExit(f"路径必须以 / 开头：{raw}")
    if method == "POST" and text not in SAFE_POST_PATHS:
        raise SystemExit(
            f"为避免破坏数据，脚本仅允许对 {sorted(SAFE_POST_PATHS)} 发起 POST，收到：{text}"
        )
    return {"method": method, "path": text}


class AuthState:
    """token 容器：只登录一次，401 时加锁串行刷新，避免触发登录限流。"""

    def __init__(self, base, user_token, admin_token):
        self.base = base
        self.tokens = {"user": user_token or "", "admin": admin_token or ""}
        self.sources = {
            "user": "provided" if user_token else "none",
            "admin": "provided" if admin_token else "none",
        }
        self._lock = threading.Lock()
        self._refreshed = {"user": False, "admin": False}

    def get(self, kind):
        return self.tokens.get(kind, "")

    def login(self, kind):
        """按角色登录一次；登录接口有同 IP 每分钟 20 次限制，故只在此处调用。"""
        username, password = DEMO_USER if kind == "user" else ADMIN_USER
        try:
            with httpx.Client(base_url=self.base, timeout=10.0) as client:
                resp = client.post(
                    "/api/auth/login", json={"username": username, "password": password}
                )
        except httpx.HTTPError as exc:
            raise SystemExit(f"{kind} 登录失败（网络异常）：{exc}") from exc
        if resp.status_code != 200:
            raise SystemExit(
                f"{kind} 登录失败：HTTP {resp.status_code} {resp.text[:200]}"
                f"（登录限流为同 IP 每分钟 20 次，请稍后重试或直接传 --token）"
            )
        token = resp.json().get("token") or ""
        if not token:
            raise SystemExit(f"{kind} 登录响应缺少 token")
        self.tokens[kind] = token
        self.sources[kind] = "login"
        return token

    def refresh(self, kind):
        """401 时刷新一次；并发线程只允许首个线程真正登录，其余复用结果。"""
        with self._lock:
            if self._refreshed[kind]:
                return self.tokens.get(kind, "")
            self._refreshed[kind] = True
            return self.login(kind)


def build_specs(args, auth):
    """确定本次压测的请求集合：--path 优先，否则使用默认读接口组合。

    没有管理员 token 时自动剔除管理端路径并提示，避免把 401 混进成功率统计。
    """
    if args.path:
        specs = [parse_path(item) for item in args.path]
    else:
        specs = [parse_path(item) for item in DEFAULT_PATHS]
        specs += [parse_path(item) for item in ADMIN_DEFAULT_PATHS]
    kept = []
    for spec in specs:
        # 企业接口用企业 token，管理端接口用管理员 token
        spec["auth"] = "admin" if spec["path"].startswith("/api/admin/") else "user"
        spec["body"] = ESTIMATE_BODY if spec["method"] == "POST" else None
        if spec["auth"] == "admin" and not auth.get("admin"):
            print(f"警告：缺少管理员 token，跳过 {spec['path']}", file=sys.stderr)
            continue
        kept.append(spec)
    if not kept:
        raise SystemExit("没有可压测的接口，请检查 --path 或 token")
    return kept


def run_worker(specs, offset, base, auth, deadline, collector, collector_lock, timeout):
    """单个压测线程：按 spec 轮转发请求直到截止时间，结束后一次性合并统计。"""
    local = {
        spec["path"]: {"durations": [], "status": {}, "errors": []} for spec in specs
    }
    headers = {"Accept": "application/json", "Connection": "keep-alive"}
    # 每个线程独立连接池，减少跨线程锁竞争
    limits = httpx.Limits(max_connections=8, max_keepalive_connections=8)
    with httpx.Client(base_url=base, timeout=timeout, limits=limits, headers=headers) as client:
        index = offset
        while time.perf_counter() < deadline:
            spec = specs[index % len(specs)]
            index += 1
            bucket = local[spec["path"]]
            token = auth.get(spec["auth"])
            request_headers = {"Authorization": f"Bearer {token}"} if token else {}
            started = time.perf_counter()
            try:
                if spec["method"] == "POST":
                    resp = client.post(spec["path"], json=spec["body"], headers=request_headers)
                else:
                    resp = client.get(spec["path"], headers=request_headers)
                if resp.status_code == 401:
                    # token 失效：串行刷新一次后重试，仍失败则计入错误
                    new_token = auth.refresh(spec["auth"])
                    if new_token:
                        request_headers["Authorization"] = f"Bearer {new_token}"
                        if spec["method"] == "POST":
                            resp = client.post(
                                spec["path"], json=spec["body"], headers=request_headers
                            )
                        else:
                            resp = client.get(spec["path"], headers=request_headers)
                elapsed_ms = (time.perf_counter() - started) * 1000
                bucket["durations"].append(elapsed_ms)
                bucket["status"][resp.status_code] = bucket["status"].get(resp.status_code, 0) + 1
                if resp.status_code >= 400 and len(bucket["errors"]) < 3:
                    bucket["errors"].append(
                        {"status": resp.status_code, "body": resp.text[:200]}
                    )
            except Exception as exc:  # noqa: BLE001  网络异常同样计入失败样本
                elapsed_ms = (time.perf_counter() - started) * 1000
                bucket["durations"].append(elapsed_ms)
                key = f"EXC:{type(exc).__name__}"
                bucket["status"][key] = bucket["status"].get(key, 0) + 1
                if len(bucket["errors"]) < 3:
                    bucket["errors"].append({"status": key, "body": str(exc)[:200]})

    with collector_lock:
        for path, data in local.items():
            target = collector.setdefault(
                path, {"durations": [], "status": {}, "errors": []}
            )
            target["durations"].extend(data["durations"])
            for code, count in data["status"].items():
                target["status"][code] = target["status"].get(code, 0) + count
            for sample in data["errors"]:
                if len(target["errors"]) >= 3:
                    break
                target["errors"].append(sample)


def summarize(specs, collector, elapsed):
    """把原始采样整理成每路径指标（QPS、成功率、p50/p95/p99/max）。"""
    rows = []
    total_count = 0
    total_ok = 0
    total_durations = []
    for spec in specs:
        data = collector.get(spec["path"], {"durations": [], "status": {}, "errors": []})
        durations = data["durations"]
        count = len(durations)
        ok = sum(
            value
            for key, value in data["status"].items()
            if isinstance(key, int) and 200 <= key < 400
        )
        total_count += count
        total_ok += ok
        total_durations.extend(durations)
        rows.append(
            {
                "method": spec["method"],
                "path": spec["path"],
                "requests": count,
                "qps": round(count / elapsed, 2) if elapsed > 0 else 0.0,
                "success_rate": round(ok / count * 100, 2) if count else 0.0,
                "p50_ms": round(percentile(durations, 0.50), 2),
                "p95_ms": round(percentile(durations, 0.95), 2),
                "p99_ms": round(percentile(durations, 0.99), 2),
                "max_ms": round(max(durations), 2) if durations else 0.0,
                "status_codes": {str(key): value for key, value in sorted(
                    data["status"].items(), key=lambda item: str(item[0])
                )},
                "error_samples": data["errors"][:3],
            }
        )
    summary = {
        "requests": total_count,
        "qps": round(total_count / elapsed, 2) if elapsed > 0 else 0.0,
        "success_rate": round(total_ok / total_count * 100, 2) if total_count else 0.0,
        "errors": total_count - total_ok,
        "p50_ms": round(percentile(total_durations, 0.50), 2),
        "p95_ms": round(percentile(total_durations, 0.95), 2),
        "p99_ms": round(percentile(total_durations, 0.99), 2),
        "max_ms": round(max(total_durations), 2) if total_durations else 0.0,
    }
    return rows, summary


def print_table(result):
    """终端表格：列宽按中文宽度粗略对齐，便于粘贴到汇报。"""
    header = f"{'方法':<5}{'路径':<34}{'请求':>7}{'QPS':>8}{'成功率':>9}{'p50':>9}{'p95':>9}{'p99':>9}{'max':>9}"
    print(header)
    print("-" * len(header))
    for row in result["paths"]:
        path = row["path"]
        if len(path) > 32:
            path = path[:29] + "..."
        print(
            f"{row['method']:<5}{path:<34}{row['requests']:>7}{row['qps']:>8.2f}"
            f"{row['success_rate']:>8.2f}%{row['p50_ms']:>9.1f}{row['p95_ms']:>9.1f}"
            f"{row['p99_ms']:>9.1f}{row['max_ms']:>9.1f}"
        )
    summary = result["summary"]
    print("-" * len(header))
    print(
        f"合计 {summary['requests']} 次请求，总 QPS {summary['qps']:.2f}，"
        f"成功率 {summary['success_rate']:.2f}%，p95 {summary['p95_ms']:.1f}ms，"
        f"耗时 {result['elapsed_s']:.1f}s，并发 {result['concurrency']}"
    )
    for row in result["paths"]:
        if row["error_samples"]:
            sample = row["error_samples"][0]
            print(f"  ! {row['path']} 失败样例：{sample['status']} {sample['body'][:120]}")


def main():
    parser = argparse.ArgumentParser(description="短信平台读接口压测（只读 + estimate 试算）")
    parser.add_argument("--base", default=os.getenv("SMS_BASE", "http://127.0.0.1:8000"))
    parser.add_argument("--token", default=os.getenv("SMS_TOKEN", ""), help="企业账号 token")
    parser.add_argument(
        "--admin-token", default=os.getenv("SMS_ADMIN_TOKEN", ""), help="管理员 token"
    )
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--duration", type=float, default=30.0, help="压测时长（秒）")
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="单请求超时（秒）：过小会频繁断开连接，服务端可能残留未释放的会话",
    )
    parser.add_argument(
        "--path",
        action="append",
        default=None,
        help="可重复，支持 GET 与 POST:路径（POST 仅允许 estimate）",
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = parser.parse_args()

    if args.concurrency < 1:
        raise SystemExit("--concurrency 必须大于 0")
    if args.duration <= 0:
        raise SystemExit("--duration 必须大于 0")

    base = args.base.rstrip("/")
    auth = AuthState(base, args.token, args.admin_token)

    # 未提供 token 时自行登录一次并复用；管理端按需登录，避免多消耗登录配额
    if not auth.get("user"):
        auth.login("user")
    if not auth.get("admin"):
        admin_paths = args.path or ADMIN_DEFAULT_PATHS
        need_admin = any(
            str(item).split(":", 1)[-1].strip().startswith("/api/admin/") for item in admin_paths
        )
        if need_admin:
            try:
                auth.login("admin")
            except SystemExit as exc:
                print(f"警告：{exc}，本次跳过管理端接口", file=sys.stderr)

    specs = build_specs(args, auth)

    collector = {}
    collector_lock = threading.Lock()
    started_at = time.strftime("%Y-%m-%d %H:%M:%S")
    started = time.perf_counter()
    deadline = started + args.duration
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = [
            pool.submit(
                run_worker,
                specs,
                worker_id,
                base,
                auth,
                deadline,
                collector,
                collector_lock,
                args.timeout,
            )
            for worker_id in range(args.concurrency)
        ]
        for future in futures:
            future.result()
    elapsed = time.perf_counter() - started

    rows, summary = summarize(specs, collector, elapsed)
    result = {
        "base": base,
        "concurrency": args.concurrency,
        "duration_s": args.duration,
        "started_at": started_at,
        "elapsed_s": round(elapsed, 2),
        "auth": {
            "user": auth.sources["user"],
            "admin": auth.sources["admin"],
        },
        "summary": summary,
        "paths": rows,
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_table(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
