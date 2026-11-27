"""Grava em testes/exemplos/ os arquivos de exemplo usados nos testes, para experimentar na página.

Uso: python testes/gerar_exemplos.py
São arquivos inofensivos: o JavaScript do PDF só abriria uma caixa de mensagem.
"""
from pathlib import Path

import test_pericia as t

EXEMPLOS = {
    "pdf-original.pdf": lambda: t.pdf_simples()[0],
    "pdf-editado-com-javascript.pdf": t.pdf_editado,
    "pdf-com-arquivo-escondido-no-fim.pdf": lambda: t.pdf_simples()[0] + b"PK\x03\x04conteudo escondido depois do %%EOF",
    "word-com-alteracoes-e-texto-oculto.docx": t.montar_docx,
    "excel-com-aba-muito-oculta.xlsx": t.montar_xlsx,
    "png-com-dados-depois-do-fim.png": lambda: t.montar_png(
        extra=t.bloco_png(b"tEXt", b"Comment\0mensagem gravada num chunk de texto"), sobra=b"PK\x03\x04arquivo escondido depois do IEND"),
}

if __name__ == "__main__":
    pasta = Path(__file__).resolve().parent / "exemplos"
    pasta.mkdir(exist_ok=True)
    for nome, montar in EXEMPLOS.items():
        (pasta / nome).write_bytes(montar())
        print(pasta / nome)
