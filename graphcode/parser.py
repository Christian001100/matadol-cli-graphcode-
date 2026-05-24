import ast
import re
import os
from pathlib import Path
from typing import Dict, Any, List, Set, Tuple, Optional

class PythonASTScanner(ast.NodeVisitor):
    """AST visitor to extract structural features from Python files."""
    def __init__(self, file_content: str):
        self.file_content = file_content
        self.classes: List[Dict[str, Any]] = []
        self.functions: List[Dict[str, Any]] = []
        self.imports: List[str] = []
        self.calls: List[str] = []
        
        # Scope trackers
        self.current_class: Optional[str] = None
        self.current_function: Optional[str] = None

    def visit_Import(self, node: ast.Import):
        for alias in node.names:
            self.imports.append(alias.name)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom):
        module = node.module if node.module else ""
        for alias in node.names:
            self.imports.append(f"{module}.{alias.name}" if module else alias.name)
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef):
        prev_class = self.current_class
        self.current_class = node.name
        
        methods = []
        docstring = ast.get_docstring(node) or ""
        
        # Find methods
        for child in node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                methods.append(child.name)
                
        self.classes.append({
            "name": node.name,
            "docstring": docstring,
            "methods": methods,
            "line_start": node.lineno,
            "line_end": getattr(node, "end_lineno", node.lineno)
        })
        
        self.generic_visit(node)
        self.current_class = prev_class

    def visit_FunctionDef(self, node: ast.FunctionDef):
        self.visit_any_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
        self.visit_any_function(node)

    def visit_any_function(self, node: Any):
        prev_func = self.current_function
        # Function name in graph includes class scope if nested
        full_name = f"{self.current_class}.{node.name}" if self.current_class else node.name
        self.current_function = full_name
        
        docstring = ast.get_docstring(node) or ""
        self.functions.append({
            "name": full_name,
            "docstring": docstring,
            "line_start": node.lineno,
            "line_end": getattr(node, "end_lineno", node.lineno)
        })
        
        self.generic_visit(node)
        self.current_function = prev_func

    def visit_Call(self, node: ast.Call):
        # Extract function call identifiers
        if isinstance(node.func, ast.Name):
            self.calls.append(node.func.id)
        elif isinstance(node.func, ast.Attribute):
            # E.g., obj.method()
            self.calls.append(node.func.attr)
        self.generic_visit(node)


def parse_python_file(filepath: Path, content: str) -> Dict[str, Any]:
    """Parse a Python source file using AST."""
    try:
        tree = ast.parse(content, filename=str(filepath))
        scanner = PythonASTScanner(content)
        scanner.visit(tree)
        return {
            "path": str(filepath),
            "name": filepath.name,
            "type": "module",
            "classes": scanner.classes,
            "functions": scanner.functions,
            "imports": list(set(scanner.imports)),
            "calls": list(set(scanner.calls)),
            "code_content": content
        }
    except SyntaxError as se:
        # Fallback to simple regex/line scans in case of syntax error (e.g. py2 or broken code)
        return parse_js_ts_file(filepath, content)


