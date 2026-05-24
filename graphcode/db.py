import sqlite3
import os
import time
from pathlib import Path
from typing import List, Dict, Tuple, Any, Optional

CONFIG_DIR = Path.home() / ".config" / "graphcode"
DB_FILE = CONFIG_DIR / "graph.db"

def get_db_connection() -> sqlite3.Connection:
    """Get a connection to the SQLite database, ensuring directories are prepared."""
    if not CONFIG_DIR.exists():
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_DIR.chmod(0o700)
    # Set a 30s timeout to gracefully handle concurrent write lock contention
    conn = sqlite3.connect(str(DB_FILE), timeout=30.0)
    # Enable foreign keys
    conn.execute("PRAGMA foreign_keys = ON;")
    # Enable WAL mode for concurrent readers and writers
    conn.execute("PRAGMA journal_mode = WAL;")
    # Optimize disk synchronization frequency for WAL mode
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """Initialize SQLite tables for storing graph nodes, edges, and index metadata."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Check if table 'nodes' exists and has column 'project_path' to handle auto-migration
    try:
        cursor.execute("PRAGMA table_info(nodes);")
        columns = [row["name"] for row in cursor.fetchall()]
        if columns and "project_path" not in columns:
            cursor.execute("DROP TABLE IF EXISTS edges;")
            cursor.execute("DROP TABLE IF EXISTS nodes;")
            cursor.execute("DROP TABLE IF EXISTS metadata;")
            cursor.execute("DROP TABLE IF EXISTS global_metadata;")
            conn.commit()
    except Exception:
        pass
    
    # 1. Create nodes table supporting multiple projects
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS nodes (
        project_path TEXT NOT NULL,
        id TEXT NOT NULL,
        name TEXT NOT NULL,
        path TEXT NOT NULL,
        type TEXT NOT NULL,
        dense_summary TEXT,
        code_content TEXT,
        PRIMARY KEY (project_path, id)
    );
    """)
    
    # 2. Create edges table supporting multiple projects
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS edges (
        project_path TEXT NOT NULL,
        source TEXT NOT NULL,
        target TEXT NOT NULL,
        relationship TEXT NOT NULL,
        PRIMARY KEY (project_path, source, target, relationship),
        FOREIGN KEY (project_path, source) REFERENCES nodes(project_path, id) ON DELETE CASCADE,
        FOREIGN KEY (project_path, target) REFERENCES nodes(project_path, id) ON DELETE CASCADE
    );
    """)
    
    # 3. Create metadata table supporting multiple projects
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS metadata (
        project_path TEXT NOT NULL,
        key TEXT NOT NULL,
        value TEXT,
        PRIMARY KEY (project_path, key)
    );
    """)

    # 4. Create global_metadata table for active project tracking
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS global_metadata (
        key TEXT PRIMARY KEY,
        value TEXT
    );
    """)

    # 5. Create file_registry table supporting multiple projects
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS file_registry (
        project_path TEXT NOT NULL,
        file_path TEXT NOT NULL,
        last_modified INTEGER,
        content_hash TEXT,
        editor_origin TEXT,
        sync_status TEXT DEFAULT 'approved',
        PRIMARY KEY (project_path, file_path)
    );
    """)
    
    # Create indexes for high performance querying
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_nodes_proj ON nodes(project_path);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(project_path, type);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(project_path, source);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(project_path, target);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_file_registry_proj ON file_registry(project_path);")
    
    conn.commit()
    conn.close()

def clear_db(project_path: str = None):
    """Clear records from the tables. If project_path is specified, delete only that project."""
    conn = get_db_connection()
    cursor = conn.cursor()
    if project_path:
        cursor.execute("DELETE FROM edges WHERE project_path = ?;", (project_path,))
        cursor.execute("DELETE FROM nodes WHERE project_path = ?;", (project_path,))
        cursor.execute("DELETE FROM metadata WHERE project_path = ?;", (project_path,))
        cursor.execute("DELETE FROM file_registry WHERE project_path = ?;", (project_path,))
        # If the deleted project was the active project, clear the active project setting
        cursor.execute("SELECT value FROM global_metadata WHERE key = 'active_project_path';")
        row = cursor.fetchone()
        if row and row["value"] == project_path:
            cursor.execute("DELETE FROM global_metadata WHERE key = 'active_project_path';")
    else:
        cursor.execute("DELETE FROM edges;")
        cursor.execute("DELETE FROM nodes;")
        cursor.execute("DELETE FROM metadata;")
        cursor.execute("DELETE FROM file_registry;")
        cursor.execute("DELETE FROM global_metadata;")
    conn.commit()
    conn.close()

