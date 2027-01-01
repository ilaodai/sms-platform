"""文件存储抽象：本地磁盘（local）与阿里云对象存储 OSS（oss）。

为什么抽象：素材图片与导出文件原先直接写在容器磁盘（data/materials、data/exports），
容器重新部署即丢失。这里统一成「按 key 存取二进制」的接口，本地开发继续落磁盘，
生产可切到 OSS。

环境变量（见 .env.example）：
    STORAGE_BACKEND=local|oss                 默认 local
    OSS_ENDPOINT=oss-cn-hangzhou.aliyuncs.com OSS 访问域名
    OSS_BUCKET=my-bucket                      存储桶名
    OSS_ACCESS_KEY_ID / OSS_ACCESS_KEY_SECRET 访问密钥（建议用 RAM 子账号最小权限）
    OSS_PREFIX=sms/                           对象键前缀，默认 sms/

统一接口：
    save(key, data) -> str   写入并返回可访问标识（local 返回相对 key，oss 返回对象键）
    load(key) -> bytes       读取，对象不存在抛 StorageMissing
    delete(key)              删除（存在与否都安全）
    exists(key) -> bool      是否存在
    public_url(key) -> str|None  可直接访问的 URL；local 返回 None（仍走带鉴权的下载接口）
"""

import logging
import os
from pathlib import Path

logger = logging.getLogger("sms.storage")

# 命名空间：OSS 模式下用于区分不同业务的对象键前缀，local 模式下天然由目录隔离
MATERIALS_NAMESPACE = "materials"
EXPORTS_NAMESPACE = "exports"

BACKEND_LOCAL = "local"
BACKEND_OSS = "oss"

DEFAULT_OSS_PREFIX = "sms/"


class StorageError(RuntimeError):
    """存储层错误（配置缺失、SDK 未安装、读写失败等），消息为中文，可直接展示给运维。"""


class StorageMissing(StorageError):
    """目标对象不存在：调用方据此返回 404，而不是 500。"""


def backend_name() -> str:
    """当前存储后端；每次调用都读环境变量，便于测试与运行期切换。"""
    return (os.getenv("STORAGE_BACKEND") or BACKEND_LOCAL).strip().lower() or BACKEND_LOCAL


class LocalStorage:
    """本地磁盘后端：key 是存储根目录下的相对路径（如 3/ab12.png）。"""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        root = self.root.resolve()
        path = (root / key).resolve()
        # 数据库里的 key 由服务端生成，这里仍然兜底一次，防止 ../ 之类的路径穿越
        if not path.is_relative_to(root):
            raise StorageError(f"非法的存储键：{key}")
        return path

    def save(self, key: str, data: bytes) -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def load(self, key: str) -> bytes:
        path = self._path(key)
        try:
            return path.read_bytes()
        except FileNotFoundError as exc:
            raise StorageMissing(f"文件不存在：{key}") from exc

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except StorageError:
            logger.warning("忽略非法存储键的删除请求：%s", key)

    def exists(self, key: str) -> bool:
        try:
            return self._path(key).is_file()
        except StorageError:
            return False

    def public_url(self, key: str) -> str | None:
        # 本地文件不对外暴露静态地址，素材/导出仍由带鉴权的接口读取
        return None