def parse_js_ts_file(filepath: Path, content: str) -> Dict[str, Any]:
    """
    Parse a JS/TS/JSX/TSX file using robust regex scanners.
    Extracts imports, classes, functions, and internal calls.
    """
    # 1. Extract Imports
    # Matches:
    #   import { X, Y } from 'pkg'
    #   import * as X from 'pkg'
    #   import X from 'pkg'
    #   import 'pkg'
    #   require('pkg')
    imports = []
    
    import_patterns = [
        r"\bimport\s+(?:[^'\"]+\s+from\s+)?['\"]([^'\"]+)['\"]",
        r"\brequire\s*\(\s*['\"]([^'\"]+)['\"]\s*\)",
        r"\bimport\s*\(\s*['\"]([^'\"]+)['\"]\s*\)"
    ]
    for pattern in import_patterns:
        for match in re.finditer(pattern, content):
            imports.append(match.group(1))
            
    # 2. Extract Classes
    # Matches:
    #   class MyClass
    #   export class MyClass
    classes = []
    class_pattern = r"\bclass\s+([a-zA-Z0-9_\$]+)"
    for match in re.finditer(class_pattern, content):
        classes.append({
            "name": match.group(1),
            "docstring": "",
            "methods": [],
            "line_start": content[:match.start()].count("\n") + 1,
            "line_end": content[:match.end()].count("\n") + 1
        })
        
    # 3. Extract Functions
    # Matches:
    #   function myFunc(...)
    #   const myFunc = (...) =>
    #   const myFunc = function(...)
    #   async function myFunc(...)
    #   myFunc = (...) =>
    functions = []
    
    func_patterns = [
        r"\bfunction\s+([a-zA-Z0-9_\$]+)\s*\(",
        r"\bconst\s+([a-zA-Z0-9_\$]+)\s*=\s*(?:async\s*)?\(.*?\)\s*=>",
        r"\bconst\s+([a-zA-Z0-9_\$]+)\s*=\s*(?:async\s*)?function\s*\(",
        r"\b([a-zA-Z0-9_\$]+)\s*=\s*\(.*?\)\s*=>"
    ]
    
    seen_funcs = set()
    for pattern in func_patterns:
        for match in re.finditer(pattern, content):
            name = match.group(1)
            if name not in seen_funcs:
                seen_funcs.add(name)
                functions.append({
                    "name": name,
                    "docstring": "",
                    "line_start": content[:match.start()].count("\n") + 1,
                    "line_end": content[:match.end()].count("\n") + 1
                })

    # 4. Extract Calls
    # Matches:
    #   myCall(...)
    #   obj.myCall(...)
    # Filters out keywords: if, for, while, catch, switch, import, require, typeof, etc.
    calls = []
    call_pattern = r"\b([a-zA-Z0-9_\$]+)\s*\("
    keywords = {
        "if", "for", "while", "catch", "switch", "import", "require", "typeof",
        "export", "return", "function", "class", "super", "constructor", "delete",
        "expect", "describe", "it", "test", "beforeEach", "afterEach"
    }
    
    for match in re.finditer(call_pattern, content):
        name = match.group(1)
        if name not in keywords:
            calls.append(name)
            
    return {
        "path": str(filepath),
        "name": filepath.name,
        "type": "module",
        "classes": classes,
        "functions": functions,
        "imports": list(set(imports)),
        "calls": list(set(calls)),
        "code_content": content
    }


def parse_php_file(filepath: Path, content: str) -> Dict[str, Any]:
    """Parse PHP source files using robust regex lexical scanners."""
    # 1. Extract Include / Require statements as imports
    imports = []
    import_patterns = [
        r"\b(?:include|require)(?:_once)?\s*\(?\s*['\"]([^'\"]+)['\"]\s*\)?",
        r"\buse\s+([a-zA-Z0-9_\\]+);"
    ]
    for pattern in import_patterns:
        for match in re.finditer(pattern, content):
            imports.append(match.group(1))
            
    # 2. Extract Classes
    classes = []
    class_pattern = r"\bclass\s+([a-zA-Z0-9_]+)"
    for match in re.finditer(class_pattern, content):
        classes.append({
            "name": match.group(1),
            "docstring": "",
            "methods": [],
            "line_start": content[:match.start()].count("\n") + 1,
            "line_end": content[:match.end()].count("\n") + 1
        })
        
    # 3. Extract Functions
    functions = []
    func_pattern = r"\bfunction\s+([a-zA-Z0-9_]+)\s*\("
    for match in re.finditer(func_pattern, content):
        functions.append({
            "name": match.group(1),
            "docstring": "",
            "line_start": content[:match.start()].count("\n") + 1,
            "line_end": content[:match.end()].count("\n") + 1
        })
        
    # 4. Extract Calls
    calls = []
    call_pattern = r"\b([a-zA-Z0-9_]+)\s*\("
    keywords = {
        "if", "for", "while", "foreach", "switch", "catch", "array", "isset", 
        "empty", "echo", "exit", "die", "print", "include", "require", 
        "include_once", "require_once", "list", "eval"
    }
    for match in re.finditer(call_pattern, content):
        name = match.group(1)
        if name not in keywords:
            calls.append(name)
            
    return {
        "path": str(filepath),
        "name": filepath.name,
        "type": "module",
        "classes": classes,
        "functions": functions,
        "imports": list(set(imports)),
        "calls": list(set(calls)),
        "code_content": content
    }


