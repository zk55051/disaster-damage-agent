"""Fail closed before opening either case storage root."""

from pathlib import Path

from ddagent.config import GatewayConfig, PathsConfig
from ddagent.product.cases import _local_path


def _configured_root(path: Path) -> Path:
    parent, parts = Path.cwd(), list(path.parts)
    while parts and parts[0] == "..":
        parent = parent.parent
        parts.pop(0)
    return _local_path(parent.joinpath(*parts))


def validate_product(config: GatewayConfig, paths: PathsConfig) -> tuple[Path, Path]:
    if (config.server.host != "127.0.0.1" or config.auth.admin_allow_remote
            or not config.demo.enabled or config.demo.task_ids or config.group_profiles.DEMO != "base"):
        raise ValueError("产品网关须使用本机监听、独立案例登记和 DEMO/base")
    if config.server.public_base_url.rstrip("/") != f"http://127.0.0.1:{config.server.port}":
        raise ValueError("报告地址须为网关的本机 HTTP 地址")
    registry = _configured_root(config.product.registry_root)
    runtime = _configured_root(config.product.runtime_root)
    def overlaps(left, right):
        return left.is_relative_to(right) or right.is_relative_to(left)
    benchmark = [getattr(paths, key).resolve() for key in type(paths).model_fields]
    if (overlaps(registry, runtime) or any(overlaps(root, other) for root in (registry, runtime)
                                          for other in benchmark)):
        raise ValueError("案例登记、运行目录与基准资源须分别存放")
    return registry, runtime
