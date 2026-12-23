"""Use the machine's own file and folder pickers for the local Streamlit app."""
from ipaddress import ip_address
from pathlib import Path
from subprocess import SubprocessError

import streamlit as st

from rag_core.connectors.capabilities import detect
from rag_core.policy import permitted, roots
from rag_evidence_app.native_picker import Kind, pick_path


def _start_folder(location: str) -> Path:
    """Start at the current folder or the parent of the selected file."""
    if location:
        try:
            path = Path(location).expanduser().absolute()
            folder = path if path.is_dir() else path.parent
            if permitted(folder) and folder.is_dir():
                return folder
        except (OSError, RuntimeError, ValueError):
            pass  # A pasted path may be incomplete or no longer available.
    allowed = roots()
    if not allowed:
        return Path.home()
    return next((root for root in allowed if root.is_dir()), allowed[0])


def _browse(kind: Kind) -> None:
    """Keep the current source on cancellation, invalid selections or desktop errors."""
    state = st.session_state
    try:
        selected = pick_path(kind, _start_folder(state.rag_source_path))
        if selected is None:
            return
        if not permitted(selected):
            st.warning("Choose a source inside the configured source roots.")
        elif kind == "file" and (not selected.is_file() or not detect(selected)):
            st.warning("Choose an available file in a supported format.")
        elif kind == "folder" and not selected.is_dir():
            st.warning("That folder is unavailable. Choose another folder.")
        else:
            state.rag_source_path = str(selected)
    except (OSError, SubprocessError, RuntimeError, ValueError):
        st.warning("The desktop picker is unavailable. Paste a file or folder path instead.")


def path_input(default: str) -> str:
    # Keep a separate copy because Streamlit removes widget keys between pages.
    state = st.session_state
    state.setdefault("rag_source_path", state.get("last_source", default))
    field, file_button, folder_button = st.columns([4, 1.15, 1.35], vertical_alignment="bottom")
    # Update the path before creating its widget so discovery sees the choice immediately.
    if file_button.button("Browse file", icon=":material/description:", width="stretch"):
        _browse("file")
    if folder_button.button("Browse folder", icon=":material/folder_open:", width="stretch"):
        _browse("folder")
    location = field.text_input(
        "File or folder path", key="rag_source_path", placeholder="Paste a path or browse this machine"
    ).strip()
    state.last_source = location
    return location


def _is_loopback(address: str | None) -> bool:
    """Accept numeric loopback addresses, including IPv4 mapped into IPv6."""
    if not address:
        return False
    try:
        ip = ip_address(address)
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback


def require_local_session() -> None:
    """Require a local-only server before showing any files or history."""
    # Streamlit deliberately returns None for clients on 127.0.0.1 and ::1.
    # The server binding is the primary check, even when a client IP is present.
    if not _is_loopback(st.get_option("server.address")):
        st.error(
            "This app needs a local-only Streamlit server. Stop Streamlit and run "
            "`python work/run_local.py` from the workspace root."
        )
        st.stop()

    peer = st.context.ip_address
    if peer is not None and not _is_loopback(peer):
        st.error("Open this app on the same machine that is running Streamlit.")
        st.stop()