def save_graph_to_db(nodes: List[Dict[str, Any]], edges: List[Tuple[str, str, str]], metadata: Dict[str, str], project_path: str = None, file_registry_updates: List[Dict[str, Any]] = None):
    """Save the fully structured directed graph into the SQLite store inside a single transaction."""
    if not project_path:
        project_path = metadata.get("indexed_path") or "default_project"
        
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        # Clear existing entries for this project for fresh indexing
        cursor.execute("DELETE FROM edges WHERE project_path = ?;", (project_path,))
        cursor.execute("DELETE FROM nodes WHERE project_path = ?;", (project_path,))
        cursor.execute("DELETE FROM metadata WHERE project_path = ?;", (project_path,))
        
        # Prepare nodes with project_path
        nodes_to_insert = []
        for n in nodes:
            n_copy = dict(n)
            n_copy["project_path"] = project_path
            nodes_to_insert.append(n_copy)
            
        # Insert nodes
        cursor.executemany("""
        INSERT OR REPLACE INTO nodes (project_path, id, name, path, type, dense_summary, code_content)
        VALUES (:project_path, :id, :name, :path, :type, :dense_summary, :code_content)
        """, nodes_to_insert)
        
        # Prepare edges with project_path
        edges_to_insert = [(project_path, e[0], e[1], e[2]) for e in edges]
        
        # Insert edges
        cursor.executemany("""
        INSERT OR REPLACE INTO edges (project_path, source, target, relationship)
        VALUES (?, ?, ?, ?)
        """, edges_to_insert)
        
        # Insert metadata
        for k, v in metadata.items():
            cursor.execute("""
            INSERT OR REPLACE INTO metadata (project_path, key, value)
            VALUES (?, ?, ?)
            """, (project_path, k, v))
            
        # Set this project as the active project
        cursor.execute("""
        INSERT OR REPLACE INTO global_metadata (key, value)
        VALUES ('active_project_path', ?)
        """, (project_path,))
            
        # Update file registry under the same ACID transaction if provided
        if file_registry_updates:
            last_modified = int(time.time())
            for update in file_registry_updates:
                cursor.execute("""
                INSERT OR REPLACE INTO file_registry (project_path, file_path, last_modified, content_hash, editor_origin, sync_status)
                VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    project_path,
                    update["file_path"],
                    last_modified,
                    update["content_hash"],
                    update["editor_origin"],
                    update["sync_status"]
                ))

        conn.commit()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()

def get_active_project_path() -> Optional[str]:
    """Retrieve the current active project path from database."""
    if not DB_FILE.exists():
        return None
        
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='global_metadata';")
        if not cursor.fetchone():
            return None
            
        cursor.execute("SELECT value FROM global_metadata WHERE key = 'active_project_path';")
        row = cursor.fetchone()
        if row:
            return row["value"]
            
        # Fallback to the most recently indexed project in metadata if no active path set
        cursor.execute("SELECT DISTINCT project_path FROM metadata LIMIT 1;")
        row = cursor.fetchone()
        if row:
            proj = row["project_path"]
            cursor.execute("INSERT OR REPLACE INTO global_metadata (key, value) VALUES ('active_project_path', ?);", (proj,))
            conn.commit()
            return proj
    except Exception:
        pass
    finally:
        conn.close()
    return None

def set_active_project_path(project_path: str) -> bool:
    """Set the active project path in global metadata."""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        # Check if project exists in metadata
        cursor.execute("SELECT 1 FROM metadata WHERE project_path = ? LIMIT 1;", (project_path,))
        if not cursor.fetchone():
            return False
            
        cursor.execute("INSERT OR REPLACE INTO global_metadata (key, value) VALUES ('active_project_path', ?);", (project_path,))
        conn.commit()
        return True
    except Exception:
        return False
    finally:
        conn.close()

def list_indexed_projects() -> List[Dict[str, Any]]:
    """List all indexed projects and their metadata details."""
    if not DB_FILE.exists():
        return []
        
    conn = get_db_connection()
    cursor = conn.cursor()
    projects = []
    try:
        cursor.execute("SELECT DISTINCT project_path FROM metadata;")
        paths = [row["project_path"] for row in cursor.fetchall()]
        
        for p in paths:
            cursor.execute("SELECT key, value FROM metadata WHERE project_path = ?;", (p,))
            meta = {row["key"]: row["value"] for row in cursor.fetchall()}
            projects.append({
                "project_path": p,
                "metadata": meta
            })
    except Exception:
        pass
    finally:
        conn.close()
    return projects

def load_graph_from_db(project_path: str = None) -> Tuple[List[Dict[str, Any]], List[Tuple[str, str, str]], Dict[str, str]]:
    """Load the graph data from SQLite database for the selected or active project."""
    if not DB_FILE.exists():
        return [], [], {}
        
    if not project_path:
        project_path = get_active_project_path()
        
    if not project_path:
        return [], [], {}
        
    conn = get_db_connection()
    cursor = conn.cursor()
    
    try:
        # Fetch nodes
        cursor.execute("SELECT id, name, path, type, dense_summary, code_content FROM nodes WHERE project_path = ?", (project_path,))
        nodes = [dict(row) for row in cursor.fetchall()]
        
        # Fetch edges
        cursor.execute("SELECT source, target, relationship FROM edges WHERE project_path = ?", (project_path,))
        edges = [(row["source"], row["target"], row["relationship"]) for row in cursor.fetchall()]
        
        # Fetch metadata
        cursor.execute("SELECT key, value FROM metadata WHERE project_path = ?", (project_path,))
        metadata = {row["key"]: row["value"] for row in cursor.fetchall()}
    except Exception:
        nodes, edges, metadata = [], [], {}
    finally:
        conn.close()
        
    return nodes, edges, metadata

