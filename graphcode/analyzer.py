import os
import json
import sqlite3
import logging
from pathlib import Path
import networkx as nx
from typing import Dict, Any, List, Set, Tuple, Optional
from pyvis.network import Network
from graphcode.parser import parse_file
from graphcode.db import save_graph_to_db


# Files and folders to strictly ignore
IGNORE_DIRS = {
    "node_modules", ".git", ".venv", "venv", "env", "__pycache__",
    ".pytest_cache", ".mypy_cache", "build", "dist", ".idea", ".vscode"
}

def scan_directory(root_path: Path) -> List[Dict[str, Any]]:
    """Recursively scan directory and parse all target files, ignoring environment dirs."""
    parsed_files = []
    
    for dirpath, dirnames, filenames in os.walk(root_path):
        # Modify dirnames in-place to skip ignored directories
        dirnames[:] = [d for d in dirnames if d not in IGNORE_DIRS]
        
        for filename in filenames:
            filepath = Path(dirpath) / filename
            if filepath.suffix.lower() in (".py", ".js", ".ts", ".jsx", ".tsx"):
                parsed = parse_file(filepath)
                if parsed:
                    parsed_files.append(parsed)
                    
    return parsed_files

def resolve_import_path(source_file: str, import_str: str, all_files: Set[str]) -> Optional[str]:
    """
    Resolve import strings to exact indexed paths in the workspace.
    Supports Python and JS/TS style absolute and relative imports.
    """
    source_path = Path(source_file)
    source_dir = source_path.parent
    
    # 1. Clean JS/TS relative imports (e.g. ./utils or ../components/Button)
    if import_str.startswith("."):
        # Try different extensions
        base_path = (source_dir / import_str).resolve()
        for suffix in (".ts", ".js", ".tsx", ".jsx", ".py"):
            candidate = base_path.with_suffix(suffix)
            if str(candidate) in all_files:
                return str(candidate)
            # Try index file in directory
            candidate_index = (base_path / "index").with_suffix(suffix)
            if str(candidate_index) in all_files:
                return str(candidate_index)
        # Try directory name directly if it exists in all_files
        if str(base_path) in all_files:
            return str(base_path)
            
    # 2. Python imports or absolute JS imports
    # Try direct matches for Python style: 'from my_package.utils import something' -> my_package/utils.py
    parts = import_str.split(".")
    # Try to match parts of python imports to local workspace structure
    for i in range(len(parts), 0, -1):
        subpath = "/".join(parts[:i])
        for suffix in (".py", ".ts", ".js"):
            # Check relative to source_dir or workspace root
            # Let's assume workspace root search
            for f in all_files:
                if f.endswith(f"/{subpath}{suffix}") or f == f"{subpath}{suffix}":
                    return f
                    
    # 3. Direct match
    if import_str in all_files:
        return import_str
        
    return None

