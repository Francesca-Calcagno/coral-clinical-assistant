import ast
from pathlib import Path
import unittest


class TestMainRoutes(unittest.TestCase):
    def test_query_stream_route_exists(self):
        source = Path("app/main.py").read_text(encoding="utf-8")
        tree = ast.parse(source)

        route_paths = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue

            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr == "get"
                    and decorator.args
                    and isinstance(decorator.args[0], ast.Constant)
                ):
                    route_paths.append(decorator.args[0].value)

        self.assertIn("/query/stream", route_paths)


if __name__ == "__main__":
    unittest.main()
