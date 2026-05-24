import os
import json
import re
from pathlib import Path
from typing import Dict, Any, List, Tuple, Set, Optional
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table
from rich.live import Live
from rich.panel import Panel
from rich.text import Text
from graphcode.db import load_graph_from_db
from graphcode.llm import generate_completion

console = Console()

def parse_target_json(response_text: str) -> List[str]:
    """Parse JSON targets response from first-stage LLM output securely."""
    # Find markdown JSON code blocks or raw JSON
    try:
        # Regex to find JSON block
        json_match = re.search(r"({.*?})", response_text, re.DOTALL)
        if json_match:
            data = json.loads(json_match.group(1))
            return data.get("targets", [])
    except Exception:
        pass
    
    # Fallback: scan for any node ID or filepath mentioned
    return []

def get_compressed_topological_map(nodes: List[Dict[str, Any]], edges: List[Tuple[str, str, str]], top_k: int = 10) -> Tuple[str, Dict[str, Dict[str, Any]]]:
    """
    Generate an ultra-compressed YAML/Markdown topological representation of high centrality nodes.
    Returns:
      - Compressed graph string
      - Dictionary mapping node_id -> node_info for loaded nodes
    """
    # 1. Parse and sort nodes by PageRank extracted from dense_summary
    node_centralities = []
    node_map = {}
    for n in nodes:
        node_map[n["id"]] = n
        
        # Extract PageRank value from dense_summary using regex
        pr_match = re.search(r"PageRank=(\d+\.\d+)", n["dense_summary"])
        pr = float(pr_match.group(1)) if pr_match else 0.0
        
        dc_match = re.search(r"Degree=(\d+\.\d+)", n["dense_summary"])
        dc = float(dc_match.group(1)) if dc_match else 0.0
        
        node_centralities.append((n["id"], pr, dc))
        
    # Sort by PageRank descending, then degree
    node_centralities.sort(key=lambda x: (x[1], x[2]), reverse=True)
    
    # Get top K nodes
    top_nodes_ids = {item[0] for item in node_centralities[:top_k]}
    
    # 2. Build Compressed YAML Structure
    yaml_lines = ["TOPOLOGICAL ARCHITECTURE MAP (TOP CENTRALITY NODES):", "====================================================="]
    
    yaml_lines.append("Nodes:")
    for n_id in top_nodes_ids:
        n = node_map[n_id]
        clean_summary = n["dense_summary"].split("\n")[-1] # Extract structural details only
        yaml_lines.append(f"  - ID: {n_id}")
        yaml_lines.append(f"    Name: {n['name']}")
        yaml_lines.append(f"    Type: {n['type']}")
        yaml_lines.append(f"    Context: {clean_summary}")
        
    # 3. Add Edges connecting any of these top nodes
    yaml_lines.append("\nStructural Edges:")
    edge_added = False
    for src, dst, rel in edges:
        if src in top_nodes_ids and dst in top_nodes_ids:
            yaml_lines.append(f"  - {src} --[{rel}]--> {dst}")
            edge_added = True
            
    if not edge_added:
        yaml_lines.append("  (No direct relationships between top hub nodes. Use target modules dynamically.)")
        
    return "\n".join(yaml_lines), node_map

def display_help():
    """Print the interactive REPL help message."""
    console.print(Panel.fit(
        "[bold green]GraphCode Interactive REPL[/bold green]\n\n"
        "[bold cyan]Available Commands:[/bold cyan]\n"
        "  [yellow]/help[/yellow]             - Display this help message\n"
        "  [yellow]/graph[/yellow]            - Render a beautiful table of top centrality codebase hubs\n"
        "  [yellow]/edges[/yellow]            - Show all structural relationship edges between top hubs\n"
        "  [yellow]/view <node>[/yellow]       - View metadata and partial code of a specific node/file\n"
        "  [yellow]/clear[/yellow]            - Clear the terminal screen\n"
        "  [yellow]/exit[/yellow] or [yellow]/quit[/yellow]      - Exit the interactive REPL session",
        title="GraphCode Help", border_style="green"
    ))

def display_graph_table(nodes: List[Dict[str, Any]]):
    """Render a beautiful Rich table of top centrality hub nodes."""
    node_centralities = []
    for n in nodes:
        pr_match = re.search(r"PageRank=(\d+\.\d+)", n["dense_summary"])
        pr = float(pr_match.group(1)) if pr_match else 0.0
        dc_match = re.search(r"Degree=(\d+\.\d+)", n["dense_summary"])
        dc = float(dc_match.group(1)) if dc_match else 0.0
        node_centralities.append((n, pr, dc))
        
    node_centralities.sort(key=lambda x: (x[1], x[2]), reverse=True)
    
    table = Table(title="Codebase Topological Hubs (Sorted by Centrality)", border_style="cyan")
    table.add_column("Rank", justify="center", style="dim")
    table.add_column("Node ID", style="bold green")
    table.add_column("Type", style="magenta")
    table.add_column("PageRank", justify="right", style="yellow")
    table.add_column("Degree Cent.", justify="right", style="blue")
    
    for idx, (n, pr, dc) in enumerate(node_centralities[:15], 1):
        table.add_row(
            str(idx),
            n["id"],
            n["type"],
            f"{pr:.5f}",
            f"{dc:.5f}"
        )
        
    console.print(table)