def build_topology(parsed_files: List[Dict[str, Any]]) -> nx.DiGraph:
    """
    Build directed graph topology of the codebase using NetworkX.
    Nodes can be: Modules, Classes, Functions.
    Edges represent: defines, imports, calls.
    """
    G = nx.DiGraph()
    all_file_paths = {f["path"] for f in parsed_files}
    
    # Track which classes and functions are defined globally or per file
    # file_path -> list of functions/classes
    # name -> absolute node ID
    global_defs: Dict[str, str] = {}
    
    # Step 1: Add all Modules, Classes, Functions as nodes
    for file_info in parsed_files:
        path = file_info["path"]
        
        # Add Module Node
        G.add_node(
            path,
            name=file_info["name"],
            path=path,
            type="module",
            dense_summary=f"Module containing {len(file_info['classes'])} classes and {len(file_info['functions'])} functions.",
            code_content=file_info["code_content"]
        )
        
        # Add Class Nodes
        for cls in file_info["classes"]:
            cls_id = f"{path}::{cls['name']}"
            G.add_node(
                cls_id,
                name=cls["name"],
                path=path,
                type="class",
                dense_summary=cls["docstring"] or f"Class: {cls['name']}",
                code_content=""
            )
            # Edge: Module defines Class
            G.add_edge(path, cls_id, relationship="defines")
            global_defs[cls["name"]] = cls_id
            
        # Add Function Nodes
        for func in file_info["functions"]:
            func_id = f"{path}::{func['name']}"
            G.add_node(
                func_id,
                name=func["name"],
                path=path,
                type="function",
                dense_summary=func["docstring"] or f"Function: {func['name']}",
                code_content=""
            )
            
            # Map defined parent (Class or Module)
            if "." in func["name"]:
                # Class method: Class defines Method
                class_name = func["name"].split(".")[0]
                parent_id = f"{path}::{class_name}"
                if G.has_node(parent_id):
                    G.add_edge(parent_id, func_id, relationship="defines")
                else:
                    G.add_edge(path, func_id, relationship="defines")
            else:
                # Top level function: Module defines Function
                G.add_edge(path, func_id, relationship="defines")
                
            global_defs[func["name"]] = func_id

    # Step 2: Resolve Imports and add edges
    for file_info in parsed_files:
        path = file_info["path"]
        for imp in file_info["imports"]:
            resolved = resolve_import_path(path, imp, all_file_paths)
            if resolved:
                G.add_edge(path, resolved, relationship="imports")

    # Step 3: Resolve Calls (inter and intra-module dependency mapping)
    for file_info in parsed_files:
        path = file_info["path"]
        
        # Track functions defined in this file for intra-module call resolution
        local_funcs = {f["name"]: f"{path}::{f['name']}" for f in file_info["functions"]}
        local_classes = {c["name"]: f"{path}::{c['name']}" for c in file_info["classes"]}
        
        # Resolve calls within functions
        for func in file_info["functions"]:
            func_id = f"{path}::{func['name']}"
            
            # For each call made by this file, if it is used in the codebase, link it
            for call_name in file_info["calls"]:
                # Check if it maps to a class constructor or function
                target_id = None
                
                # Check local function/class first
                if call_name in local_funcs:
                    target_id = local_funcs[call_name]
                elif call_name in local_classes:
                    target_id = local_classes[call_name]
                # Then check imported names or globally defined targets
                elif call_name in global_defs:
                    target_id = global_defs[call_name]
                    
                if target_id and target_id != func_id:
                    G.add_edge(func_id, target_id, relationship="calls")
                    
    return G

def compute_jaccard_similarity(G: nx.DiGraph, u: str, v: str) -> float:
    """Compute structural Jaccard similarity of imports and defines between two modules."""
    if G.nodes[u]["type"] != "module" or G.nodes[v]["type"] != "module":
        return 0.0
        
    u_neighbors = set(G.successors(u)) | set(G.predecessors(u))
    v_neighbors = set(G.successors(v)) | set(G.predecessors(v))
    
    if not u_neighbors or not v_neighbors:
        return 0.0
        
    intersection = len(u_neighbors & v_neighbors)
    union = len(u_neighbors | v_neighbors)
    return intersection / union

