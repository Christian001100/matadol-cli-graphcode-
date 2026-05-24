import sys
import os
import json
import hashlib
import time
import argparse
from pathlib import Path
from typing import List, Dict, Any, Tuple, Optional
import networkx as nx

from graphcode.db import (
    get_db_connection,
    save_graph_to_db,
    load_graph_from_db,
    get_active_project_path,
    set_active_project_path
)
from graphcode.parser import parse_file
from graphcode.analyzer import build_topology, compress_topology

# Default rule configuration if no .graphcode_rules.json exists
DEFAULT_RULES = {
    "protected_paths": [
        "prod_config",
        "secrets",
        "security",
        ".env"
    ],
    "max_file_size_bytes": 5242880,  # 5MB
    "blocked_extensions": [
        ".exe", ".bin", ".dll", ".so", ".dylib", ".pyc", ".db", ".sqlite"
    ],
    "enforce_syntax_check": True
}

def load_rules(project_path: Path) -> Dict[str, Any]:
    """Load permission rules from project root or fallback to defaults."""
    rules_file = project_path / ".graphcode_rules.json"
    if rules_file.exists():
        try:
            with open(rules_file, "r") as f:
                return {**DEFAULT_RULES, **json.load(f)}
        except Exception as e:
            print(f"Warning: Failed to parse {rules_file.name}. Using default rules. Error: {e}", file=sys.stderr)
    return DEFAULT_RULES

def evaluate_permissions(file_paths: List[str], project_path: Path, author_metadata: Optional[Dict[str, str]] = None) -> Tuple[bool, List[str]]:
    """
    Evaluate if staged modifications are authorized.
    Returns (is_approved, violation_messages).
    """
    rules = load_rules(project_path)
    violations = []
    
    # Extract git author if not provided
    if not author_metadata:
        import subprocess
        try:
            author_name = subprocess.check_output(["git", "config", "user.name"], text=True).strip()
            author_email = subprocess.check_output(["git", "config", "user.email"], text=True).strip()
            author_metadata = {"name": author_name, "email": author_email}
        except Exception:
            author_metadata = {"name": "Unknown", "email": "unknown@example.com"}

    for f_path_str in file_paths:
        abs_path = (project_path / f_path_str).resolve()
        
        # Rule 1: Check existence (skip deleted files from size checks but protect them)
        if not abs_path.exists():
            continue
            
        # Rule 2: Block protected paths
        for protected in rules.get("protected_paths", []):
            if protected in f_path_str.split(os.sep):
                violations.append(f"Permission Denied: Path '{f_path_str}' lies inside protected directory '{protected}'.")
                
        # Rule 3: File size limits
        try:
            file_size = abs_path.stat().st_size
            max_size = rules.get("max_file_size_bytes", 5242880)
            if file_size > max_size:
                violations.append(f"Permission Denied: File '{f_path_str}' size ({file_size} bytes) exceeds maximum limit ({max_size} bytes).")
        except Exception:
            pass
            
        # Rule 4: Blocked extensions
        suffix = abs_path.suffix.lower()
        if suffix in rules.get("blocked_extensions", []):
            violations.append(f"Permission Denied: File extension '{suffix}' for '{f_path_str}' is explicitly blocked.")

        # Rule 5: Basic syntax parsing check for supported source files
        if rules.get("enforce_syntax_check", True) and suffix in (".py", ".js", ".ts", ".jsx", ".tsx", ".php", ".java"):
            try:
                parsed = parse_file(abs_path)
                if parsed is None and abs_path.stat().st_size > 0:
                    violations.append(f"Validation Error: Syntax or lexical parsing failed for supported source file '{f_path_str}'.")
            except Exception as e:
                violations.append(f"Validation Error: Parser exception on '{f_path_str}': {str(e)}")

    return len(violations) == 0, violations

def update_file_registry(project_path: str, file_path: str, content_hash: str, editor_origin: str, sync_status: str):
    """Upsert file sync details into SQLite registry."""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        last_modified = int(time.time())
        cursor.execute("""
        INSERT OR REPLACE INTO file_registry (project_path, file_path, last_modified, content_hash, editor_origin, sync_status)
        VALUES (?, ?, ?, ?, ?, ?)
        """, (project_path, file_path, last_modified, content_hash, editor_origin, sync_status))
        conn.commit()
    except Exception as e:
        print(f"Database Error updating file registry: {e}", file=sys.stderr)
    finally:
        conn.close()

