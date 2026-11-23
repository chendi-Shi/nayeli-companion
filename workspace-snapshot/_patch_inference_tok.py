#!/usr/bin/env python3
"""Patch agentloom inference.load_model tokenizer for TokenizersBackend / local paths."""
from pathlib import Path

path = Path("/home/bysx/agentloom/src/agentloom/inference.py")
text = path.read_text(encoding="utf-8")
bak = path.with_suffix(".py.bak_tok")
if not bak.exists():
    bak.write_text(text, encoding="utf-8")

old = '''        device = "mps" if torch.backends.mps.is_available() else ("cuda" if torch.cuda.is_available() else "cpu")
        dtype = torch.bfloat16 if device == "cuda" else torch.float32
        tokenizer = AutoTokenizer.from_pretrained(base_model)
        model = AutoModelForCausalLM.from_pretrained(base_model, dtype=dtype)
'''

new = '''        device = "mps" if torch.backends.mps.is_available() else ("cuda" if torch.cuda.is_available() else "cpu")
        dtype = torch.bfloat16 if device == "cuda" else torch.float32
        tok_kwargs = {"trust_remote_code": True, "local_files_only": Path(base_model).expanduser().exists()}
        try:
            tokenizer = AutoTokenizer.from_pretrained(base_model, **tok_kwargs)
        except ValueError as exc:
            # MiniCPM / 新版 tokenizers 写出 tokenizer_class=TokenizersBackend，旧 transformers 不认
            if "TokenizersBackend" not in str(exc) and "does not exist" not in str(exc):
                raise
            from transformers import PreTrainedTokenizerFast

            tokenizer = PreTrainedTokenizerFast.from_pretrained(base_model, **tok_kwargs)
        model = AutoModelForCausalLM.from_pretrained(base_model, dtype=dtype, trust_remote_code=True, local_files_only=tok_kwargs["local_files_only"])
'''

if "PreTrainedTokenizerFast.from_pretrained" in text:
    print("already patched")
else:
    if old not in text:
        raise SystemExit("load_model block not found")
    if "from pathlib import Path" not in text:
        text = text.replace("from pathlib import Path\n", "from pathlib import Path\n", 1)
        if "from pathlib import Path" not in text:
            text = text.replace("from typing import Any\n", "from pathlib import Path\nfrom typing import Any\n", 1)
    text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    print("patched inference.py")

# ensure Path imported
text = path.read_text(encoding="utf-8")
if "from pathlib import Path" not in text:
    text = text.replace("from typing import Any\n", "from pathlib import Path\nfrom typing import Any\n", 1)
    path.write_text(text, encoding="utf-8")
    print("added Path import")
print("done")