def compress_topology(G: nx.DiGraph) -> nx.DiGraph:
    """
    Compress graph topology: detects tightly coupled modules/utilities and merges
    them into a single logical "UtilityCluster" node to minimize token bloat.
    """
    # 1. Separate modules
    modules = [n for n, attr in G.nodes(data=True) if attr.get("type") == "module"]
    if len(modules) < 4:
        return G.copy() # No need to compress very small codebases
        
    # Convert to undirected graph for community detection
    undirected_G = G.to_undirected()
    
    try:
        # Run Greedy Modularity communities detection
        from networkx.algorithms.community import greedy_modularity_communities
        communities = list(greedy_modularity_communities(undirected_G))
    except Exception:
        # Fallback to simple components clustering if greedy modularity fails
        try:
            communities = list(nx.connected_components(undirected_G))
        except Exception:
            return G.copy()
            
    cluster_counter = 1
    
    # We will build a mapping of original_node_id -> cluster_id
    # for all merged modules, classes, and functions.
    merged_mapping = {}
    clusters_to_add = []
    
    for community in communities:
        # Filter modules in this community
        comm_modules = [node for node in community if G.nodes[node].get("type") == "module"]
        if len(comm_modules) <= 1:
            continue
            
        # Check if modules in this community are highly similar or tightly coupled utilities
        to_merge = []
        for i, u in enumerate(comm_modules):
            is_helper = any(kw in u.lower() for kw in ("util", "helper", "service", "config", "shared"))
            
            # Check similarity with others
            similar_count = 0
            for j, v in enumerate(comm_modules):
                if i != j and compute_jaccard_similarity(G, u, v) > 0.4:
                    similar_count += 1
                    
            if is_helper or similar_count > 0 or len(G.nodes[u]["code_content"]) < 1000:
                to_merge.append(u)
                
        if len(to_merge) > 1:
            cluster_id = f"cluster::UtilityCluster{cluster_counter}"
            cluster_name = f"UtilityCluster{cluster_counter}"
            cluster_paths = [G.nodes[m]["path"] for m in to_merge]
            
            cluster_desc = (
                f"Cluster containing highly integrated utility modules:\n"
                + "\n".join([f"- {Path(p).name} ({p})" for p in cluster_paths])
            )
            
            # Combine code content representation
            combined_code = ""
            for m in to_merge:
                filename = Path(G.nodes[m]["path"]).name
                combined_code += f"// --- FILE: {filename} ---\n{G.nodes[m]['code_content']}\n\n"
                
            clusters_to_add.append({
                "id": cluster_id,
                "name": cluster_name,
                "path": ",".join(cluster_paths),
                "type": "cluster",
                "dense_summary": cluster_desc,
                "code_content": combined_code
            })
            
            # Map the merged modules and their internal classes/functions to cluster_id
            for m in to_merge:
                merged_mapping[m] = cluster_id
                
                # Also find all defined classes and functions of this module
                # In the defines relationship: G.successors(m)
                successors = list(G.successors(m))
                for succ in successors:
                    if G.nodes[succ].get("type") in ("class", "function"):
                        merged_mapping[succ] = cluster_id
                        
            cluster_counter += 1
            
    # Now build the compressed graph G_compressed
    compressed_G = nx.DiGraph()
    
    # 1. Add all non-merged nodes from G
    for node_id, attrs in G.nodes(data=True):
        if node_id not in merged_mapping:
            compressed_G.add_node(node_id, **attrs)
            
    # 2. Add all cluster nodes
    for cluster_attrs in clusters_to_add:
        cluster_id = cluster_attrs["id"]
        compressed_G.add_node(cluster_id, **cluster_attrs)
        
    # 3. Add rewired edges
    for src, dst, edge_attr in G.edges(data=True):
        resolved_src = merged_mapping.get(src, src)
        resolved_dst = merged_mapping.get(dst, dst)
        
        # If both are resolved to the same cluster or they are equal, skip self-loop
        if resolved_src != resolved_dst:
            compressed_G.add_edge(resolved_src, resolved_dst, **edge_attr)
            
    return compressed_G

def run_analysis_and_store(root_path: Path) -> Tuple[int, int]:
    """
    Main pipeline: scan path, construct graph topology, compute centralities,
    apply structural compression, and save all information directly to SQLite database.
    """
    parsed_files = scan_directory(root_path)
    if not parsed_files:
        return 0, 0
        
    # Build NetworkX topological directed graph
    G = build_topology(parsed_files)
    
    # Run community/similarity compression
    G_compressed = compress_topology(G)
    
    # Calculate PageRank centrality and Degree Centrality on the compressed graph
    try:
        pagerank = nx.pagerank(G_compressed, alpha=0.85)
    except Exception:
        # Fallback if pagerank doesn't converge
        pagerank = {node: 1.0 for node in G_compressed.nodes()}
        
    degree_centrality = nx.degree_centrality(G_compressed)
    
    # Format nodes for storage in SQL
    db_nodes = []
    for node_id, attrs in G_compressed.nodes(data=True):
        # Incorporate centrality metrics into the summary for the chat prompt builder
        pr = pagerank.get(node_id, 0.0)
        dc = degree_centrality.get(node_id, 0.0)
        
        # Dense semantic summary including centrality and structural context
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
        
    # Format edges for storage in SQL
    db_edges = []
    for src, dst, attrs in G_compressed.edges(data=True):
        rel = attrs.get("relationship", "depends")
        db_edges.append((src, dst, rel))
        
    # Metadata for SQLite
    metadata = {
        "indexed_path": str(root_path.resolve()),
        "total_nodes": str(len(db_nodes)),
        "total_edges": str(len(db_edges)),
        "index_timestamp": str(os.path.getmtime(str(root_path)) if root_path.exists() else 0.0)
    }
    
    save_graph_to_db(db_nodes, db_edges, metadata)
    
    return len(db_nodes), len(db_edges)


