

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def carregar_env(caminho=Path(__file__).with_name(".env")):
    """Lê o arquivo .env (CHAVE=valor por linha) e coloca em os.environ.
    Variáveis já definidas no sistema têm prioridade sobre o arquivo."""
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        valor = valor.strip().strip('"').strip("'")
        os.environ.setdefault(chave.strip(), valor)


def pedir_link(url_api, token, fornecedor, nome_arquivo):
    consulta = urllib.parse.urlencode({"fornecedor": fornecedor, "arquivo": nome_arquivo})
    pedido = urllib.request.Request(f"{url_api}?{consulta}", headers={"x-api-token": token})
    with urllib.request.urlopen(pedido, timeout=20) as resposta:
        return json.loads(resposta.read().decode("utf-8"))


def enviar(url_upload, caminho_local):
    dados = Path(caminho_local).read_bytes()
    pedido = urllib.request.Request(
        url_upload, data=dados, method="PUT", headers={"Content-Type": "text/csv"}
    )
    with urllib.request.urlopen(pedido, timeout=60) as resposta:
        return resposta.status


def main():
    parser = argparse.ArgumentParser(description="Envia um CSV de vendas pelo portal")
    parser.add_argument("--fornecedor", required=True)
    parser.add_argument("--arquivo", required=True, help="caminho do CSV no seu computador")
    args = parser.parse_args()

    carregar_env()
    url_api = os.environ.get("URL_API", "").strip()
    token = os.environ.get("TOKEN", "").strip()
    if not url_api or not token:
        sys.exit("Faltou configurar URL_API e/ou TOKEN no arquivo .env (veja o .env.exemplo).")

    try:
        print("1/2 Pedindo link de upload...")
        info = pedir_link(url_api, token, args.fornecedor, Path(args.arquivo).name)
        print(f"    Destino: {info['caminho']}")

        print("2/2 Enviando arquivo...")
        status = enviar(info["url_upload"], args.arquivo)
        print(f"    Pronto! (HTTP {status})")
    except urllib.error.HTTPError as erro:
        print(f"Erro HTTP {erro.code}: {erro.read().decode('utf-8', errors='replace')}")


if __name__ == "__main__":
    main()