"""Launch only the single-user preview on this machine."""
from pathlib import Path
import sys
from streamlit.web import cli

if __name__ == "__main__":
    app = Path(__file__).resolve().parent / "rag_evidence_app" / "app.py"
    sys.argv = ["streamlit", "run", str(app), "--server.address=127.0.0.1",
                 "--client.showSidebarNavigation=false", "--server.headless=true", "--browser.gatherUsageStats=false"]
    sys.exit(cli.main())