def calculate_and_save_centrality(project_path: str = None):
    """
    Recalculate PageRank and Degree Centrality on the stored compressed graph,
    and update the node dense summaries in a single ACID transaction.
    """
    from graphcode.db import get_db_connection, load_graph_from_db, get_active_project_path
    
    if not project_path:
        project_path = get_active_project_path()
    if not project_path:
        return
        
    nodes, edges, metadata = load_graph_from_db(project_path)
    if not nodes:
        return
        
    # Reconstruct compressed graph from stored nodes and edges
    G_compressed = nx.DiGraph()
    for n in nodes:
        G_compressed.add_node(n["id"], **n)
    for src, dst, rel in edges:
        G_compressed.add_edge(src, dst, relationship=rel)
        
    # Calculate centralities
    try:
        pagerank = nx.pagerank(G_compressed, alpha=0.85)
    except Exception:
        pagerank = {node: 1.0 for node in G_compressed.nodes()}
    degree_centrality = nx.degree_centrality(G_compressed)
    
    # Update dense summary of each node in database
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        for n in nodes:
            node_id = n["id"]
            pr = pagerank.get(node_id, 0.0)
            dc = degree_centrality.get(node_id, 0.0)
            
            # Strip any pre-existing centrality lines from dense_summary
            summary = n.get("dense_summary", "") or ""
            lines = summary.split("\n")
            if lines and "Centrality:" in lines[0]:
                base_summary = "\n".join(lines[1:])
            else:
                base_summary = summary
                
            type_str = n.get("type", "module")
            name_str = n.get("name", "")
            
            dense_summary = (
                f"Type: {type_str} | Name: {name_str} | Centrality: PageRank={pr:.4f}, Degree={dc:.4f}\n"
                f"{base_summary}"
            )
            
            cursor.execute("""
            UPDATE nodes
            SET dense_summary = ?
            WHERE project_path = ? AND id = ?
            """, (dense_summary, project_path, node_id))
            
        conn.commit()
    except Exception as e:
        conn.rollback()
        logging.getLogger(__name__).error(f"Failed to update centrality: {e}")
    finally:
        conn.close()


def check_and_lazy_recalculate_centrality(nodes: List[Dict[str, Any]], project_path: str = None) -> List[Dict[str, Any]]:
    """
    Checks if PageRank is 0.0 for nodes (indicating placeholders).
    If so, recalculates centrality synchronously (lazy load) and reloads nodes.
    """
    import re
    if not nodes:
        return nodes
        
    has_placeholders = False
    for n in nodes:
        summary = n.get("dense_summary", "") or ""
        pr_match = re.search(r"PageRank=(\d+\.\d+)", summary)
        if not pr_match or float(pr_match.group(1)) == 0.0:
            has_placeholders = True
            break
            
    if has_placeholders:
        calculate_and_save_centrality(project_path)
        from graphcode.db import load_graph_from_db
        nodes, _, _ = load_graph_from_db(project_path)
        
    return nodes


def get_top_hubs(limit: int = 15, project_path: str = None) -> List[Dict[str, Any]]:
    """
    Query highest centrality PageRank & Degree hub nodes from SQLite storage for specified/active project.
    """
    from graphcode.db import load_graph_from_db
    import re
    
    nodes, _, _ = load_graph_from_db(project_path)
    if not nodes:
        return []
        
    nodes = check_and_lazy_recalculate_centrality(nodes, project_path)
        
    def get_pagerank(n: Dict[str, Any]) -> float:
        summary = n.get("dense_summary", "")
        pr_match = re.search(r"PageRank=(\d+\.\d+)", summary)
        return float(pr_match.group(1)) if pr_match else 0.0
        
    def get_degree(n: Dict[str, Any]) -> float:
        summary = n.get("dense_summary", "")
        dc_match = re.search(r"Degree=(\d+\.\d+)", summary)
        return float(dc_match.group(1)) if dc_match else 0.0
        
    sorted_nodes = sorted(nodes, key=lambda x: (get_pagerank(x), get_degree(x)), reverse=True)
    return sorted_nodes[:limit]


