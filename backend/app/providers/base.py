from dataclasses import dataclass


@dataclass
class SendResult:
    success: bool
    provider_msg_id: str = ""
    error_code: str = ""
    error_msg: str = ""


class BaseProvider:
    """短信通道适配器基类。

    新增通道只需继承本类并在 registry 注册，后台即可选择；
    通道参数通过 fields 描述，管理后台会自动渲染配置表单。
    """

    code: str = ""
    name: str = ""
    description: str = ""
    fields: list[dict] = []
    # 是否要求正文自带【签名】前缀（如漫道）；引擎会在下发前按任务签名自动补回
    needs_signature_prefix: bool = False

    async def send(self, phone: str, content: str, config: dict) -> SendResult:
        raise NotImplementedError

    @classmethod
    def meta(cls) -> dict:
        return {
            "code": cls.code,
            "name": cls.name,
            "description": cls.description,
            "fields": cls.fields,
        }


def field(key: str, label: str, type: str = "text", required: bool = True, **extra) -> dict:
    data = {"key": key, "label": label, "type": type, "required": required}
    data.update(extra)
    return data


registry: dict[str, BaseProvider] = {}


def register(provider_cls):
    registry[provider_cls.code] = provider_cls()
    return provider_cls


def get_provider(code: str) -> BaseProvider:
    from . import aliyun, generic, mandao, mock, tencent  # noqa: F401  确保适配器注册

    provider = registry.get(code)
    if not provider:
        raise ValueError(f"未找到短信通道适配器: {code}")
    return provider


def list_providers() -> list[dict]:
    from . import aliyun, generic, mandao, mock, tencent  # noqa: F401

    return [p.meta() for p in registry.values()]
