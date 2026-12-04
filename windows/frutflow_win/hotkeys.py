"""The dictation hotkey on Windows: key names, labels and validation.

flow.py keeps its hotkey tables keyed by macOS virtual keycodes. config.json
stores a hotkey as a name ("ctrl_r", "alt_r", "shift_l", ...) or "vk:N", so on
Windows the same names mean the same keys, and "vk:N" holds a WINDOWS
virtual-key code. install() swaps flow's tables and helpers for these, so the
config validation, Settings capture and display code in flow.py work as-is.

The "cmd" names map to the Windows keys, the platform's own system modifier,
so a config copied from a Mac still names a real key.
"""

from __future__ import annotations

from . import winplat as W

VK_BY_NAME = {
    "alt_l": W.VK_LMENU, "alt_r": W.VK_RMENU,
    "ctrl_l": W.VK_LCONTROL, "ctrl_r": W.VK_RCONTROL,
    "cmd_l": W.VK_LWIN, "cmd_r": W.VK_RWIN,
    "shift_l": W.VK_LSHIFT, "shift_r": W.VK_RSHIFT,
}
MODIFIER_VKS_BY_NAME = {
    "alt": {W.VK_LMENU, W.VK_RMENU},
    "ctrl": {W.VK_LCONTROL, W.VK_RCONTROL},
    "cmd": {W.VK_LWIN, W.VK_RWIN},
    "shift": {W.VK_LSHIFT, W.VK_RSHIFT},
}
MODIFIER_NAME_BY_VK = {vk: name for name, vk in VK_BY_NAME.items()}

DISPLAY_NAMES = {
    "alt": "Alt", "cmd": "Windows", "ctrl": "Ctrl", "shift": "Shift",
    "alt_r": "Right Alt", "alt_l": "Left Alt",
    "cmd_r": "Right Windows", "cmd_l": "Left Windows",
    "ctrl_r": "Right Ctrl", "ctrl_l": "Left Ctrl",
    "shift_r": "Right Shift", "shift_l": "Left Shift",
}
# What the key cap itself says — the popover's and HUD's key chip.
CAP_NAMES = {
    "alt": "Alt", "alt_l": "Alt", "alt_r": "Alt",
    "cmd": "Win", "cmd_l": "Win", "cmd_r": "Win",
    "ctrl": "Ctrl", "ctrl_l": "Ctrl", "ctrl_r": "Ctrl",
    "shift": "Shift", "shift_l": "Shift", "shift_r": "Shift",
}


def _build_labels() -> dict[int, str]:
    labels: dict[int, str] = {}
    for vk in range(0x41, 0x5B):
        labels[vk] = chr(vk)
    for vk in range(0x30, 0x3A):
        labels[vk] = chr(vk)
    for i in range(24):
        labels[0x70 + i] = f"F{i + 1}"
    for i in range(10):
        labels[0x60 + i] = f"Num {i}"
    labels.update({
        0x6A: "Num *", 0x6B: "Num +", 0x6D: "Num -", 0x6E: "Num .", 0x6F: "Num /",
        0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x13: "Pause",
        0x14: "Caps Lock", 0x1B: "Esc", 0x20: "Space",
        0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home",
        0x25: "Left Arrow", 0x26: "Up Arrow", 0x27: "Right Arrow", 0x28: "Down Arrow",
        0x2C: "Print Screen", 0x2D: "Insert", 0x2E: "Delete",
        0x5D: "Menu", 0x90: "Num Lock", 0x91: "Scroll Lock",
        0xA6: "Browser Back", 0xA7: "Browser Forward", 0xA8: "Browser Refresh",
        0xAA: "Browser Search", 0xAB: "Browser Favorites", 0xAC: "Browser Home",
        0xAD: "Mute", 0xAE: "Volume Down", 0xAF: "Volume Up",
        0xB0: "Next Track", 0xB1: "Previous Track", 0xB2: "Stop Media",
        0xB3: "Play/Pause", 0xB4: "Mail", 0xB5: "Media", 0xB6: "App 1", 0xB7: "App 2",
        0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
        0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'", 0xE2: "\\",
        W.VK_LMENU: "Left Alt", W.VK_RMENU: "Right Alt",
        W.VK_LCONTROL: "Left Ctrl", W.VK_RCONTROL: "Right Ctrl",
        W.VK_LSHIFT: "Left Shift", W.VK_RSHIFT: "Right Shift",
        W.VK_LWIN: "Left Windows", W.VK_RWIN: "Right Windows",
    })
    return labels


VK_LABELS = _build_labels()

VK_BY_LABEL: dict[str, int] = {}
for _vk, _label in VK_LABELS.items():
    VK_BY_LABEL.setdefault(_label.lower(), _vk)
VK_BY_LABEL.update({
    "esc": 0x1B, "escape": 0x1B, "spacebar": 0x20, "return": 0x0D,
    "del": 0x2E, "ins": 0x2D, "capslock": 0x14, "caps": 0x14,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "pgup": 0x21, "pgdn": 0x22, "menu": 0x5D, "apps": 0x5D,
})

# Keys you type with. A non-modifier hotkey is swallowed system-wide while
# früt Flow runs, so the Settings capture refuses these (config.json can still
# name one with vk:N for, say, a macro pad that sends a letter).
TYPING_VKS = frozenset(
    set(range(0x41, 0x5B)) | set(range(0x30, 0x3A))
    | {0x08, 0x09, 0x0D, 0x20, 0x25, 0x26, 0x27, 0x28, 0x2E}
    | {0xBA, 0xBB, 0xBC, 0xBD, 0xBE, 0xBF, 0xC0, 0xDB, 0xDC, 0xDD, 0xDE, 0xE2}
)


