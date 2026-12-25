"""애플리케이션 Python 소스의 정적 import 순환 및 기반 계층 역참조 검사"""

import ast
import sys
from collections.abc import Iterator
from graphlib import CycleError, TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parents[1]


def module_name(file: Path) -> str:
    """backend 아래 파일 경로를 모듈 이름으로 변환하며 패키지 초기화 파일은 패키지로 식별"""
    parts = file.relative_to(BACKEND_DIR).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def import_targets(node: ast.Import | ast.ImportFrom, package: str) -> list[str]:
    """직접 import와 패키지에서 가져오는 하위 모듈의 전체 이름 반환"""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]

    base = node.module or ""
    if node.level:
        base = resolve_name("." * node.level + base, package)
    return [base, *(f"{base}.{alias.name}" for alias in node.names)]


def startup_imports(node: ast.AST) -> Iterator[ast.Import | ast.ImportFrom]:
    """함수 내부와 타입 검사 전용 블록을 제외한 모듈 초기화 import 순회"""
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        yield node
        return
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return
    children = ast.iter_child_nodes(node)
    if isinstance(node, ast.If) and ast.unparse(node.test) in {"TYPE_CHECKING", "typing.TYPE_CHECKING"}:
        children = iter(node.orelse)
    for child in children:
        yield from startup_imports(child)


def main() -> int:
    """애플리케이션을 실행하지 않고 의존 방향과 순환을 검사한 뒤 CI 종료 코드 반환"""
    modules = {module_name(file): file for file in sorted((BACKEND_DIR / "app").rglob("*.py"))}
    if not modules:
        print("backend/app에서 검사할 소스를 찾을 수 없습니다.", file=sys.stderr)
        return 1

    graph: dict[str, set[str]] = {name: set() for name in modules}
    violations: list[str] = []
    for name, file in modules.items():
        location = file.relative_to(BACKEND_DIR).as_posix()
        package = name if file.name == "__init__.py" else name.rpartition(".")[0]
        tree = ast.parse(file.read_bytes(), filename=location)
        startup = set(startup_imports(tree))
        in_core = name == "app.core" or name.startswith("app.core.")
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for target in import_targets(node, package):
                # 패키지 초기화 파일의 상대 import가 가리키는 현재 패키지는 의존 대상에서 제외
                if target not in modules or (target == name and file.name == "__init__.py"):
                    continue
                if node in startup:
                    graph[name].add(target)
                if in_core and target != "app" and not (target == "app.core" or target.startswith("app.core.")):
                    violations.append(f"{location}:{node.lineno}: 기반 모듈의 상위 계층 참조 {target}")

    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError as error:
        violations.append(f"순환 import: {' -> '.join(error.args[1])}")

    if violations:
        print("\n".join(violations), file=sys.stderr)
        return 1

    print(f"백엔드 모듈 경계 검사 통과 ({len(modules)}개 모듈)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