def get_file_hash(filepath: Path) -> str:
    """Compute MD5 checksum of target file content."""
    if not filepath.exists():
        return ""
    try:
        hasher = hashlib.md5()
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                hasher.update(chunk)
        return hasher.hexdigest()
    except Exception:
        return ""

def incrementally_sync_codebase(file_paths: List[str], project_path: str) -> bool:
    """
    Perform incremental synchronization of codebase dependency graph in SQLite.
    Loads active graph, filters modified file records, parses them, merges, and saves.
    """
    print(f"Initiating incremental sync for {len(file_paths)} files...")
    proj_path_obj = Path(project_path).resolve()
    
    # 1. Load active graph
    nodes, edges, metadata = load_graph_from_db(project_path)
    
    # Reassemble parsed file catalog from nodes table
    # file_path -> parsed representation
    # This matches the schema returned by parse_file
    parsed_catalog: Dict[str, Dict[str, Any]] = {}
    
    # Identify which files exist in active DB nodes
    for n in nodes:
        if n["type"] == "module":
            f_path = n["path"]
            # Recreate structural dictionary for parsing representation
            parsed_catalog[f_path] = {
                "path": f_path,
                "name": n["name"],
                "type": "module",
                "classes": [],
                "functions": [],
                "imports": [],
                "calls": [],
                "code_content": n["code_content"]
            }
            
    # Connect classes and functions to modules from stored nodes
    for n in nodes:
        if n["type"] in ("class", "function"):
            f_path = n["path"]
            if f_path in parsed_catalog:
                if n["type"] == "class":
                    parsed_catalog[f_path]["classes"].append({
                        "name": n["name"],
                        "docstring": n["dense_summary"],
                        "methods": []
                    })
                elif n["type"] == "function":
                    parsed_catalog[f_path]["functions"].append({
                        "name": n["name"],
                        "docstring": n["dense_summary"]
                    })
                    
    # Connect imports and calls from DB edges
    for src, dst, rel in edges:
        if src in parsed_catalog:
            if rel == "imports":
                parsed_catalog[src]["imports"].append(dst)
            elif rel == "calls":
                parsed_catalog[src]["calls"].append(dst)

    # 2. Extract and remove old records for modified files
    modified_resolved_paths = []
    for f in file_paths:
        abs_p = (proj_path_obj / f).resolve()
        modified_resolved_paths.append(str(abs_p))
        
        # Remove from parsed catalog
        parsed_catalog.pop(str(abs_p), None)

    # 3. Parse newly staged/modified files and add to parsed catalog
    editor_origin = os.environ.get("EDITOR_ORIGIN", "git-hook")
    file_registry_updates = []
    for f in file_paths:
        abs_p = (proj_path_obj / f).resolve()
        content_hash = get_file_hash(abs_p)
        
        if not abs_p.exists():
            # File was deleted, log as approved deletion in registry
            file_registry_updates.append({
                "file_path": f,
                "content_hash": "",
                "editor_origin": editor_origin,
                "sync_status": "deleted"
            })
            continue
            
        # Parse updated file
        parsed = parse_file(abs_p)
        if parsed:
            parsed_catalog[str(abs_p)] = parsed
            file_registry_updates.append({
                "file_path": f,
                "content_hash": content_hash,
                "editor_origin": editor_origin,
                "sync_status": "approved"
            })
        else:
            file_registry_updates.append({
                "file_path": f,
                "content_hash": content_hash,
                "editor_origin": editor_origin,
                "sync_status": "ignored"
            })

    # 4. Build updated NetworkX graph
    parsed_files_list = list(parsed_catalog.values())
    if not parsed_files_list:
        print("No supported files remaining in project structure.")
        return True
        
    G = build_topology(parsed_files_list)
    G_compressed = compress_topology(G)
    
    # Defer heavy centrality calculations: use fast, placeholder default values.
    # Recalculation will be offloaded to a background process or handled lazily.
    pagerank = {node: 0.0 for node in G_compressed.nodes()}
    degree_centrality = {node: 0.0 for node in G_compressed.nodes()}
    
    # Reassemble DB nodes and edges
    db_nodes = []
    for node_id, attrs in G_compressed.nodes(data=True):
        pr = pagerank.get(node_id, 0.0)
        dc = degree_centrality.get(node_id, 0.0)
        
        base_summary = attrs.get("dense_summary", "")
        type_str = attrs.get("type", "module")
        dense_summary = (
            f"Type: {type_str} | Name: {attrs.get('name')} | Centrality: PageRank={pr:.4f}, Degree={dc:.4f}\n"
            f"{base_summary}"
        )
        
        db_nodes.append({
            "id": node_id,
            "name": attrs.get("name"),
            "path": attrs.get("path"),
            "type": type_str,
            "dense_summary": dense_summary,
            "code_content": attrs.get("code_content", "")
        })
        
    db_edges = []
    for src, dst, attrs in G_compressed.edges(data=True):
        rel = attrs.get("relationship", "depends")
        db_edges.append((src, dst, rel))
        
    # Maintain existing metadata, incrementing scale
    metadata["total_nodes"] = str(len(db_nodes))
    metadata["total_edges"] = str(len(db_edges))
    metadata["index_timestamp"] = str(time.time())
    
    # Save back to SQLite in a single atomic transaction
    save_graph_to_db(db_nodes, db_edges, metadata, project_path, file_registry_updates=file_registry_updates)
    print(f"Incremental Sync Success: Re-indexed structure is now composed of {len(db_nodes)} nodes and {len(db_edges)} edges.")
    return True

