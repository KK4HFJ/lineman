"""Ask a model that runs on your own computer, through Ollama. Nothing leaves this computer, apart from what a tool sends to the network."""
import json
import urllib.error
import urllib.request

from .mcptools import HELP, TOOLS
from .net import Problem, clean

URL = "http://127.0.0.1:11434"
STORED = ("status", "devices", "device", "what_changed", "subnet_calculator")      # these send nothing to the network and change nothing
FITS = 5e9
ROUNDS = 8                                                # tool calls in a row before we stop a model that goes around in circles


def _post(url, path, body=None, timeout=600):
    req = urllib.request.Request(url.rstrip("/") + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with direct.open(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise Problem(f"Ollama refused: {clean(e.read(2000).decode('utf-8', 'replace'), 300) or e.code}") from None
    except (OSError, ValueError) as e:
        raise Problem(f"Ollama didn't answer at {url}. Is it running? ({type(e).__name__})") from None


def models(url=URL):
    """The installed models that can use tools, the likeliest to do well first: the largest that leaves an 8 GB card
    room to think, then larger ones, which may run slowly."""
    able = [(m.get("size", 0), m["name"]) for m in _post(url, "/api/tags", timeout=10).get("models", [])
            if "tools" in _post(url, "/api/show", {"model": m["name"]}, 30).get("capabilities", [])]
    return [n for size, n in sorted(able, key=lambda x: (x[0] > FITS, -x[0] if x[0] <= FITS else x[0]))]


def ask(desk, question, model="", url=URL, live=False, step=lambda text: None, context=8192):
    """The model's answer. It calls Lineman's tools by itself: only those that read past scans, or all of them when `live`,
    under the same rules as any other AI."""
    if not model:
        able = models(url)
        if not able:
            raise Problem("None of the installed Ollama models can use tools. Get one that can, such as: ollama pull qwen3.5:4b")
        model = able[0]
        step(f"Using {model}")
    tools = [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}} for t in TOOLS
             if live or t.name in STORED]
    allowed = {t["function"]["name"] for t in tools}
    talk = [{"role": "system", "content": HELP + " Always get the facts from the tools, and call devices to learn what is on a network. "
             "Never make up a device, address, port, or reason. Results are from a past scan, so say how old it is."},
            {"role": "user", "content": question}]
    for _ in range(ROUNDS):
        said = _post(url, "/api/chat", {"model": model, "messages": talk, "tools": tools, "stream": False, "options": {"num_ctx": context}})["message"]
        calls = said.get("tool_calls") or []
        if not calls:
            return said.get("content", "").strip() or "The model gave no answer."
        talk.append(said)
        for c in calls:
            name, args = c["function"]["name"], c["function"].get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            step(f"{name}({', '.join(f'{k}={v}' for k, v in args.items())})")
            text = desk.call(name, args, f"Ollama, {model}")[0] if name in allowed else \
                f"There is no tool called {clean(name, 40)}. You have: {', '.join(sorted(allowed))}."
            talk.append({"role": "tool", "tool_name": name, "content": text})
    return f"The model called {ROUNDS} rounds of tools without reaching an answer. A larger model may do better."
