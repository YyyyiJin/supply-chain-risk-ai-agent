from fastapi.testclient import TestClient


def test_api_and_embedding_headers(engine):
    from app.main import app

    with TestClient(app) as client:
        r = client.get("/")
        assert r.status_code == 200
        csp = r.headers["content-security-policy"]
        assert "frame-ancestors" in csp and "tableau.com" in csp
        assert "x-frame-options" not in r.headers
        meta = client.get("/api/meta").json()
        assert len(meta["applications"]) == 20
        res = client.post("/api/chat", json={"message": "Does GHSA-67mh-4wv8-2f99 affect me?",
                                             "my_tools": {"vite": "5.4.9"}}).json()
        assert res["intent"] == "advisory" and "esbuild@0.21.5" in res["answer"]
