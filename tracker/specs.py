"""Read CPU, GPU, RAM and SSD from messy shop titles and check them against the rules."""
import re
from dataclasses import dataclass

RAM_SIZES = {8, 12, 16, 24, 32, 48, 64, 96, 128}


@dataclass
class Specs:
    cpu: str = ""
    cpu_ok: bool = False
    gpu: str = ""
    ram_gb: int = 0
    ssd_gb: int = 0


def clean(text: str) -> str:
    text = re.sub(r"[™®©\u200b]", "", text or "")
    # Marketing such as "Ultra 7 255H (Beats Intel i7-14700)" names a CPU the laptop lacks.
    text = re.sub(r"\(?\s*(beats?|better than|faster than|>)\s+[^)|,/]*\)?", " ", text, flags=re.I)
    return re.sub(r"\s+", " ", text)


def parse_cpu(text: str, rules: dict) -> tuple[str, bool]:
    m = re.search(r"\bultra\s*([579])\s*(?:processor\s*)?(\d{3})\s*(hx|h|u|v)?\b", text, re.I)
    if m:
        tier, model, suffix = int(m[1]), int(m[2]), (m[3] or "").upper()
        ok = (tier >= rules["intel_ultra_min_tier"] and model >= rules["intel_ultra_min_model"]
              and suffix in ("H", "HX"))
        return f"Core Ultra {tier} {model}{suffix}", ok

    m = re.search(r"\bryzen\s*ai\s*(?:max\+?\s*)?([3579])\s*(?:hx\s*|h\s*)?(?:pro\s*)?(\d{3})\b", text, re.I)
    if m:
        ok = int(m[1]) >= 7 and int(m[2]) >= rules["ryzen_ai_min_model"]
        return f"Ryzen AI {m[1]} {m[2]}", ok

    m = re.search(r"\bryzen\s*([3579])\s*(?:(?:octa|hexa|deca)[\s-]*core\s*)?-?\s*(\d{3,4})\s*(hx3d|hx|hs|h|u)?\b", text, re.I)
    if m:
        tier, model, suffix = int(m[1]), int(m[2]), (m[3] or "").upper()
        if model < 1000:
            ok = tier >= 7 and model >= rules["ryzen_min_model"]
        else:
            ok = rules["ryzen_hx_allowed"] and tier >= 7 and model >= 8000 and suffix.startswith("HX")
        return f"Ryzen {tier} {model}{suffix}", ok

    m = re.search(r"\bi([3579])\s*-?\s*(\d{4,5})\s*(hx|hk|h|u|p)?\b", text, re.I)
    if not m:   # "Core i7 14th Gen 14650HX"
        m = re.search(r"\bi([3579])\b.{0,30}?\b(1\d{4})\s*(hx|hk|h|u|p)\b", text, re.I)
    if m:
        digits = m[2]
        gen = int(digits[:2]) if len(digits) == 5 else int(digits[0])
        ok = int(m[1]) >= 5 and gen >= rules["intel_core_min_gen"] and (m[3] or "H").upper() in ("H", "HX", "HK")
        return f"Core i{m[1]}-{digits}{(m[3] or '').upper()}", ok

    tier = re.search(r"\bi([3579])\b", text, re.I)
    gen = re.search(r"\b(\d{1,2})\s*th\s*gen", text, re.I)
    if tier and gen:
        ok = int(tier[1]) >= 5 and int(gen[1]) >= rules["intel_core_min_gen"]
        return f"Core i{tier[1]} {gen[1]}th gen", ok
    return "", False


def parse_ram(text: str) -> int:
    m = re.search(r"\b(\d{1,3})\s*GB\s*(?:LP)?(?:DDR\d|RAM)\b", text, re.I)
    if m and int(m[1]) in RAM_SIZES:
        return int(m[1])
    # Remove graphics memory and storage, then take the first sensible size left.
    rest = re.sub(r"RTX\s*\d{4}\s*(?:Ti)?\s*[-(/,]?\s*[468]\s*GB", " ", text, flags=re.I)
    rest = re.sub(r"\d{1,2}\s*GB\s*[-(]?\s*(?:GDDR\d|graphics?|graph\b|VRAM|NVIDIA|GeForce|RTX)", " ", rest, flags=re.I)
    rest = re.sub(r"\d{3,4}\s*GB", " ", rest, flags=re.I)
    for m in re.finditer(r"\b(\d{1,3})\s*GB\b", rest, re.I):
        if int(m[1]) in RAM_SIZES:
            return int(m[1])
    return 0


def parse_ssd(text: str) -> int:
    for m in re.finditer(r"\b(\d{1,4})\s*(TB|GB)\b(?=(.{0,14}))", text, re.I):
        size, unit, after = int(m[1]), m[2].upper(), m[3]
        if re.match(r"\s*(external|HDD|hard)", after, re.I):
            continue
        if unit == "TB" and size <= 8:
            return size * 1000
        if unit == "GB" and size in (256, 512, 1000, 1024, 2048):
            return 1000 if size == 1024 else 2000 if size == 2048 else size
    return 0


def parse(text: str, rules: dict) -> Specs:
    text = clean(text)
    cpu, ok = parse_cpu(text, rules)
    gpu = re.search(r"RTX\s*-?\s*(\d{4})\s*(Ti)?\b", text, re.I)
    return Specs(cpu, ok, (gpu[1] + (" Ti" if gpu[2] else "")) if gpu else "", parse_ram(text), parse_ssd(text))


def problems(text: str, rules: dict) -> list[str]:
    """Empty list means the laptop matches every rule."""
    s = parse(text, rules)
    out = []
    if re.search(r"refurbish|renewed|pre-?owned|\bused\b|open box", text, re.I):
        out.append("not new")
    for word in rules.get("exclude") or []:
        if re.search(rf"\b{re.escape(word)}\b", text, re.I):
            out.append(f"excluded {word}")
    if not s.cpu_ok:
        out.append(f"CPU {s.cpu or 'unknown'}")
    if not s.gpu or int(s.gpu[:4]) < rules["gpu_min"]:
        out.append(f"GPU {s.gpu or 'unknown'}")
    if s.ram_gb < rules["min_ram_gb"]:
        out.append(f"RAM {s.ram_gb or 'unknown'}")
    if s.ssd_gb < rules["min_ssd_gb"]:
        out.append(f"SSD {s.ssd_gb or 'unknown'}")
    return out


def match_card(text: str, slug: str, rules: dict) -> str:
    """The laptop's name if a category-page card fits the rules, otherwise ''.

    Shops cut long titles ("...NVIDIA GeFo..."), so missing details are read from the words in the
    product link. Anything the card does say must still fit the rules."""
    name = slug.replace("-", " ")
    if not problems(text, rules):
        found = parse(text, rules)
    elif problems(name, rules) or any(not p.endswith("unknown") for p in problems(text, rules)):
        return ""
    else:
        found = parse(name, rules)
    # The specs go first, so the right budget is used and the GPU is visible in the log and the mail.
    return f"RTX {found.gpu}, {found.cpu}, {found.ram_gb}GB RAM, {found.ssd_gb // 1000}TB SSD | {name[:120]}"
