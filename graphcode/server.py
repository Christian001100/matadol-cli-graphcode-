from pathlib import Path
from typing import List, Dict, Any
from fastmcp import FastMCP
import graphcode.parser
import graphcode.analyzer
import graphcode.chat

# Initialize FastMCP Server
mcp = FastMCP("GraphCode")

@mcp.tool()
def index_workspace(directory_path: str) -> str:
    """
    Recursively parses a local workspace directory, populates structural AST dependency triplets, 
    calculates PageRank metrics, and commits the graph topology into the local SQLite database.
    """
    try:
        resolved_path = Path(directory_path).resolve()
        
        # Validate directory existence on the disk
        if not resolved_path.exists():
            return f"Error: The directory path '{directory_path}' does not exist on the local file system."
        if not resolved_path.is_dir():
            return f"Error: The path '{directory_path}' is a file, not a valid directory."
            
        # Forward execution to the parser directory-indexing wrapper API
        nodes_count, edges_count = graphcode.parser.index_codebase_directory(str(resolved_path))
        
        return (
            f"Success: GraphCode has indexed the workspace at '{resolved_path}' successfully.\n"
            f"Topology Scale: {nodes_count} nodes | {edges_count} structural edges committed to local SQLite storage."
        )
    except Exception as e:
        return f"Error during workspace indexing execution: {str(e)}"

@mcp.tool()
def get_codebase_map(project_path: str = None) -> str:
    """
    Retrieves a hyper-dense, token-compressed YAML structural blueprint of the workspace topology. 
    Use this map first to understand project dependencies and pinpoint targets before fetching full raw source files.
    """
    try:
        # Retrieve the top highly connected centrality hub nodes from the analyzer
        top_hubs = graphcode.analyzer.get_top_hubs(limit=15, project_path=project_path)
        if not top_hubs:
            return (
                "Warning: No indexed topology found in database.\n"
                "Please run the 'index_workspace' tool first to index your target workspace."
            )
            
        # Fetch the structural YAML compressed topological map text payload
        yaml_blueprint = graphcode.analyzer.compress_topology_to_yaml(project_path=project_path)
        return yaml_blueprint
    except Exception as e:
        return f"Error retrieving topological codebase blueprint map: {str(e)}"

@mcp.tool()
def fetch_node_source(node_id: str, project_path: str = None) -> str:
    """
    Resolves a highly targeted structural class, method, or function node ID back to its parent module, 
    extracts its exact raw file source code context, and returns it.
    """
    try:
        # Route the target node ID directly to the dynamic parent resolver logic
        source_context = graphcode.chat.resolve_parent_source_code(node_id, project_path=project_path)
        return source_context
    except Exception as e:
        return f"Error resolving or reading raw source code context for node '{node_id}': {str(e)}"

@mcp.tool()
def view_codebase_topology_graph(project_path: str = None) -> str:
    """
    Generates and returns a fully self-contained interactive HTML/JavaScript view 
    of the codebase dependency graph. The output includes real-time physics animations, 
    color-coded architectural nodes, and draggable relation links. 
    Useful when the user wants to visually explore or inspect the codebase structure.
    """
    try:
        html_payload = graphcode.analyzer.generate_graph_html(project_path=project_path)
        return html_payload
    except Exception as e:
        return f"Error generating codebase topology graph: {str(e)}"

@mcp.tool()
def list_indexed_projects() -> str:
    """
    Lists all codebases currently indexed and stored in the SQLite topology database.
    Shows the absolute project paths, node/edge scale, and current active selection.
    """
    try:
        from graphcode.db import list_indexed_projects, get_active_project_path
        projects = list_indexed_projects()
        if not projects:
            return "No projects are currently indexed in the local database. Run index_workspace first."
            
        active_path = get_active_project_path()
        
        lines = ["Indexed Codebase Projects in Database:", "====================================="]
        for p in projects:
            path = p["project_path"]
            meta = p["metadata"]
            active_marker = " * [ACTIVE]" if path == active_path else ""
            lines.append(
                f"- Path: {path}{active_marker}\n"
                f"  Scale: {meta.get('total_nodes', '0')} nodes | {meta.get('total_edges', '0')} edges\n"
                f"  Last Indexed: {meta.get('index_timestamp', 'N/A')}"
            )
        return "\n".join(lines)
    except Exception as e:
        return f"Error listing indexed projects: {str(e)}"

@mcp.tool()
def set_active_project(project_path: str) -> str:
    """
    Switches the active project database context to the specified project path.
    All subsequent queries (codebase maps, node source queries, graphs) will run against this codebase.
    """
    try:
        from graphcode.db import set_active_project_path
        success = set_active_project_path(project_path)
        if success:
            return f"Success: Switched active project context to '{project_path}'."
        else:
            return (
                f"Error: The project path '{project_path}' could not be activated.\n"
                f"Make sure the project has been indexed by running 'index_workspace' on it first."
            )
    except Exception as e:
        return f"Error setting active project context: {str(e)}"

if __name__ == "__main__":
    # Launch standard I/O transport channel natively across host sessions
    mcp.run()

