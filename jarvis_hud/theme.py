"""Visual theme: font selection and the Qt stylesheet for JarvisHUD."""

from __future__ import annotations

from PyQt6.QtGui import QFontDatabase

UI_FONT_CANDIDATES = (
    "Inter",
    "SF Pro Display",
    "Lato",
    "Ubuntu",
    "Noto Sans",
    "Cantarell",
    "DejaVu Sans",
)
MONO_FONT_CANDIDATES = (
    "JetBrains Mono",
    "Fira Code",
    "Cascadia Code",
    "Ubuntu Mono",
    "Noto Sans Mono",
    "DejaVu Sans Mono",
)


def pick_font(candidates: tuple[str, ...], fallback: str) -> str:
    families = set(QFontDatabase.families())
    for candidate in candidates:
        if candidate in families:
            return candidate
    return fallback


def build_stylesheet(ui_font: str, mono_font: str) -> str:
    """Return the application-wide QSS.

    Qt stylesheets use 0-255 alpha values in ``rgba()``, so translucent
    surfaces are written as e.g. ``rgba(255, 255, 255, 16)``.
    """

    return f"""
* {{
    font-family: "{ui_font}";
    outline: none;
}}
QWidget {{
    color: #E8EEF9;
}}
#card {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #171B27, stop:0.42 #10131C, stop:1 #0A0C13);
    border: 1px solid rgba(125, 211, 252, 38);
    border-radius: 24px;
}}
#promptInput {{
    background: transparent;
    border: none;
    color: #F6F9FF;
    font-size: 21px;
    font-weight: 500;
    padding: 0px 2px;
    selection-background-color: rgba(94, 231, 255, 90);
    selection-color: #FFFFFF;
}}
#promptInput:disabled {{
    color: #A7B3C8;
}}
#escBadge {{
    background-color: rgba(255, 255, 255, 14);
    border: 1px solid rgba(255, 255, 255, 26);
    border-radius: 7px;
    color: #93A0B8;
    font-family: "{mono_font}";
    font-size: 10px;
    font-weight: 700;
    padding: 4px 8px;
}}
#divider {{
    background-color: rgba(255, 255, 255, 18);
    border: none;
    min-height: 1px;
    max-height: 1px;
}}
#statusDot {{
    color: #5EE7FF;
    font-size: 10px;
}}
#messageLabel {{
    color: #E9F0FB;
    font-size: 15px;
    font-weight: 600;
}}
#noticeLabel {{
    color: #FFC66D;
    font-size: 12px;
    font-weight: 500;
}}
#backendBadge {{
    border-radius: 9px;
    font-family: "{mono_font}";
    font-size: 10px;
    font-weight: 700;
    padding: 3px 9px;
}}
#backendBadge[backend="gemini"] {{
    background-color: rgba(94, 231, 255, 26);
    border: 1px solid rgba(94, 231, 255, 70);
    color: #8FEEFF;
}}
#backendBadge[backend="openrouter"] {{
    background-color: rgba(139, 124, 255, 32);
    border: 1px solid rgba(139, 124, 255, 80);
    color: #C0B6FF;
}}
#backendBadge[backend="offline"] {{
    background-color: rgba(91, 228, 155, 24);
    border: 1px solid rgba(91, 228, 155, 62);
    color: #91EABD;
}}
#actionRow {{
    background-color: rgba(255, 255, 255, 9);
    border: 1px solid rgba(255, 255, 255, 18);
    border-radius: 13px;
}}
#actionRow[tone="warn"] {{
    background-color: rgba(255, 180, 84, 14);
    border: 1px solid rgba(255, 180, 84, 60);
}}
#actionRow[state="ok"] {{
    background-color: rgba(91, 228, 155, 11);
    border: 1px solid rgba(91, 228, 155, 55);
}}
#actionRow[state="error"] {{
    background-color: rgba(255, 107, 122, 14);
    border: 1px solid rgba(255, 107, 122, 75);
}}
#actionTag {{
    border-radius: 7px;
    font-family: "{mono_font}";
    font-size: 10px;
    font-weight: 700;
    padding: 4px 7px;
}}
#actionTag[kind="app"] {{
    background-color: rgba(129, 140, 248, 34);
    border: 1px solid rgba(129, 140, 248, 76);
    color: #BAC2FF;
}}
#actionTag[kind="url"] {{
    background-color: rgba(94, 231, 255, 26);
    border: 1px solid rgba(94, 231, 255, 70);
    color: #8FEEFF;
}}
#actionTag[kind="youtube"] {{
    background-color: rgba(255, 99, 115, 30);
    border: 1px solid rgba(255, 99, 115, 78);
    color: #FFA3AE;
}}
#actionTag[kind="files"] {{
    background-color: rgba(91, 228, 155, 24);
    border: 1px solid rgba(91, 228, 155, 62);
    color: #91EABD;
}}
#actionTag[kind="shell"] {{
    background-color: rgba(255, 180, 84, 24);
    border: 1px solid rgba(255, 180, 84, 68);
    color: #FFD08A;
}}
#actionTitle {{
    color: #EEF3FC;
    font-size: 14px;
    font-weight: 600;
}}
#actionDetail {{
    color: #8E9BB1;
    font-size: 12px;
    font-weight: 500;
}}
#rowStatus {{
    font-size: 15px;
    font-weight: 700;
    color: #6F7C92;
}}
#rowStatus[state="ok"] {{
    color: #5BE49B;
}}
#rowStatus[state="error"] {{
    color: #FF6B7A;
}}
#confirmBox {{
    background-color: rgba(255, 180, 84, 16);
    border: 1px solid rgba(255, 180, 84, 66);
    border-radius: 15px;
}}
#confirmTitle {{
    color: #FFD08A;
    font-size: 14px;
    font-weight: 700;
}}
#confirmReason {{
    color: #E1BE8C;
    font-size: 12px;
    font-weight: 500;
}}
#confirmCommand {{
    background-color: rgba(0, 0, 0, 84);
    border: 1px solid rgba(255, 180, 84, 38);
    border-radius: 8px;
    color: #FFE4BD;
    font-family: "{mono_font}";
    font-size: 12px;
    font-weight: 500;
    padding: 8px 10px;
}}
#confirmNote {{
    color: #9D8D79;
    font-size: 11px;
}}
#cancelButton {{
    background-color: rgba(255, 255, 255, 16);
    border: 1px solid rgba(255, 255, 255, 28);
    border-radius: 9px;
    color: #D4DCEB;
    font-size: 13px;
    font-weight: 600;
    padding: 8px 18px;
}}
#cancelButton:hover {{
    background-color: rgba(255, 255, 255, 30);
}}
#cancelButton:focus {{
    border: 1px solid rgba(125, 211, 252, 150);
}}
#runButton {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #FFD27D, stop:1 #FFA53D);
    border: 1px solid rgba(255, 220, 160, 120);
    border-radius: 9px;
    color: #1C1306;
    font-size: 13px;
    font-weight: 700;
    padding: 8px 20px;
}}
#runButton:hover {{
    background-color: #FFD98F;
}}
#runButton:focus {{
    border: 1px solid #FFFFFF;
}}
#runButton:disabled, #cancelButton:disabled {{
    color: #7A7F8C;
    background-color: rgba(255, 255, 255, 10);
    border: 1px solid rgba(255, 255, 255, 14);
}}
#footerHint {{
    color: #6F7D94;
    font-size: 11px;
    font-weight: 500;
}}
#footerStatus {{
    color: #5F6C82;
    font-size: 11px;
    font-weight: 500;
}}
"""
