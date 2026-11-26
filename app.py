"""Bot de WhatsApp (Cloud API oficial) que só responde "R".

Não usa IA: o texto recebido nunca é lido para montar a resposta,
então nenhuma mensagem consegue mudar o que o bot envia.

Variáveis de ambiente obrigatórias:
  VERIFY_TOKEN     senha que você inventa e repete no painel da Meta
  APP_SECRET       chave secreta do app (painel da Meta)
  ACCESS_TOKEN     token de acesso da Cloud API
  PHONE_NUMBER_ID  ID do número no painel
  GRAPH_VERSION    versão da API mostrada no painel (formato vNN.0)
Opcional: PORT (padrão 8000)
"""
import hashlib
import hmac
import json
import os
import threading
import time
import urllib.request
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

RESPOSTA = "R"  # única saída possível
LIMITE_BYTES = 3 * 1024 * 1024


def exigir(nome):
    valor = os.environ.get(nome, "").strip()
    if not valor:
        raise SystemExit(f"Falta a variável de ambiente {nome}")
    return valor


VERIFY_TOKEN = exigir("VERIFY_TOKEN")
APP_SECRET = exigir("APP_SECRET")
ACCESS_TOKEN = exigir("ACCESS_TOKEN")
PHONE_NUMBER_ID = exigir("PHONE_NUMBER_ID")
GRAPH_VERSION = exigir("GRAPH_VERSION")

_vistos = OrderedDict()
_trava = threading.Lock()


def mensagem_nova(msg_id):
    """Evita responder duas vezes quando a Meta reenvia o mesmo evento."""
    with _trava:
        if msg_id in _vistos:
            return False
        _vistos[msg_id] = True
        if len(_vistos) > 10_000:
            _vistos.popitem(last=False)
        return True


def enviar_r(campo, destino):
    """campo é "to" (telefone) ou "recipient" (ID de usuário, sem telefone)."""
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{PHONE_NUMBER_ID}/messages"
    corpo = {
        "messaging_product": "whatsapp",
        campo: destino,
        "type": "text",
        "text": {"body": RESPOSTA},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(corpo).encode(),
        headers={
            "Authorization": f"Bearer {ACCESS_TOKEN}",
            "Content-Type": "application/json",
        },
    )
    for espera in (1, 3, 10, 30, None):  # até 5 tentativas
        try:
            with urllib.request.urlopen(req, timeout=15):
                return True
        except Exception as erro:  # em caso de falha, nada diferente é enviado
            print("Falha ao enviar:", erro)
            if espera is None:
                return False
            time.sleep(espera)


def processar(dados):
    for entrada in dados.get("entry", []):
        for mudanca in entrada.get("changes", []):
            for msg in mudanca.get("value", {}).get("messages", []):
                if msg.get("group_id"):  # só conversas individuais
                    continue
                if msg.get("from"):
                    campo, destino = "to", msg["from"]
                else:  # usuário com nome de usuário pode vir sem telefone
                    campo, destino = "recipient", msg.get("from_user_id")
                msg_id = msg.get("id")
                if destino and msg_id and mensagem_nova(msg_id):
                    threading.Thread(target=enviar_r, args=(campo, destino)).start()


class Webhook(BaseHTTPRequestHandler):
    def responder(self, codigo, texto=""):
        corpo = texto.encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):  # verificação do webhook
        q = parse_qs(urlparse(self.path).query)
        token = q.get("hub.verify_token", [""])[0]
        if q.get("hub.mode") == ["subscribe"] and hmac.compare_digest(
            token.encode(), VERIFY_TOKEN.encode()
        ):
            self.responder(200, q.get("hub.challenge", [""])[0])
        else:
            self.responder(403)

    def do_POST(self):  # mensagens recebidas
        try:
            tamanho = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.responder(400)
        if not 0 < tamanho <= LIMITE_BYTES:
            return self.responder(400)
        bruto = self.rfile.read(tamanho)
        esperado = "sha256=" + hmac.new(APP_SECRET.encode(), bruto, hashlib.sha256).hexdigest()
        recebido = self.headers.get("X-Hub-Signature-256", "")
        if not hmac.compare_digest(esperado.encode(), recebido.encode()):
            return self.responder(403)  # não veio da Meta
        try:
            dados = json.loads(bruto)
        except ValueError:
            return self.responder(400)
        self.responder(200)
        processar(dados)


if __name__ == "__main__":
    porta = int(os.environ.get("PORT", "8000"))
    print(f"Bot ativo na porta {porta}")
    ThreadingHTTPServer(("0.0.0.0", porta), Webhook).serve_forever()
