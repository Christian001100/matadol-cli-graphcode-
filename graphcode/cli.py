import typer
import time
from pathlib import Path
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from graphcode.auth import (
    save_auth, purge_auth, load_auth,
    validate_gemini_api_key, validate_claude_api_key, validate_groq_api_key
)
from graphcode.db import init_db, clear_db
from graphcode.analyzer import run_analysis_and_store
from graphcode.chat import run_chat_repl

app = typer.Typer(
    name="GraphCode",
    help="High-performance topological local codebase relationship graph CLI and semantic querying assistant.",
    no_args_is_help=True
)

console = Console()

@app.command()
def login(
    provider: str = typer.Argument(..., help="AI LLM Provider to configure: 'gemini', 'claude', or 'groq'")
):
    """
    Authenticate and set up active provider API keys with instant handshake validation.
    """
    provider = provider.lower().strip()
    if provider not in ("gemini", "claude", "groq"):
        console.print("[bold red]Error: Unsupported provider. GraphCode currently supports 'gemini', 'claude', or 'groq'.[/bold red]")
        raise typer.Exit(code=1)
        
    config = load_auth()
    
    if provider == "gemini":
        console.print(Panel(
            "[bold cyan]Gemini API Authentication Setup[/bold cyan]\n"
            "This will authenticate Gemini. Standard API Key will be validated via a live handshake.",
            title="Gemini Login", border_style="cyan"
        ))
        
        api_key = Prompt.ask("[bold yellow]Enter your Gemini API Key[/bold yellow]", password=True).strip()
        if not api_key:
            console.print("[bold red]Error: API Key cannot be empty.[/bold red]")
            raise typer.Exit(code=1)
            
        with console.status("[bold blue]Performing test handshake with Gemini Generative Language API...[/bold blue]") as status:
            is_valid = validate_gemini_api_key(api_key)
            
        if is_valid:
            config["active_provider"] = "gemini"
            config["gemini_api_key"] = api_key
            save_auth(config)
            console.print(Panel(
                "[bold green]Authentication Successful![/bold green]\n"
                "Gemini API key is validated and stored securely.",
                title="Success", border_style="green"
            ))
        else:
            console.print("[bold red]Handshake Failed: The API key provided appears to be invalid or restricted. Please check and try again.[/bold red]")
            raise typer.Exit(code=1)
            
    elif provider == "claude":
        console.print(Panel(
            "[bold cyan]Anthropic Claude API Authentication Setup[/bold cyan]\n"
            "Your Anthropic API key will be validated via a live messages handshake.",
            title="Claude Login", border_style="magenta"
        ))
        
        api_key = Prompt.ask("[bold yellow]Enter your Anthropic Claude API Key[/bold yellow]", password=True).strip()
        if not api_key:
            console.print("[bold red]Error: API Key cannot be empty.[/bold red]")
            raise typer.Exit(code=1)
            
        with console.status("[bold blue]Performing test handshake with Anthropic Claude API...[/bold blue]") as status:
            is_valid = validate_claude_api_key(api_key)
            
        if is_valid:
            config["active_provider"] = "claude"
            config["claude_api_key"] = api_key
            save_auth(config)
            console.print(Panel(
                "[bold green]Authentication Successful![/bold green]\n"
                "Claude API key is validated and stored securely.",
                title="Success", border_style="green"
            ))
        else:
            # Note: 401 or network failures trigger invalid.
            console.print("[bold red]Handshake Failed: The API key provided appears to be invalid or restricted. Please check and try again.[/bold red]")
            raise typer.Exit(code=1)

    elif provider == "groq":
        console.print(Panel(
            "[bold cyan]Groq API Authentication Setup[/bold cyan]\n"
            "Your Groq API key will be validated via a live completion handshake.",
            title="Groq Login", border_style="yellow"
        ))
        
        api_key = Prompt.ask("[bold yellow]Enter your Groq API Key[/bold yellow]", password=True).strip()
        if not api_key:
            console.print("[bold red]Error: API Key cannot be empty.[/bold red]")
            raise typer.Exit(code=1)
            
        with console.status("[bold blue]Performing test handshake with Groq API...[/bold blue]") as status:
            is_valid = validate_groq_api_key(api_key)
            
        if is_valid:
            config["active_provider"] = "groq"
            config["groq_api_key"] = api_key
            save_auth(config)
            console.print(Panel(
                "[bold green]Authentication Successful![/bold green]\n"
                "Groq API key is validated and stored securely.",
                title="Success", border_style="green"
            ))
        else:
            console.print("[bold red]Handshake Failed: The API key provided appears to be invalid or restricted. Please check and try again.[/bold red]")
            raise typer.Exit(code=1)

