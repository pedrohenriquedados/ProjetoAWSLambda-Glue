"""
Gerador de CSVs de vendas fictícias (roda no SEU computador).
Usa só bibliotecas que já vêm com o Python - não precisa instalar nada.

Exemplos (no terminal, na pasta deste arquivo):
    python gerar_vendas.py                          -> 1 arquivo por fornecedor, data de hoje
    python gerar_vendas.py --fornecedor alfa        -> só o fornecedor alfa
    python gerar_vendas.py --data 2026-11-20        -> vendas de outro dia
    python gerar_vendas.py --linhas 500             -> arquivos maiores
    python gerar_vendas.py --fornecedor bela --com-erros   -> arquivo "sujo" para testar a quarentena

Os arquivos são salvos na pasta ./vendas_geradas/
"""

import argparse
import csv
import random
from datetime import date, datetime, timedelta
from pathlib import Path

# Mesmos IDs e preços cadastrados no Supabase (Fase 1)
PRODUTOS_POR_FORNECEDOR = {
    "alfa":      {1: 189.90, 2: 79.90, 3: 249.00, 4: 399.00},
    "bela":      {5: 459.90, 6: 89.90, 7: 64.50, 8: 219.00},
    "sabor":     {9: 42.90, 10: 34.00, 11: 39.90, 12: 54.90},
    "movimento": {13: 349.90, 14: 99.90, 15: 159.00, 16: 29.90},
    "papiro":    {17: 27.90, 18: 34.90, 19: 49.90, 20: 179.00},
}
LOJAS = list(range(1, 9))  # 1 a 7 físicas, 8 = e-commerce

COLUNAS = ["id_venda", "data_venda", "id_loja", "id_produto",
           "quantidade", "preco_unitario", "valor_total"]


def gerar_linha(fornecedor, dia, numero):
    id_produto, preco_tabela = random.choice(list(PRODUTOS_POR_FORNECEDOR[fornecedor].items()))
    quantidade = random.choices([1, 2, 3, 4, 5], weights=[50, 25, 12, 8, 5])[0]
    desconto = random.choice([0, 0, 0, 0.05, 0.10])  # às vezes tem desconto
    preco = round(preco_tabela * (1 - desconto), 2)
    momento = datetime.combine(dia, datetime.min.time()) + timedelta(
        hours=random.randint(8, 21), minutes=random.randint(0, 59), seconds=random.randint(0, 59)
    )
    return {
        "id_venda": f"{fornecedor}-{dia:%Y%m%d}-{numero:05d}",
        "data_venda": momento.strftime("%Y-%m-%d %H:%M:%S"),
        "id_loja": random.choice(LOJAS),
        "id_produto": id_produto,
        "quantidade": quantidade,
        "preco_unitario": f"{preco:.2f}",
        "valor_total": f"{preco * quantidade:.2f}",
    }


def estragar(linha):
    """Introduz um problema típico de arquivo de terceiro."""
    problema = random.choice(["sem_produto", "quantidade_negativa", "data_invalida", "valor_texto"])
    if problema == "sem_produto":
        linha["id_produto"] = ""
    elif problema == "quantidade_negativa":
        linha["quantidade"] = -abs(int(linha["quantidade"]))
    elif problema == "data_invalida":
        linha["data_venda"] = "31/02/2026"
    else:
        linha["valor_total"] = "R$ " + str(linha["valor_total"]).replace(".", ",")
    return linha


def gerar_arquivo(fornecedor, dia, linhas, com_erros, pasta):
    caminho = pasta / f"vendas_{fornecedor}_{dia:%Y%m%d}.csv"
    with open(caminho, "w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=COLUNAS)
        escritor.writeheader()
        for n in range(1, linhas + 1):
            linha = gerar_linha(fornecedor, dia, n)
            if com_erros and random.random() < 0.10:  # ~10% das linhas com problema
                linha = estragar(linha)
            escritor.writerow(linha)
    print(f"Gerado: {caminho} ({linhas} linhas{' COM ERROS' if com_erros else ''})")


def main():
    parser = argparse.ArgumentParser(description="Gera CSVs de vendas fictícias")
    parser.add_argument("--fornecedor", choices=list(PRODUTOS_POR_FORNECEDOR), help="padrão: todos")
    parser.add_argument("--data", help="AAAA-MM-DD (padrão: hoje)")
    parser.add_argument("--linhas", type=int, default=200)
    parser.add_argument("--com-erros", action="store_true")
    args = parser.parse_args()

    dia = date.fromisoformat(args.data) if args.data else date.today()
    pasta = Path("vendas_geradas")
    pasta.mkdir(exist_ok=True)

    fornecedores = [args.fornecedor] if args.fornecedor else list(PRODUTOS_POR_FORNECEDOR)
    for fornecedor in fornecedores:
        gerar_arquivo(fornecedor, dia, args.linhas, args.com_erros, pasta)


if __name__ == "__main__":
    main()