# Two or more modifiers held together, e.g. "ctrl+cmd" (Ctrl + Windows, the
# Windows default — Wispr Flow's too). Every key of a combo is a modifier, so
# it never types and keeps working in shortcuts; the combo is down while one
# key of EVERY part is held.
_COMBO_ORDER = ("ctrl", "alt", "shift", "cmd")


def _combo_parts(name: str) -> list[str] | None:
    parts = [p.strip() for p in str(name or "").strip().lower().split("+")]
    if len(parts) < 2 or any(p not in MODIFIER_VKS_BY_NAME and p not in VK_BY_NAME
                             for p in parts):
        return None
    if len(set(parts)) != len(parts):
        return None
    return parts


def combo_groups(name: str) -> list[frozenset[int]] | None:
    """The key groups of a combo hotkey (one set per part), or None for a
    single key."""
    parts = _combo_parts(name)
    if parts is None:
        return None
    return [frozenset(MODIFIER_VKS_BY_NAME.get(p) or {VK_BY_NAME[p]}) for p in parts]


def combo_name(vks) -> str:
    """The config name for the modifiers in `vks` held together: generic per
    kind (either Ctrl, either Windows key), in a fixed order."""
    kinds = set()
    for vk in vks:
        side = MODIFIER_NAME_BY_VK.get(vk)
        if side:
            kinds.add(side.split("_")[0])
    return "+".join(k for k in _COMBO_ORDER if k in kinds)


def parse_vk_binding(name: str) -> int | None:
    name = str(name or "").strip().lower()
    if not name:
        return None
    if name in VK_BY_NAME:
        return VK_BY_NAME[name]
    if name.startswith("vk:"):
        try:
            vk = int(name.split(":", 1)[1])
        except ValueError:
            return None
        return vk if 1 <= vk <= 254 else None
    return VK_BY_LABEL.get(name)


def hotkey_name_for_vk(vk: int) -> str:
    if vk in MODIFIER_NAME_BY_VK:
        return MODIFIER_NAME_BY_VK[vk]
    return f"vk:{int(vk)}"


def hotkey_display_name(name: str) -> str:
    raw = str(name or "").strip().lower()
    parts = _combo_parts(raw)
    if parts is not None:
        return " + ".join(CAP_NAMES[p] for p in parts)
    if raw in DISPLAY_NAMES:
        return DISPLAY_NAMES[raw]
    vk = parse_vk_binding(raw)
    if vk is not None:
        return VK_LABELS.get(vk, f"Key {vk}")
    return str(name or "")


def hotkey_glyph(name: str) -> str:
    """The short key-cap text for the popover's and HUD's key chip."""
    raw = str(name or "").strip().lower()
    parts = _combo_parts(raw)
    if parts is not None:
        return "+".join(CAP_NAMES[p] for p in parts)
    if raw in CAP_NAMES:
        return CAP_NAMES[raw]
    return hotkey_display_name(raw)


def valid_hotkey(name: str) -> bool:
    name = str(name or "").strip().lower()
    return (name in MODIFIER_VKS_BY_NAME or _combo_parts(name) is not None
            or parse_vk_binding(name) is not None)


def hotkey_capture_problem(vk: int) -> str | None:
    vk = int(vk)
    if vk in MODIFIER_NAME_BY_VK or vk not in TYPING_VKS:
        return None
    return f"{VK_LABELS.get(vk, f'Key {vk}')}: typing key"


def resolve_target_vks(name: str) -> set[int]:
    name = str(name or "").strip().lower()
    groups = combo_groups(name)
    if groups is not None:
        return set().union(*groups)
    if name in MODIFIER_VKS_BY_NAME:
        return set(MODIFIER_VKS_BY_NAME[name])
    vk = parse_vk_binding(name)
    if vk is not None:
        return {vk}
    raise ValueError(f"Unknown hotkey '{name}'. Click Change in Settings and press a key.")


def is_modifier_binding(target_vks) -> bool:
    return bool(target_vks) and all(vk in W.MODIFIER_VKS for vk in target_vks)


# The hands-free lock key is the key left of 1 (` on US keyboards), matched by
# its scan code so it is the same physical key on every layout — like the Mac
# build, which matches kVK_ANSI_Grave, a position.
LOCK_SCAN_CODE = 0x29


def install(flow_mod) -> None:
    """Point flow.py's hotkey tables and helpers at the Windows ones."""
    f = flow_mod
    f._VK_BY_NAME = VK_BY_NAME
    f._MODIFIER_VKS_BY_NAME = MODIFIER_VKS_BY_NAME
    f._MODIFIER_NAME_BY_VK = MODIFIER_NAME_BY_VK
    f._VK_LABELS = VK_LABELS
    f._VK_BY_LABEL = VK_BY_LABEL
    f._TYPING_VKS = TYPING_VKS
    f._VK_GRAVE = W.VK_OEM_3
    f._parse_vk_binding = parse_vk_binding
    f._hotkey_name_for_vk = hotkey_name_for_vk
    f._hotkey_display_name = hotkey_display_name
    f._hotkey_glyph = hotkey_glyph
    f._valid_hotkey = valid_hotkey
    f._hotkey_capture_problem = hotkey_capture_problem
    f.resolve_target_vks = resolve_target_vks
