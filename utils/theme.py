"""
Theme utilities for the WhatsApp Order Desk dashboard.

Provides load_css(name) to inject a theme CSS file into the Streamlit app,
plus helpers to persist and read the user's theme preference in session state.
"""

from pathlib import Path

import streamlit as st

_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

# Map theme names to CSS files.
_THEME_CSS = {
    "light": _FRONTEND_DIR / "light.css",
    "dark": _FRONTEND_DIR / "dark.css",
}


def load_css(name: str = "dark") -> None:
    """
    Read a CSS file from frontend/ and inject it into the Streamlit page.

    Parameters
    ----------
    name : str
        "light" or "dark". Defaults to "dark".
    """
    css_path = _THEME_CSS.get(name, _THEME_CSS["dark"])
    if css_path.exists():
        css = css_path.read_text(encoding="utf-8")
        st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    else:
        st.warning(f"Theme CSS not found: {css_path}")


def get_theme() -> str:
    """Return the current theme name from session state (default: dark)."""
    return st.session_state.get("theme", "dark")


def set_theme(name: str) -> None:
    """Persist the chosen theme name in session state."""
    st.session_state["theme"] = name


def render_theme_toggle() -> None:
    """Render a light/dark theme toggle in the sidebar."""
    current = get_theme()
    label = "☀️ Light" if current == "dark" else "🌙 Dark"
    if st.sidebar.button(label, key="theme_toggle", use_container_width=True):
        set_theme("light" if current == "dark" else "dark")
        st.rerun()
