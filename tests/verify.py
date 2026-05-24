import os
import shutil
import tempfile
import unittest
from pathlib import Path
import networkx as nx

from graphcode.parser import parse_file
from graphcode.analyzer import build_topology, compress_topology, run_analysis_and_store
from graphcode.db import init_db, save_graph_to_db, load_graph_from_db, clear_db, DB_FILE, get_db_connection
from graphcode.auth import save_auth, load_auth, purge_auth, AUTH_FILE

class TestGraphCode(unittest.TestCase):
    def setUp(self):
        # Create a temporary directory for code workspace
        self.test_dir = Path(tempfile.mkdtemp())
        
        # Isolate database path to prevent overwriting active developer configurations
        import graphcode.db
        self.original_db_file = graphcode.db.DB_FILE
        graphcode.db.DB_FILE = self.test_dir / "graph.db"
        
        # Define mock Python files
        self.py_file_1 = self.test_dir / "math_utils.py"
        self.py_file_1.write_text("""
def add(a, b):
    \"\"\"Add two numbers.\"\"\"
    return a + b

def multiply(a, b):
    \"\"\"Multiply two numbers.\"\"\"
    return a * b

class Calculator:
    \"\"\"A simple calculator class.\"\"\"
    def __init__(self):
        pass
        
    def compute(self, x):
        return add(x, 10)
""", encoding="utf-8")

        self.py_file_2 = self.test_dir / "main.py"
        self.py_file_2.write_text("""
from math_utils import add, Calculator

def main():
    calc = Calculator()
    res = calc.compute(5)
    print(res)
    
if __name__ == "__main__":
    main()
""", encoding="utf-8")

        # Define mock Javascript/Typescript files
        self.js_file = self.test_dir / "helper.ts"
        self.js_file.write_text("""
import { fetchdata } from './api';

export class Helper {
    constructor() {}
    
    async run() {
        const data = await fetchdata();
        console.log(data);
    }
}

export function log(msg) {
    console.log(msg);
}
""", encoding="utf-8")

        # Define mock PHP files
        self.php_file = self.test_dir / "index.php"
        self.php_file.write_text("""
<?php
require_once 'db.php';
use App\\Models\\User;

class UserProfile {
    // profile info
}

function renderProfile($userId) {
    $db = connectDb();
    $user = User::find($userId);
    echo $user->getName();
}
""", encoding="utf-8")

        # Define mock Java files
        self.java_file = self.test_dir / "AppController.java"
        self.java_file.write_text("""
package com.example;
import java.util.List;
import static com.example.Utils.log;

public class AppController {
    public void executeTask() {
        List<String> items = getItems();
        processItems(items);
        log("Done");
    }
}
""", encoding="utf-8")

    def tearDown(self):
        # Restore the original DB file path
        import graphcode.db
        graphcode.db.DB_FILE = self.original_db_file
        
        # Remove temporary workspace
        shutil.rmtree(self.test_dir)

    def test_parser_python(self):
        """Verify the Python AST parser correctly extracts classes, methods, imports, and calls."""
        parsed = parse_file(self.py_file_1)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["name"], "math_utils.py")
        
        # Functions check
        func_names = {f["name"] for f in parsed["functions"]}
        self.assertIn("add", func_names)
        self.assertIn("multiply", func_names)
        self.assertIn("Calculator.compute", func_names)
        
        # Classes check
        class_names = {c["name"] for c in parsed["classes"]}
        self.assertIn("Calculator", class_names)
        
        # Calls check (Calculator.compute calls add)
        self.assertIn("add", parsed["calls"])

    def test_parser_js_ts(self):
        """Verify the Lexical JS/TS parser correctly extracts classes, methods, imports, and calls."""
        parsed = parse_file(self.js_file)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["name"], "helper.ts")
        
        # Imports check
        self.assertIn("./api", parsed["imports"])
        
        # Class check
        class_names = {c["name"] for c in parsed["classes"]}
        self.assertIn("Helper", class_names)
        
        # Function check
        func_names = {f["name"] for f in parsed["functions"]}
        self.assertIn("log", func_names)
        
        # Calls check
        self.assertIn("fetchdata", parsed["calls"])

    def test_parser_php(self):
        """Verify PHP lexical parser correctly extracts imports, classes, functions, and calls."""
        parsed = parse_file(self.php_file)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["name"], "index.php")
        
        # Imports check
        self.assertIn("db.php", parsed["imports"])
        self.assertIn("App\\Models\\User", parsed["imports"])
        
        # Class check
        class_names = {c["name"] for c in parsed["classes"]}
        self.assertIn("UserProfile", class_names)
        
        # Function check
        func_names = {f["name"] for f in parsed["functions"]}
        self.assertIn("renderProfile", func_names)
        
        # Calls check
        self.assertIn("connectDb", parsed["calls"])

    def test_parser_java(self):
        """Verify Java lexical parser correctly extracts imports, classes, methods, and calls."""
        parsed = parse_file(self.java_file)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["name"], "AppController.java")
        
        # Imports check
        self.assertIn("java.util.List", parsed["imports"])
        self.assertIn("com.example.Utils.log", parsed["imports"])
        
        # Class check
        class_names = {c["name"] for c in parsed["classes"]}
        self.assertIn("AppController", class_names)
        
        # Function/Method check
        func_names = {f["name"] for f in parsed["functions"]}
        self.assertIn("executeTask", func_names)
        
        # Calls check
        self.assertIn("getItems", parsed["calls"])
        self.assertIn("processItems", parsed["calls"])
        self.assertIn("log", parsed["calls"])

    def test_topology_and_clustering(self):
        """Verify graph building, import resolution, and clustering compression."""
        parsed_files = [
            parse_file(self.py_file_1),
            parse_file(self.py_file_2)
        ]
        
        # Filter None
        parsed_files = [p for p in parsed_files if p is not None]
        
        # Build graph
        G = build_topology(parsed_files)
        
        # Verify nodes exist
        self.assertTrue(G.has_node(str(self.py_file_1)))
        self.assertTrue(G.has_node(str(self.py_file_2)))
        
        # Verify specific defines edges
        self.assertTrue(G.has_edge(str(self.py_file_1), f"{self.py_file_1}::add"))
        
        # Verify import edges between modules
        self.assertTrue(G.has_edge(str(self.py_file_2), str(self.py_file_1)))

    def test_db_storage(self):
        """Verify SQLite save and load transaction cycles."""
        init_db()
        
        nodes = [
            {"id": "node1", "name": "n1", "path": "p1", "type": "module", "dense_summary": "summary1", "code_content": "code1"},
            {"id": "node2", "name": "n2", "path": "p2", "type": "function", "dense_summary": "summary2", "code_content": "code2"}
        ]
        edges = [("node1", "node2", "defines")]
        metadata = {"test_key": "test_value"}
        
        save_graph_to_db(nodes, edges, metadata)
        
        loaded_nodes, loaded_edges, loaded_meta = load_graph_from_db()
        
        self.assertEqual(len(loaded_nodes), 2)
        self.assertEqual(len(loaded_edges), 1)
        self.assertEqual(loaded_meta["test_key"], "test_value")
        
        # Node attributes check
        node_map = {n["id"]: n for n in loaded_nodes}
        self.assertEqual(node_map["node1"]["name"], "n1")
        self.assertEqual(node_map["node1"]["code_content"], "code1")

    def test_auth_persistence(self):
        """Verify config storage credentials write and read permissions."""
        original_auth = load_auth()
        try:
            test_config = {"active_provider": "gemini", "gemini_api_key": "test_key_123"}
            save_auth(test_config)
            
            loaded = load_auth()
            self.assertEqual(loaded["active_provider"], "gemini")
            self.assertEqual(loaded["gemini_api_key"], "test_key_123")
            
            # File permission check (owner read/write only: i.e. 0o600 or 0o100600 in octal stat)
            file_stat = os.stat(AUTH_FILE)
            mode = file_stat.st_mode & 0o777
            self.assertEqual(mode, 0o600)
        finally:
            # Restore original auth if present, or purge
            if original_auth:
                save_auth(original_auth)
            else:
                purge_auth()

    def test_generate_graph_html(self):
        """Verify codebase topology interactive HTML generation."""
        # Initialize isolated DB and fill with mock data
        init_db()
        nodes = [
            {"id": "node1", "name": "n1", "path": "p1", "type": "module", "dense_summary": "summary1", "code_content": "code1"},
            {"id": "node2", "name": "n2", "path": "p2", "type": "class", "dense_summary": "summary2", "code_content": "code2"},
            {"id": "node3", "name": "n3", "path": "p3", "type": "function", "dense_summary": "summary3", "code_content": "code3"},
            {"id": "node4", "name": "UtilityCluster1", "path": "p4", "type": "cluster", "dense_summary": "summary4", "code_content": "code4"}
        ]
        edges = [
            ("node1", "node2", "defines"),
            ("node2", "node3", "defines"),
            ("node1", "node4", "depends")
        ]
        metadata = {"indexed_path": "/mock/path"}
        save_graph_to_db(nodes, edges, metadata)
        
        from graphcode.analyzer import generate_graph_html
        html = generate_graph_html()
        
        # Verify beautiful interactive properties and content in output
        self.assertIn("html", html)
        self.assertIn("node1", html)
        self.assertIn("node2", html)
        self.assertIn("node3", html)
        self.assertIn("UtilityCluster1", html)
        self.assertIn("cdnjs.cloudflare.com/ajax/libs/vis-network", html)
        # Verify color styles injected or options
        self.assertIn("#0f172a", html)  # Dark slate background
        self.assertIn("#ffffff", html)  # Node fonts

    def test_multi_project(self):
        """Verify SQLite database co-existence and toggling between multiple projects."""
        init_db()
        
        # Project A
        nodes_a = [{"id": "a1", "name": "na1", "path": "pa1", "type": "module", "dense_summary": "sa1", "code_content": "ca1"}]
        edges_a = []
        meta_a = {"indexed_path": "/workspace/project_a", "total_nodes": "1"}
        save_graph_to_db(nodes_a, edges_a, meta_a, project_path="/workspace/project_a")
        
        # Project B
        nodes_b = [{"id": "b1", "name": "nb1", "path": "pb1", "type": "module", "dense_summary": "sb1", "code_content": "cb1"}]
        edges_b = []
        meta_b = {"indexed_path": "/workspace/project_b", "total_nodes": "1"}
        save_graph_to_db(nodes_b, edges_b, meta_b, project_path="/workspace/project_b")
        
        # Verify both exist in listing
        from graphcode.db import list_indexed_projects, get_active_project_path, set_active_project_path
        projects = list_indexed_projects()
        project_paths = {p["project_path"] for p in projects}
        self.assertIn("/workspace/project_a", project_paths)
        self.assertIn("/workspace/project_b", project_paths)
        
        # Verify active toggling
        set_active_project_path("/workspace/project_a")
        self.assertEqual(get_active_project_path(), "/workspace/project_a")
        loaded_nodes, _, _ = load_graph_from_db()
        self.assertEqual(len(loaded_nodes), 1)
        self.assertEqual(loaded_nodes[0]["id"], "a1")
        
        set_active_project_path("/workspace/project_b")
        self.assertEqual(get_active_project_path(), "/workspace/project_b")
        loaded_nodes, _, _ = load_graph_from_db()
        self.assertEqual(len(loaded_nodes), 1)
        self.assertEqual(loaded_nodes[0]["id"], "b1")

    def test_permission_evaluation(self):
        """Verify the rule engine correctly authorizes or denies staged changes."""
        from graphcode.sync_controller import evaluate_permissions, DEFAULT_RULES
        import json
        
        # Write custom rules
        rules_file = self.test_dir / ".graphcode_rules.json"
        custom_rules = {
            "protected_paths": ["prod_config", "confidential"],
            "max_file_size_bytes": 1000,
            "blocked_extensions": [".bin"]
        }
        with open(rules_file, "w") as f:
            json.dump(custom_rules, f)
            
        # Test Case 1: Permitted file
        self.py_file_1.write_text("def allowed(): pass")
        approved, violations = evaluate_permissions(["math_utils.py"], self.test_dir)
        self.assertTrue(approved)
        self.assertEqual(len(violations), 0)
        
        # Test Case 2: Protected path violation
        protected_dir = self.test_dir / "prod_config"
        protected_dir.mkdir(exist_ok=True)
        conf_file = protected_dir / "db.json"
        conf_file.write_text("{}")
        approved, violations = evaluate_permissions(["prod_config/db.json"], self.test_dir)
        self.assertFalse(approved)
        self.assertTrue(any("protected" in v for v in violations))
        
        # Test Case 3: Blocked extension violation
        bin_file = self.test_dir / "app.bin"
        bin_file.write_text("0101")
        approved, violations = evaluate_permissions(["app.bin"], self.test_dir)
        self.assertFalse(approved)
        self.assertTrue(any("extension" in v for v in violations))
        
        # Test Case 4: File size violation
        large_file = self.test_dir / "large.py"
        large_file.write_text("A" * 2000)
        approved, violations = evaluate_permissions(["large.py"], self.test_dir)
        self.assertFalse(approved)
        self.assertTrue(any("exceeds" in v for v in violations))

    def test_incremental_sync(self):
        """Verify that files are dynamically and incrementally parsed and synced into SQLite."""
        from graphcode.sync_controller import incrementally_sync_codebase
        init_db()
        
        # Initial index simulation
        f_path_str = str(self.py_file_1)
        nodes = [
            {"id": f_path_str, "name": "math_utils.py", "path": f_path_str, "type": "module", "dense_summary": "", "code_content": self.py_file_1.read_text()},
            {"id": f"{f_path_str}::add", "name": "add", "path": f_path_str, "type": "function", "dense_summary": "", "code_content": ""}
        ]
        edges = []
        metadata = {"indexed_path": str(self.test_dir)}
        save_graph_to_db(nodes, edges, metadata, str(self.test_dir))
        
        # Modify py_file_1
        self.py_file_1.write_text("""
def add(a, b):
    return a + b

def subtract(a, b):
    return a - b
""", encoding="utf-8")
        
        # Trigger sync on math_utils.py
        rel_path = "math_utils.py"
        success = incrementally_sync_codebase([rel_path], str(self.test_dir))
        self.assertTrue(success)
        
        # Reload and check that new function 'subtract' is added and active
        loaded_nodes, _, _ = load_graph_from_db(str(self.test_dir))
        node_ids = {n["id"] for n in loaded_nodes}
        self.assertIn(f"{f_path_str}::add", node_ids)
        self.assertIn(f"{f_path_str}::subtract", node_ids)
        
        # Verify file registry tracking
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT file_path, sync_status FROM file_registry WHERE project_path = ?", (str(self.test_dir),))
        row = cursor.fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["file_path"], "math_utils.py")
        self.assertEqual(row["sync_status"], "approved")
        conn.close()

    def test_lazy_and_background_centrality(self):
        """Verify that centrality recalculation can be done in the background/lazily."""
        from graphcode.analyzer import calculate_and_save_centrality, check_and_lazy_recalculate_centrality, get_top_hubs
        init_db()
        
        f_path_str = str(self.py_file_1)
        nodes = [
            {"id": f_path_str, "name": "math_utils.py", "path": f_path_str, "type": "module", "dense_summary": "Type: module | Name: math_utils.py | Centrality: PageRank=0.0000, Degree=0.0000\nOld summary", "code_content": self.py_file_1.read_text()},
            {"id": f"{f_path_str}::add", "name": "add", "path": f_path_str, "type": "function", "dense_summary": "Type: function | Name: add | Centrality: PageRank=0.0000, Degree=0.0000\nOld summary", "code_content": ""}
        ]
        edges = [(f_path_str, f"{f_path_str}::add", "defines")]
        metadata = {"indexed_path": str(self.test_dir)}
        
        # Save placeholder graph
        save_graph_to_db(nodes, edges, metadata, str(self.test_dir))
        
        # 1. Verify get_top_hubs lazily recalculates centrality and returns non-zero PageRank
        hubs = get_top_hubs(limit=2, project_path=str(self.test_dir))
        self.assertEqual(len(hubs), 2)
        
        # The PageRank should now be recalculated and non-zero
        import re
        pr_match = re.search(r"PageRank=(\d+\.\d+)", hubs[0]["dense_summary"])
        self.assertIsNotNone(pr_match)
        self.assertGreater(float(pr_match.group(1)), 0.0)

    def test_atomic_file_registry_transaction(self):
        """Verify that file registry updates are done atomically inside the transaction."""
        init_db()
        
        nodes = [
            {"id": "n1", "name": "n1", "path": "p1", "type": "module", "dense_summary": "", "code_content": ""}
        ]
        edges = []
        metadata = {"indexed_path": "/mock/proj"}
        
        updates = [
            {"file_path": "file1.py", "content_hash": "hash123", "editor_origin": "git", "sync_status": "approved"}
        ]
        
        # Save with registry updates
        save_graph_to_db(nodes, edges, metadata, "/mock/proj", file_registry_updates=updates)
        
        # Verify both table writes succeeded
        loaded_nodes, _, _ = load_graph_from_db("/mock/proj")
        self.assertEqual(len(loaded_nodes), 1)
        
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT file_path, content_hash FROM file_registry WHERE project_path = ?", ("/mock/proj",))
        row = cursor.fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["file_path"], "file1.py")
        self.assertEqual(row["content_hash"], "hash123")
        conn.close()

    def test_git_hook_installation(self):
        """Verify pre-commit hook installer creates the executable hook inside target git repository."""
        mock_git_dir = self.test_dir / ".git"
        mock_git_dir.mkdir(exist_ok=True)
        
        # Trigger installer function logic via CLI mock wrapper or direct import
        from typer.testing import CliRunner
        from graphcode.cli import app
        
        runner = CliRunner()
        result = runner.invoke(app, ["install-hook", str(self.test_dir)])
        self.assertEqual(result.exit_code, 0)
        
        hook_file = mock_git_dir / "hooks" / "pre-commit"
        self.assertTrue(hook_file.exists())
        self.assertTrue(os.access(hook_file, os.X_OK))

if __name__ == "__main__":
    unittest.main()