def compress_topology_to_yaml(project_path: str = None) -> str:
    """
    Convert topological hub centralities and internal edges into a dense YAML blueprint for specified/active project.
    """
    from graphcode.db import load_graph_from_db
    from graphcode.chat import get_compressed_topological_map
    
    nodes, edges, _ = load_graph_from_db(project_path)
    if not nodes:
        return "No indexed topology found. Run index_workspace first."
        
    nodes = check_and_lazy_recalculate_centrality(nodes, project_path)
        
    yaml_str, _ = get_compressed_topological_map(nodes, edges, top_k=15)
    return yaml_str


def _generate_error_html(error_message: str) -> str:
    """Generate a highly aesthetic dark-themed error page."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>GraphCode | Visualization Error</title>
    <link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;600&family=JetBrains+Mono&display=swap" rel="stylesheet">
    <style>
        body {{
            background-color: #0f172a;
            color: #f8fafc;
            font-family: 'Outfit', sans-serif;
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: center;
            height: 100vh;
            margin: 0;
            padding: 20px;
            box-sizing: border-box;
            text-align: center;
        }}
        .card {{
            background: rgba(30, 41, 59, 0.7);
            backdrop-filter: blur(12px);
            border: 1px solid rgba(255, 255, 255, 0.1);
            border-radius: 16px;
            padding: 40px;
            max-width: 600px;
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.5);
            transition: transform 0.3s ease;
        }}
        .card:hover {{
            transform: translateY(-5px);
        }}
        h1 {{
            font-size: 2.2rem;
            font-weight: 600;
            margin-top: 0;
            margin-bottom: 16px;
            background: linear-gradient(135deg, #f97316, #ef4444);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }}
        p {{
            font-size: 1.1rem;
            color: #94a3b8;
            line-height: 1.6;
            margin-bottom: 24px;
        }}
        .error-box {{
            background-color: rgba(239, 68, 68, 0.1);
            border: 1px solid rgba(239, 68, 68, 0.2);
            border-radius: 8px;
            padding: 16px;
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.9rem;
            color: #f87171;
            word-break: break-word;
            text-align: left;
            margin-bottom: 24px;
        }}
        .badge {{
            display: inline-block;
            background-color: #3b82f6;
            color: #ffffff;
            padding: 8px 16px;
            font-size: 0.9rem;
            font-weight: 600;
            border-radius: 20px;
            text-decoration: none;
            transition: background-color 0.2s ease, transform 0.2s ease;
        }}
        .badge:hover {{
            background-color: #2563eb;
            transform: scale(1.05);
        }}
    </style>
</head>
<body>
    <div class="card">
        <h1>Topology Visualization Error</h1>
        <p>We encountered an issue attempting to load the codebase dependency graph. This usually happens if the workspace is not yet indexed or if the database is in an uninitialized state.</p>
        <div class="error-box">
            {error_message}
        </div>
        <a href="#" class="badge" onclick="window.location.reload()">Retry Connection</a>
    </div>
</body>
</html>"""


