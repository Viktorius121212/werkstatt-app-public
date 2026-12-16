"""KI ohne langes "Nachdenken": /no_think + enable_thinking=false, mit Rueckfall."""

import http.server
import json
import threading

import app.ki as ki


def ki_server(streng: bool):
    anfragen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            anfragen.append(body)
            if streng and "chat_template_kwargs" in body:  # Server kennt die Einstellung nicht
                self.send_response(400)
                self.end_headers()
                return
            text = '<think>erst {"teile": [99]} ueberlegen</think>{"teile": [], "arbeit": [], "fehlt": []}'
            antwort = json.dumps({"choices": [{"message": {"content": text}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(antwort)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, anfragen


def test_ohne_nachdenken(monkeypatch):
    server, anfragen = ki_server(streng=False)
    monkeypatch.setattr(ki, "KI_URL", f"http://127.0.0.1:{server.server_port}/v1")
    assert ki.frage_ki("Bremse", []) == {"teile": [], "arbeit": [], "fehlt": []}  # <think> ignoriert
    assert len(anfragen) == 1
    assert anfragen[0]["messages"][0]["content"] == "/no_think"
    assert anfragen[0]["chat_template_kwargs"] == {"enable_thinking": False}
    server.shutdown()


def test_rueckfall_wenn_server_einstellung_nicht_kennt(monkeypatch):
    server, anfragen = ki_server(streng=True)
    monkeypatch.setattr(ki, "KI_URL", f"http://127.0.0.1:{server.server_port}/v1")
    assert ki.frage_ki("Bremse", []) == {"teile": [], "arbeit": [], "fehlt": []}
    assert len(anfragen) == 2 and "chat_template_kwargs" not in anfragen[1]
    server.shutdown()