@app.command()
def logout():
    """
    Purge stored local authentication keys and credentials securely.
    """
    purge_auth()
    # Also purge the database to clean up structural indexing storage
    clear_db()
    console.print(Panel(
        "[bold green]Logout Complete[/bold green]\n"
        "Local credentials, session configurations, and indexed graphs have been securely purged.",
        title="Success", border_style="green"
    ))

@app.command()
def index(
    path: str = typer.Argument(..., help="Path of the codebase directory to scan and build topology graph for")
):
    """
    Recursively scan target folder, extract topological relations, compress similar files, and index into SQLite.
    """
    root_path = Path(path).resolve()
    if not root_path.exists() or not root_path.is_dir():
        console.print(f"[bold red]Error: Path '{path}' is not a valid directory.[/bold red]")
        raise typer.Exit(code=1)
        
    console.print(Panel(
        f"Scanning and indexing codebase at: [yellow]{root_path}[/yellow]\n"
        f"Excluding: node_modules, .git, and common virtual environment folders.",
        title="GraphCode Indexer", border_style="blue"
    ))
    
    # Initialize the SQLite tables
    init_db()
    
    start_time = time.time()
    with console.status("[bold blue]Scanning files and constructing dependency graph topology...[/bold blue]") as status:
        try:
            nodes_count, edges_count = run_analysis_and_store(root_path)
        except Exception as e:
            console.print(f"[bold red]Indexing Failed:[/bold red] {str(e)}")
            raise typer.Exit(code=1)
            
    elapsed = time.time() - start_time
    
    if nodes_count == 0:
        console.print("[bold yellow]Warning: No supported source files (.py, .js, .ts, .jsx, .tsx) were found to index.[/bold yellow]")
    else:
        console.print(Panel(
            f"[bold green]Topological Indexing Complete![/bold green]\n\n"
            f"Indexed Scale: [cyan]{nodes_count} nodes[/cyan] | [cyan]{edges_count} structural edges[/cyan]\n"
            f"Execution Time: [cyan]{elapsed:.2f} seconds[/cyan]\n"
            f"Stored Path: [yellow]~/.config/graphcode/graph.db[/yellow]",
            title="Success", border_style="green"
        ))

@app.command()
def chat():
    """
    Start the interactive GraphCode semantic query REPL to chat with the indexed codebase.
    """
    # Verify active credentials
    try:
        config = load_auth()
        provider = config.get("active_provider")
        if not provider:
            raise ValueError("No active provider")
        if provider == "gemini" and not config.get("gemini_api_key"):
            raise ValueError("Missing Gemini Key")
        if provider == "claude" and not config.get("claude_api_key"):
            raise ValueError("Missing Claude Key")
        if provider == "groq" and not config.get("groq_api_key"):
            raise ValueError("Missing Groq Key")
    except Exception:
        console.print("[bold red]Error: GraphCode is not authenticated. Please run 'graphcode login [gemini|claude|groq]' first.[/bold red]")
        raise typer.Exit(code=1)
        
    run_chat_repl()

@app.command()
def projects():
    """
    List all indexed codebase projects and highlight the active one.
    """
    from graphcode.db import list_indexed_projects, get_active_project_path
    from rich.table import Table
    
    projects_list = list_indexed_projects()
    if not projects_list:
        console.print("[bold yellow]No projects are currently indexed in the local database.[/bold yellow]")
        console.print("Use `graphcode index <path>` to index your first codebase.")
        return
        
    active_path = get_active_project_path()
    
    table = Table(title="Indexed Codebase Projects", border_style="blue")
    table.add_column("Status", justify="center")
    table.add_column("Project Path", style="bold yellow")
    table.add_column("Scale", style="cyan")
    table.add_column("Last Indexed", style="dim")
    
    for p in projects_list:
        path = p["project_path"]
        meta = p["metadata"]
        
        is_active = path == active_path
        status = "[green]● ACTIVE[/green]" if is_active else "[dim]○[/dim]"
        scale = f"{meta.get('total_nodes', '0')} nodes | {meta.get('total_edges', '0')} edges"
        
        try:
            from datetime import datetime
            timestamp = float(meta.get('index_timestamp', 0))
            last_indexed = datetime.fromtimestamp(timestamp).strftime('%Y-%m-%d %H:%M:%S') if timestamp else "N/A"
        except Exception:
            last_indexed = meta.get('index_timestamp', 'N/A')
            
        table.add_row(status, path, scale, last_indexed)
        
    console.print(table)


