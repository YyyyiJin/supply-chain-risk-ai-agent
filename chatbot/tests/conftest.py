import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Tests run on the offline local build only (data/scri.db + data/docs), on any machine, and never read
# chatbot/.env or call Azure. app/config.py loads .env on import and its defaults are the Azure backends,
# so turn the .env loading off and force the local backends before anything imports app.config.
try:
    import dotenv

    dotenv.load_dotenv = lambda *args, **kwargs: False
except ImportError:
    pass

os.environ.update({
    "RELATIONAL_BACKEND": "sqlite",
    "DOCUMENT_BACKEND": "local",
    "GRAPH_BACKEND": "local",
    "SQL_MIRROR": "false",
    "SQL_MIRROR_OFFLINE": "false",
    "LLM_PROVIDER": "none",
})
for name in ("AZURE_SQL_CONNECTION_STRING", "COSMOS_ENDPOINT", "COSMOS_KEY", "GREMLIN_ENDPOINT", "GREMLIN_KEY"):
    os.environ.pop(name, None)


@pytest.fixture(scope="session")
def engine():
    from app.chatbot.engine import Engine
    from app.config import settings
    from app.datasources.factory import build_stores

    if not Path(settings.sqlite_path).exists():
        pytest.skip("data/scri.db not built; run scripts/build_data.sh")
    return Engine(build_stores(settings))
