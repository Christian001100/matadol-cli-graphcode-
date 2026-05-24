import json
import requests
from typing import Optional, Dict, Any, Tuple
from graphcode.auth import load_auth

def get_active_client_config() -> Tuple[str, Dict[str, Any]]:
    """Load active configuration from auth.json and identify provider settings."""
    config = load_auth()
    provider = config.get("active_provider")
    if not provider:
        raise ValueError("No active AI provider configured. Please run 'graphcode login' first.")
    return provider, config

def call_gemini(prompt: str, system_instruction: Optional[str], config: Dict[str, Any]) -> str:
    """Call Google Gemini Generative Language API via direct raw HTTP requests."""
    api_key = config.get("gemini_api_key")
    if not api_key:
        raise ValueError("Gemini API key is not configured. Please run 'graphcode login gemini'.")
        
    # We will target gemini-2.5-flash by default as requested/configured, fallback to gemini-1.5-flash
    model = "gemini-2.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    
    headers = {"Content-Type": "application/json"}
    
    # Structure contents payload
    payload: Dict[str, Any] = {
        "contents": [
            {
                "parts": [
                    {"text": prompt}
                ]
            }
        ]
    }
    
    # Structure system instructions payload
    if system_instruction:
        payload["systemInstruction"] = {
            "parts": [
                {"text": system_instruction}
            ]
        }
        
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=60)
        if response.status_code == 200:
            resp_data = response.json()
            try:
                text = resp_data["candidates"][0]["content"]["parts"][0]["text"]
                return text
            except (KeyError, IndexError):
                raise ValueError(f"Unexpected response structure from Gemini API: {json.dumps(resp_data)}")
        elif response.status_code == 404:
            # Fallback to 1.5-flash if 2.5-flash is not available in user's region/tier
            model = "gemini-1.5-flash"
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            response = requests.post(url, json=payload, headers=headers, timeout=60)
            if response.status_code == 200:
                resp_data = response.json()
                return resp_data["candidates"][0]["content"]["parts"][0]["text"]
                
        # Handle API error response
        error_msg = response.text
        try:
            err_json = response.json()
            if "error" in err_json:
                error_msg = err_json["error"].get("message", error_msg)
        except Exception:
            pass
        raise ValueError(f"Gemini API Error (HTTP {response.status_code}): {error_msg}")
        
    except requests.exceptions.RequestException as e:
        raise ValueError(f"Gemini API Request Connection Failed: {str(e)}")

def call_claude(prompt: str, system_instruction: Optional[str], config: Dict[str, Any]) -> str:
    """Call Anthropic Claude Messages API via direct raw HTTP requests."""
    api_key = config.get("claude_api_key")
    if not api_key:
        raise ValueError("Claude API Key is not configured. Please run 'graphcode login claude'.")
        
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json"
    }
    
    payload: Dict[str, Any] = {
        "model": "claude-3-5-sonnet-20241022",
        "max_tokens": 4000,
        "messages": [
            {"role": "user", "content": prompt}
        ]
    }
    
    if system_instruction:
        payload["system"] = system_instruction
        
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=60)
        if response.status_code == 200:
            resp_data = response.json()
            try:
                text = resp_data["content"][0]["text"]
                return text
            except (KeyError, IndexError):
                raise ValueError(f"Unexpected response structure from Claude API: {json.dumps(resp_data)}")
                
        # Handle API error response
        error_msg = response.text
        try:
            err_json = response.json()
            if "error" in err_json:
                error_msg = err_json["error"].get("message", error_msg)
        except Exception:
            pass
        raise ValueError(f"Claude API Error (HTTP {response.status_code}): {error_msg}")
        
    except requests.exceptions.RequestException as e:
        raise ValueError(f"Claude API Request Connection Failed: {str(e)}")

def call_groq(prompt: str, system_instruction: Optional[str], config: Dict[str, Any]) -> str:
    """Call Groq API via direct raw HTTP requests compatible with OpenAI chat completions."""
    api_key = config.get("groq_api_key")
    if not api_key:
        raise ValueError("Groq API key is not configured. Please run 'graphcode login groq'.")
        
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    
    messages = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})
    messages.append({"role": "user", "content": prompt})
    
    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": messages,
        "temperature": 0.2
    }
    
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=60)
        if response.status_code == 200:
            resp_data = response.json()
            try:
                text = resp_data["choices"][0]["message"]["content"]
                return text
            except (KeyError, IndexError):
                raise ValueError(f"Unexpected response structure from Groq API: {json.dumps(resp_data)}")
                
        # Handle API error response
        error_msg = response.text
        try:
            err_json = response.json()
            if "error" in err_json:
                error_msg = err_json["error"].get("message", error_msg)
        except Exception:
            pass
        raise ValueError(f"Groq API Error (HTTP {response.status_code}): {error_msg}")
        
    except requests.exceptions.RequestException as e:
        raise ValueError(f"Groq API Request Connection Failed: {str(e)}")

def generate_completion(prompt: str, system_instruction: Optional[str] = None) -> str:
    """Core function to execute structural LLM queries matching active credential configuration."""
    provider, config = get_active_client_config()
    
    if provider == "gemini":
        return call_gemini(prompt, system_instruction, config)
    elif provider == "claude":
        return call_claude(prompt, system_instruction, config)
    elif provider == "groq":
        return call_groq(prompt, system_instruction, config)
    else:
        raise ValueError(f"Unsupported provider specified: {provider}")