def handle_view_command(node_id: str, nodes: List[Dict[str, Any]]):
    """Display structural info and head code contents of a selected node."""
    target_node = None
    for n in nodes:
        if n["id"] == node_id or n["name"] == node_id:
            target_node = n
            break
            
    if not target_node:
        console.print(f"[bold red]Error: Node '{node_id}' not found in the indexed database.[/bold red]")
        return
        
    console.print(Panel(
        f"[bold cyan]ID:[/bold cyan] {target_node['id']}\n"
        f"[bold cyan]Name:[/bold cyan] {target_node['name']}\n"
        f"[bold cyan]Type:[/bold cyan] {target_node['type']}\n"
        f"[bold cyan]Summary:[/bold cyan]\n{target_node['dense_summary']}",
        title="Node Structural Metadata", border_style="magenta"
    ))
    
    code = target_node["code_content"]
    if code:
        # Show first 40 lines of code as preview
        lines = code.split("\n")
        preview = "\n".join(lines[:40])
        suffix = "\n\n... (truncated, use chat queries to explore details) ..." if len(lines) > 40 else ""
        console.print(Panel(
            f"```python\n{preview}{suffix}\n```",
            title=f"Source Code Preview ({len(lines)} lines)", border_style="blue"
        ))
    else:
        console.print("[yellow]No direct code content stored for this structural abstraction node.[/yellow]")