def generate_graph_html(project_path: str = None) -> str:
    """
    Establishes a secure connection to the local SQLite database (~/.config/graphcode/graph.db),
    fetches all nodes and edges for the active or specified project, initializes a directed NetworkX graph,
    configures customized aesthetic node colors/labels/tooltips, and returns the interactive HTML visualization string using PyVis.
    """
    logger = logging.getLogger(__name__)
    try:
        from graphcode.db import DB_FILE, get_active_project_path, load_graph_from_db
        
        # Verify database file existence
        if not DB_FILE.exists():
            msg = "GraphCode database file does not exist. Please run 'index_workspace' to index your codebase first."
            logger.error(msg)
            return _generate_error_html(msg)
            
        if not project_path:
            project_path = get_active_project_path()
            
        if not project_path:
            msg = "No active indexed project found. Please run 'index_workspace' first."
            logger.error(msg)
            return _generate_error_html(msg)
            
        # Unified graph loading
        nodes_list, edges_list, _ = load_graph_from_db(project_path)
        if not nodes_list:
            msg = f"The indexed codebase graph for project '{project_path}' is currently empty. Run 'index_workspace' first."
            logger.error(msg)
            return _generate_error_html(msg)
            
        # Lazy recalculation of centrality if placeholders detected
        nodes_list = check_and_lazy_recalculate_centrality(nodes_list, project_path)
            
        # Initialize directed NetworkX graph
        G = nx.DiGraph()
        for row in nodes_list:
            G.add_node(
                row["id"],
                type=row["type"],
                name=row["name"],
                path=row["path"],
                dense_summary=row["dense_summary"]
            )
            
        for src, dst, rel in edges_list:
            G.add_edge(
                src,
                dst,
                relation=rel
            )
            
        # Initialize PyVis directed network
        net = Network(
            height="100vh",
            width="100%",
            bgcolor="#0f172a",
            font_color="#ffffff",
            directed=True,
            cdn_resources="remote"
        )
        
        # Configure physics layout and other beautiful network options
        options = {
            "physics": {
                "enabled": True,
                "barnesHut": {
                    "gravitationalConstant": -30000,
                    "centralGravity": 0.3,
                    "springLength": 180,
                    "springConstant": 0.04,
                    "damping": 0.09,
                    "avoidOverlap": 0.7
                },
                "stabilization": {
                    "enabled": True,
                    "iterations": 150,
                    "updateInterval": 25
                }
            },
            "nodes": {
                "font": {
                    "color": "#ffffff",
                    "size": 14,
                    "face": "monospace"
                },
                "borderWidth": 2,
                "shadow": True
            },
            "edges": {
                "color": {
                    "color": "#475569",
                    "highlight": "#38bdf8",
                    "hover": "#38bdf8"
                },
                "arrows": {
                    "to": {
                        "enabled": True,
                        "scaleFactor": 0.5
                    }
                },
                "smooth": {
                    "type": "continuous",
                    "roundness": 0.5
                },
                "shadow": True
            },
            "interaction": {
                "hover": True,
                "navigationButtons": True,
                "keyboard": True,
                "tooltipDelay": 200
            }
        }
        net.toggle_physics(True)
        net.set_options(json.dumps(options))

        # Populate PyVis with nodes and distinct colors/hover tooltips
        for node_id, data in G.nodes(data=True):
            node_type = data.get("type", "").lower()
            node_name = data.get("name", "")
            
            # 1. Assign distinctive color hex codes based on type
            # 'module' (Files): A deep technical blue/slate (#1e293b)
            # 'class': A vibrant emerald green (#10b981)
            # 'function'/'method': A bright violet (#8b5cf6)
            # 'UtilityCluster' or 'cluster': A distinct warning orange (#f97316)
            if node_type == "module":
                color = "#1e293b"
            elif node_type == "class":
                color = "#10b981"
            elif node_type in ("function", "method"):
                color = "#8b5cf6"
            elif node_type in ("cluster", "utilitycluster") or "utilitycluster" in node_id.lower() or "utilitycluster" in node_name.lower():
                color = "#f97316"
            else:
                color = "#64748b"  # fallback cool gray
                
            # 2. Short name for label to avoid overlap
            label = node_id.split('/')[-1]
            if "::" in label:
                label = label.split("::")[-1]
                
            # 3. Rich hover tooltips in title
            full_path = data.get("path", "N/A")
            summary = data.get("dense_summary", "")
            
            tooltip_lines = [
                f"ID: {node_id}",
                f"Name: {node_name}",
                f"Type: {node_type.capitalize()}",
                f"Path: {full_path}"
            ]
            if summary:
                tooltip_lines.append(f"\nSummary:\n{summary.strip()}")
                
            title = "\n".join(tooltip_lines)
            
            net.add_node(
                node_id,
                label=label,
                title=title,
                color=color
            )
            
        # Populate edges
        for src, dst, edge_data in G.edges(data=True):
            relation = edge_data.get("relation", "depends")
            net.add_edge(
                src,
                dst,
                title=f"Relationship: {relation}"
            )
            
        # Return self-contained HTML representation using PyVis generator
        html_content = net.generate_html(local=False, notebook=False)
        return html_content
        
    except Exception as e:
        msg = f"Unexpected error during codebase topology graph generation: {str(e)}"
        logger.error(msg, exc_info=True)
        return _generate_error_html(msg)