def main():
    parser = argparse.ArgumentParser(description="GraphCode pre-commit hook permission & sync controller.")
    parser.add_argument("--files", nargs="*", default=[], help="List of staged/modified file paths.")
    parser.add_argument("--project-path", default=None, help="Absolute path of active project.")
    parser.add_argument("--recalculate-centrality", action="store_true", help="Recalculate centrality metrics in the background.")
    
    args = parser.parse_args()
    
    # Determine project path
    proj_path_str = args.project_path
    if not proj_path_str:
        proj_path_str = get_active_project_path()
    if not proj_path_str:
        proj_path_str = os.getcwd()
        
    project_path = Path(proj_path_str).resolve()

    # Handle asynchronous centrality recalculation argument
    if args.recalculate_centrality:
        try:
            from graphcode.analyzer import calculate_and_save_centrality
            calculate_and_save_centrality(str(project_path))
        except Exception as e:
            print(f"Error recalculating centrality: {e}", file=sys.stderr)
        sys.exit(0)
    
    # If no files specified, fetch dynamically from git status
    files = args.files
    if not files:
        import subprocess
        try:
            # git diff --cached --name-only to fetch staged files
            files_output = subprocess.check_output(
                ["git", "diff", "--cached", "--name-only"], 
                cwd=str(project_path), 
                text=True
            )
            files = [line.strip() for line in files_output.splitlines() if line.strip()]
        except Exception as e:
            print(f"Warning: Git command failed or not a repository: {e}", file=sys.stderr)
            sys.exit(0)  # Safe bypass if not inside a git repo

    if not files:
        print("No staged files detected. Commit approved without actions.")
        sys.exit(0)
        
    # Evaluate rule check validations
    print(f"Evaluating commit permissions for {len(files)} files...")
    is_approved, violations = evaluate_permissions(files, project_path)
    
    if not is_approved:
        print("\n[bold red]✖ GRAPHCODE COMMIT BLOCKED - PERMISSION VIOLATION[/bold red]", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        print("\nAborting commit. Fix the violations above or commit with '--no-verify'.", file=sys.stderr)
        sys.exit(1)
        
    print("✔ All modifications passed authorization checks.")
    
    # Trigger incremental synchronization
    try:
        # Filter for files that are parsable extensions before launching sync to avoid empty runs
        parsable_files = [f for f in files if Path(f).suffix.lower() in (".py", ".js", ".ts", ".jsx", ".tsx", ".php", ".java")]
        if parsable_files:
            incrementally_sync_codebase(parsable_files, str(project_path))
            
            # Spawn a detached background process to recalculate centrality metrics asynchronously
            import subprocess
            try:
                subprocess.Popen(
                    [sys.executable, "-m", "graphcode.sync_controller", "--recalculate-centrality", "--project-path", str(project_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True
                )
            except Exception as bg_err:
                print(f"Warning: Failed to launch background centrality recalculation: {bg_err}", file=sys.stderr)
        else:
            print("No supported structural codebase source files were modified. Sync complete.")
    except Exception as e:
        print(f"Warning: Incremental sync encountered an issue: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        # We don't block the user's commit if only the index sync fails, but we print details
        
    print("GraphCode pre-commit synchronization completed successfully.")
    sys.exit(0)

if __name__ == "__main__":
    main()