def run_chat_repl():
    """Start the stylized interactive REPL loop."""
    nodes, edges, metadata = load_graph_from_db()
    
    if not nodes:
        console.print("[bold red]Error: No indexed database found. Please run 'graphcode index <path>' before starting chat.[/bold red]")
        return
        
    from graphcode.analyzer import check_and_lazy_recalculate_centrality
    nodes = check_and_lazy_recalculate_centrality(nodes)
        
    console.print(Panel(
        f"[bold green]GraphCode Interactive Chat REPL Ready[/bold green]\n"
        f"Indexed Workspace: [yellow]{metadata.get('indexed_path')}[/yellow]\n"
        f"Graph Scale: [cyan]{metadata.get('total_nodes')} nodes[/cyan] | [cyan]{metadata.get('total_edges')} structural edges[/cyan]\n\n"
        "Type your question directly to query. Type [bold yellow]/help[/bold yellow] for CLI command options.",
        title="Welcome to GraphCode", border_style="green"
    ))
    
    while True:
        try:
            query = console.input("\n[bold cyan]>>> [/bold cyan]").strip()
            if not query:
                continue
                
            # Handle commands
            if query.startswith("/"):
                cmd_parts = query.split(maxsplit=1)
                cmd = cmd_parts[0].lower()
                
                if cmd in ("/exit", "/quit"):
                    console.print("[bold yellow]Exiting GraphCode REPL. Goodbye![/bold yellow]")
                    break
                elif cmd == "/help":
                    display_help()
                elif cmd == "/clear":
                    os.system("clear")
                elif cmd == "/graph":
                    display_graph_table(nodes)
                elif cmd == "/edges":
                    # Show top edges connecting high PageRank hubs
                    top_map_str, _ = get_compressed_topological_map(nodes, edges, top_k=12)
                    console.print(Panel(top_map_str, title="Topological Relationship Graph Map", border_style="cyan"))
                elif cmd == "/view":
                    if len(cmd_parts) < 2:
                        console.print("[bold red]Usage: /view <node_id>[/bold red]")
                    else:
                        handle_view_command(cmd_parts[1], nodes)
                else:
                    console.print(f"[bold red]Unknown command: '{cmd}'. Type /help to see valid commands.[/bold red]")
                continue
                
            # Process normal query using two-stage targeting
            with console.status("[bold blue]Generating Topological Graph Map...[/bold blue]"):
                top_map, node_map = get_compressed_topological_map(nodes, edges, top_k=10)
                
            # Stage 1: Ask LLM to Precision-Target specific node(s)
            with console.status("[bold green]Precision-Targeting code nodes...[/bold green]"):
                stage1_sys = (
                    "You are a topological code intelligence router. You will receive an ultra-compressed "
                    "topological map of the codebase architecture containing the top nodes (highest PageRank/degree) "
                    "and their structural relations, along with a user request.\n\n"
                    "Your job is to analyze this map and precision-target EXACTLY which unique file path(s) "
                    "or cluster node(s) from the map contain the source code needed to answer the user's query.\n"
                    "Respond with ONLY a JSON block structured as follows, containing no extra commentary:\n"
                    "{\n"
                    "  \"reasoning\": \"Explain why this file or cluster is relevant\",\n"
                    "  \"targets\": [\"node_id_1\", \"node_id_2\"]\n"
                    "}\n\n"
                    "Do not target more nodes than necessary. Keep the list very tight to eliminate token bloat."
                )
                
                stage1_prompt = (
                    f"USER QUERY:\n{query}\n\n"
                    f"{top_map}"
                )
                
                try:
                    stage1_resp = generate_completion(stage1_prompt, system_instruction=stage1_sys)
                    targets = parse_target_json(stage1_resp)
                except Exception as e:
                    console.print(f"[bold red]Routing Error:[/bold red] {str(e)}")
                    continue
                    
            if not targets:
                # If no precision targets identified, fallback to high centrality nodes to answer general system queries
                # Extract first 3 highest centrality modules
                sorted_nodes = sorted(nodes, key=lambda x: float(re.search(r"PageRank=(\d+\.\d+)", x["dense_summary"]).group(1)) if re.search(r"PageRank=(\d+\.\d+)", x["dense_summary"]) else 0.0, reverse=True)
                targets = [n["id"] for n in sorted_nodes[:2] if n["type"] in ("module", "cluster")]
                reasoning = "General architectural lookup (fallback)."
            else:
                reasoning = "Targeted files based on topology routing."
                
            # Stage 2: Load only targeted code contents and answer
            with console.status(f"[bold magenta]Processing code targets: {', '.join(targets)}...[/bold magenta]"):
                # Load code for targets
                targeted_code_blocks = []
                loaded_targets = []
                
                for t_id in targets:
                    if t_id in node_map:
                        node = node_map[t_id]
                        code = node["code_content"]
                        source_id = node["id"]
                        
                        # Fallback for sub-module nodes (class, function) to load parent file's code content
                        if not code and node["type"] in ("class", "function"):
                            parent_path = node["path"]
                            if parent_path in node_map and node_map[parent_path]["code_content"]:
                                code = node_map[parent_path]["code_content"]
                                source_id = parent_path
                                
                        if code:
                            targeted_code_blocks.append(
                                f"=== TARGET CODE NODE: {source_id} (requested: {node['id']}) ===\n"
                                f"{code}"
                            )
                            # Display a clean file basename in the Loaded Context UI
                            loaded_targets.append(Path(source_id).name)
                            
                code_context = "\n\n".join(targeted_code_blocks)
                
                stage2_sys = (
                    "You are GraphCode AI, a high-performance developer assistant. You have been provided "
                    "with the raw source code of the targeted files/clusters that are highly relevant to the "
                    "user's question, which were precision-routed from the topological dependency map.\n\n"
                    "Answer the user's question accurately using only the provided code. Provide high-quality "
                    "code blocks and descriptions. Maintain a highly professional and direct tone."
                )
                
                stage2_prompt = (
                    f"USER QUESTION:\n{query}\n\n"
                    f"ROUTING EXPLANATION: {reasoning}\n\n"
                    f"{code_context}"
                )
                
                try:
                    answer = generate_completion(stage2_prompt, system_instruction=stage2_sys)
                    # Render the output beautifully using Markdown
                    console.print("\n[bold green]GraphCode AI Response:[/bold green]")
                    console.print(Panel(", ".join(loaded_targets), title="Loaded Code Context Nodes", border_style="cyan", expand=False))
                    console.print(Markdown(answer))
                except Exception as e:
                    console.print(f"[bold red]Generation Error:[/bold red] {str(e)}")
                    
        except (KeyboardInterrupt, EOFError):
            console.print("\n[bold yellow]Exiting GraphCode REPL. Goodbye![/bold yellow]")
            break


def resolve_parent_source_code(node_id: str, project_path: str = None) -> str:
    """
    Resolve targeted class, method, or function node ID back to parent module file code context.
    """
    from graphcode.db import load_graph_from_db
    
    nodes, _, _ = load_graph_from_db(project_path)
    if not nodes:
        return "Error: Database is empty or active project not found. Index codebase directory first."
        
    node_map = {n["id"]: n for n in nodes}
    
    # 1. Exact Direct Match
    if node_id in node_map:
        node = node_map[node_id]
        if node["code_content"]:
            return node["code_content"]
        # Fallback to parent path
        if node["type"] in ("class", "function"):
            parent_path = node["path"]
            if parent_path in node_map and node_map[parent_path]["code_content"]:
                return node_map[parent_path]["code_content"]
                
    # 2. Match by exact defined name or substring
    for n in nodes:
        if n["name"] == node_id or node_id in n["id"]:
            if n["code_content"]:
                return n["code_content"]
            parent_path = n["path"]
            if parent_path in node_map and node_map[parent_path]["code_content"]:
                return node_map[parent_path]["code_content"]
                
    return f"Error: Node ID '{node_id}' could not be resolved to any indexed modules or definitions."