class OSSStorage:
    """阿里云 OSS 后端：用 oss2 官方 SDK，未安装或未配置时抛中文错误。

    oss2 在函数内延迟导入：local 模式的部署与回归测试不需要安装它。
    """

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace
        self.endpoint = (os.getenv("OSS_ENDPOINT") or "").strip()
        self.bucket_name = (os.getenv("OSS_BUCKET") or "").strip()
        self.access_key_id = (os.getenv("OSS_ACCESS_KEY_ID") or "").strip()
        self.access_key_secret = (os.getenv("OSS_ACCESS_KEY_SECRET") or "").strip()
        prefix = (os.getenv("OSS_PREFIX") or DEFAULT_OSS_PREFIX).strip()
        if prefix and not prefix.endswith("/"):
            prefix += "/"
        self.prefix = prefix
        self._bucket = None

    def _client(self):
        """懒加载 oss2.Bucket：配置缺失或 SDK 未安装时给出明确中文错误。"""
        if self._bucket is not None:
            return self._bucket
        missing = [
            name
            for name, value in (
                ("OSS_ENDPOINT", self.endpoint),
                ("OSS_BUCKET", self.bucket_name),
                ("OSS_ACCESS_KEY_ID", self.access_key_id),
                ("OSS_ACCESS_KEY_SECRET", self.access_key_secret),
            )
            if not value
        ]
        if missing:
            raise StorageError(
                "STORAGE_BACKEND=oss 但缺少环境变量：" + "、".join(missing) + "（见 .env.example）"
            )
        try:
            import oss2  # 延迟导入：local 模式无需该依赖
        except ImportError as exc:
            raise StorageError(
                "STORAGE_BACKEND=oss 需要阿里云 OSS SDK，当前环境未安装 oss2："
                "请执行 pip install 'oss2>=2.18'"
            ) from exc
        endpoint = self.endpoint
        if not endpoint.startswith(("http://", "https://")):
            endpoint = "https://" + endpoint
        self._bucket = oss2.Bucket(
            oss2.Auth(self.access_key_id, self.access_key_secret), endpoint, self.bucket_name
        )
        return self._bucket

    def _object_key(self, key: str) -> str:
        return f"{self.prefix}{self.namespace}/{key.lstrip('/')}"

    def save(self, key: str, data: bytes) -> str:
        object_key = self._object_key(key)
        try:
            self._client().put_object(object_key, data)
        except StorageError:
            raise
        except Exception as exc:  # noqa: BLE001  SDK 异常种类多，统一转成中文错误
            raise StorageError(f"上传到 OSS 失败（{object_key}）：{exc}") from exc
        return object_key

    def load(self, key: str) -> bytes:
        object_key = self._object_key(key)
        try:
            return self._client().get_object(object_key).read()
        except StorageError:
            raise
        except Exception as exc:  # noqa: BLE001
            if _is_not_found(exc):
                raise StorageMissing(f"OSS 对象不存在：{object_key}") from exc
            raise StorageError(f"从 OSS 读取失败（{object_key}）：{exc}") from exc

    def delete(self, key: str) -> None:
        object_key = self._object_key(key)
        try:
            self._client().delete_object(object_key)
        except StorageError:
            raise
        except Exception as exc:  # noqa: BLE001
            if _is_not_found(exc):
                return
            raise StorageError(f"删除 OSS 对象失败（{object_key}）：{exc}") from exc

    def exists(self, key: str) -> bool:
        object_key = self._object_key(key)
        try:
            return bool(self._client().object_exists(object_key))
        except StorageError:
            raise
        except Exception as exc:  # noqa: BLE001
            if _is_not_found(exc):
                return False
            raise StorageError(f"检查 OSS 对象失败（{object_key}）：{exc}") from exc

    def public_url(self, key: str) -> str | None:
        if not self.bucket_name or not self.endpoint:
            return None
        host = self.endpoint.split("://", 1)[-1].rstrip("/")
        return f"https://{self.bucket_name}.{host}/{self._object_key(key)}"


def _is_not_found(exc: Exception) -> bool:
    """识别 OSS 的 404：SDK 抛 NoSuchKey，其他封装抛 status == 404 的异常。"""
    if exc.__class__.__name__ in {"NoSuchKey", "NoSuchObject"}:
        return True
    return getattr(exc, "status", None) == 404


def get_storage(local_dir: Path, namespace: str):
    """按 STORAGE_BACKEND 返回存储实现。

    local 模式使用调用方给定的本地根目录（保持现有路径与测试行为不变）；
    oss 模式忽略本地目录，按 namespace 划分对象键前缀。
    """
    name = backend_name()
    if name == BACKEND_LOCAL:
        return LocalStorage(local_dir)
    if name == BACKEND_OSS:
        return OSSStorage(namespace)
    raise StorageError(
        f"不支持的 STORAGE_BACKEND：{name}（可选值：{BACKEND_LOCAL} / {BACKEND_OSS}）"
    )
