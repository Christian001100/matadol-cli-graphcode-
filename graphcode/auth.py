import os
import json
import stat
import requests
from pathlib import Path
from typing import Dict, Any, Optional

CONFIG_DIR = Path.home() / ".config" / "graphcode"
AUTH_FILE = CONFIG_DIR / "auth.json"

def ensure_config_dir():
    """Create the config directory if it does not exist with secure permissions."""
    if not CONFIG_DIR.exists():
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        # Ensure secure directory permissions (rwx------)
        CONFIG_DIR.chmod(0o700)

def load_auth() -> Dict[str, Any]:
    """Load stored authentication configuration."""
    if not AUTH_FILE.exists():
        return {}
    try:
        with open(AUTH_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {}

def save_auth(config: Dict[str, Any]):
    """Save authentication configuration securely with owner-only access."""
    ensure_config_dir()
    
    # Write to a temporary file first or direct write, then enforce 0o600 permissions
    if AUTH_FILE.exists():
        os.chmod(AUTH_FILE, 0o600)
        
    with open(AUTH_FILE, "w") as f:
        json.dump(config, f, indent=2)
        
    # Enforce rw------- permissions
    AUTH_FILE.chmod(0o600)

def purge_auth():
    """Delete local auth credentials."""
    if AUTH_FILE.exists():
        AUTH_FILE.unlink()
    if CONFIG_DIR.exists() and not any(CONFIG_DIR.iterdir()):
        try:
            CONFIG_DIR.rmdir()
        except OSError:
            pass

def validate_gemini_api_key(api_key: str) -> bool:
    """Validate Gemini API key by making a lightweight model handshake request."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
    headers = {"Content-Type": "application/json"}
    payload = {
        "contents": [{"parts": [{"text": "Hello, quick check."}]}],
        "generationConfig": {"maxOutputTokens": 5}
    }
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=8)
        if response.status_code == 200:
            return True
        return False
    except Exception:
        return False

def validate_claude_api_key(api_key: str) -> bool:
    """Validate Claude API key by sending a minimal test message."""
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json"
    }
    payload = {
        "model": "claude-3-5-sonnet-20241022",
        "max_tokens": 5,
        "messages": [{"role": "user", "content": "Hi"}]
    }
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=8)
        # 200 OK or 400 with a specific prompt issue is fine, but invalid keys return 401
        if response.status_code == 200:
            return True
        return False
    except Exception:
        return False

def validate_groq_api_key(api_key: str) -> bool:
    """Validate Groq API key by sending a minimal test completion request."""
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": "llama-3.3-70b-versatile",
        "max_tokens": 5,
        "messages": [{"role": "user", "content": "Hi"}]
    }
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=8)
        if response.status_code == 200:
            return True
        return False
    except Exception:
        return False

