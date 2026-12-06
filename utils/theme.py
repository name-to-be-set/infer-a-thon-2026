from pathlib import Path

import streamlit as st


_THEMES_DIR = Path(__file__).resolve().parent.parent / "frontend"
_SUPPORTED_THEMES = {"light", "dark"}


def get_theme() -> str:
    """Return the active theme name, defaulting to light."""
    theme = st.session_state.get("theme", "light")
    if theme not in _SUPPORTED_THEMES:
        raise ValueError(f"Unsupported theme: {theme!r}")
    return theme


def load_css(theme: str) -> None:
    """Load and apply the stylesheet for a supported theme."""
    if theme not in _SUPPORTED_THEMES:
        raise ValueError(f"Unsupported theme: {theme!r}")

    css_path = _THEMES_DIR / f"{theme}.css"
    css = css_path.read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