def parse_java_file(filepath: Path, content: str) -> Dict[str, Any]:
    """Parse Java source files using robust regex lexical scanners."""
    # 1. Extract package imports
    imports = []
    import_pattern = r"\bimport\s+(?:static\s+)?([a-zA-Z0-9_\.]+);"
    for match in re.finditer(import_pattern, content):
        imports.append(match.group(1))
        
    # 2. Extract Classes
    classes = []
    class_pattern = r"\b(?:class|interface|enum)\s+([a-zA-Z0-9_]+)"
    for match in re.finditer(class_pattern, content):
        classes.append({
            "name": match.group(1),
            "docstring": "",
            "methods": [],
            "line_start": content[:match.start()].count("\n") + 1,
            "line_end": content[:match.end()].count("\n") + 1
        })
        
    # 3. Extract Methods
    functions = []
    # Match public/private/protected specifiers followed by an optional generic/type signature and method name
    method_pattern = r"\b(?:public|private|protected|static)\s+(?:[a-zA-Z0-9_<>\[\]]+\s+)?([a-zA-Z0-9_]+)\s*\("
    seen_methods = set()
    keywords = {"if", "for", "while", "switch", "catch", "synchronized", "new", "super", "this", "return", "throw", "assert"}
    for match in re.finditer(method_pattern, content):
        name = match.group(1)
        if name not in seen_methods and name not in keywords:
            seen_methods.add(name)
            functions.append({
                "name": name,
                "docstring": "",
                "line_start": content[:match.start()].count("\n") + 1,
                "line_end": content[:match.end()].count("\n") + 1
            })
            
    # 4. Extract Calls
    calls = []
    call_pattern = r"\b([a-zA-Z0-9_]+)\s*\("
    for match in re.finditer(call_pattern, content):
        name = match.group(1)
        if name not in keywords:
            calls.append(name)
            
    return {
        "path": str(filepath),
        "name": filepath.name,
        "type": "module",
        "classes": classes,
        "functions": functions,
        "imports": list(set(imports)),
        "calls": list(set(calls)),
        "code_content": content
    }


def parse_file(filepath: Path) -> Optional[Dict[str, Any]]:
    """Parse a file based on extension and return its structural representation."""
    if not filepath.exists() or filepath.is_dir():
        return None
        
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
    except Exception:
        return None
        
    suffix = filepath.suffix.lower()
    if suffix == ".py":
        return parse_python_file(filepath, content)
    elif suffix in (".js", ".ts", ".jsx", ".tsx"):
        return parse_js_ts_file(filepath, content)
    elif suffix in (".php", ".inc"):
        return parse_php_file(filepath, content)
    elif suffix == ".java":
        return parse_java_file(filepath, content)
        
    return None


def index_codebase_directory(directory_path: str) -> Tuple[int, int]:
    """
    Expose directory codebase structural topological indexing wrapper API.
    Initializes SQLite tables and builds topological directed dependency graphs.
    """
    from graphcode.db import init_db
    from graphcode.analyzer import run_analysis_and_store
    
    root_path = Path(directory_path).resolve()
    init_db()
    return run_analysis_and_store(root_path)