@app.command()
def select(
    path: str = typer.Argument(..., help="Path of the indexed codebase project to activate")
):
    """
    Switch the active project context to the specified path.
    """
    from graphcode.db import set_active_project_path
    resolved_path = str(Path(path).resolve())
    
    success = set_active_project_path(resolved_path)
    if success:
        console.print(Panel(
            f"[bold green]Active project context updated successfully![/bold green]\n"
            f"Active Workspace: [yellow]{resolved_path}[/yellow]",
            title="Context Switch", border_style="green"
        ))
    else:
        console.print(f"[bold red]Error: Project path '{resolved_path}' could not be activated.[/bold red]")
        console.print("Ensure that you have indexed this path first by running `graphcode index <path>`.")
        raise typer.Exit(code=1)


@app.command("install-hook")
def install_hook(
    path: str = typer.Argument(None, help="Path to the target git repository (defaults to active project or current directory)")
):
    """
    Install the GraphCode editor-agnostic, permission-gated pre-commit Git hook.
    """
    import sys
    from pathlib import Path
    
    if not path:
        from graphcode.db import get_active_project_path
        path = get_active_project_path() or os.getcwd()
        
    project_path = Path(path).resolve()
    git_dir = project_path / ".git"
    
    if not git_dir.exists() or not git_dir.is_dir():
        console.print(f"[bold red]Error: '{project_path}' is not a Git repository root.[/bold red]")
        console.print("Make sure you are pointing to the root directory containing your `.git` folder.")
        raise typer.Exit(code=1)
        
    hooks_dir = git_dir / "hooks"
    hooks_dir.mkdir(exist_ok=True)
    
    pre_commit_hook = hooks_dir / "pre-commit"
    
    # Resolve the active python interpreter executing this CLI
    python_exec = sys.executable
    
    hook_content = f"""#!/bin/bash
# GraphCode Git Pre-Commit Hook
# Editor-agnostic, permission-gated codebase indexing interceptor.

echo "====================================================="
echo "  GraphCode: Checking staged files & authorizations...  "
echo "====================================================="

# Locate active Python interpreter
PYTHON_EXEC="{python_exec}"

if [ ! -f "$PYTHON_EXEC" ]; then
    PYTHON_EXEC="python3"
fi

# Fetch staged files
STAGED_FILES=$(git diff --cached --name-only)

if [ -z "$STAGED_FILES" ]; then
    echo "No staged changes detected. Commit approved."
    exit 0
fi

# Execute the sync controller Python module
"$PYTHON_EXEC" -m graphcode.sync_controller --project-path "{project_path}"

# Abort commit if exit code of python controller was non-zero
RESULT=$?

if [ $RESULT -ne 0 ]; then
    echo "====================================================="
    echo "  ✖ Aborting commit due to GraphCode validation errors. "
    echo "====================================================="
    exit 1
fi

echo "====================================================="
echo "  ✔ GraphCode: Commit and incremental sync approved! "
echo "====================================================="
exit 0
"""
    
    try:
        # Write pre-commit hook file
        with open(pre_commit_hook, "w") as f:
            f.write(hook_content)
            
        # Grant executable permissions (chmod +x)
        pre_commit_hook.chmod(pre_commit_hook.stat().st_mode | 0o111)
        
        console.print(Panel(
            f"[bold green]✔ Git pre-commit hook successfully installed![/bold green]\n\n"
            f"Target: [yellow]{pre_commit_hook}[/yellow]\n"
            f"Python: [cyan]{python_exec}[/cyan]\n"
            f"Project: [magenta]{project_path}[/magenta]",
            title="Hook Installation Success", border_style="green"
        ))
    except Exception as e:
        console.print(f"[bold red]Failed to install Git hook: {e}[/bold red]")
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()

