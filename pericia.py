"""Perícia de arquivos: identifica o tipo pela assinatura e monta o laudo.

Uso: laudo = periciar("contrato.pdf", dados)   # dados: bytes do arquivo
O arquivo é analisado em memória; nada é gravado em disco nem executado.
"""
import hashlib
import sys
import traceback
from pathlib import PurePath

import pericia_imagem
import pericia_office
import pericia_pdf
from metadados import formato_real, milhar, tamanho_legivel
from pericia_comum import Laudo, hexdump

IMAGENS = ("JPEG", "PNG", "GIF", "WebP", "BMP", "TIFF", "HEIC", "AVIF")
# Formato esperado para cada extensão conhecida
EXTENSOES = {
    "pdf": "PDF", "jpg": "JPEG", "jpeg": "JPEG", "jpe": "JPEG", "jfif": "JPEG", "png": "PNG", "gif": "GIF",
    "webp": "WebP", "bmp": "BMP", "tif": "TIFF", "tiff": "TIFF", "heic": "HEIC", "heif": "HEIC", "avif": "AVIF",
    "docx": "ZIP", "docm": "ZIP", "dotx": "ZIP", "xlsx": "ZIP", "xlsm": "ZIP", "pptx": "ZIP", "pptm": "ZIP",
    "zip": "ZIP", "odt": "ZIP", "ods": "ZIP", "doc": "OLE", "xls": "OLE", "ppt": "OLE", "msg": "OLE",
}
# O que cada cartão da página inicial espera receber
CARTOES = {"pdf": ("PDF",), "office": ("ZIP", "OLE"), "imagem": IMAGENS}
NOMES_CARTAO = {"pdf": "PDF", "office": "Word/Excel", "imagem": "Imagem"}


def periciar(nome, dados, cartao=None):
    """Devolve o laudo como dicionário pronto para virar JSON."""
    laudo = Laudo()
    real = formato_real(dados)
    extensao = PurePath(nome).suffix.lower().lstrip(".")
    tipo = "pdf" if real == "PDF" else "office" if real == "ZIP" else "imagem" if real in IMAGENS else "outro"
    formato = real

    if not dados:
        laudo.alerta("atencao", "O arquivo está vazio", "Tem 0 bytes; não há o que analisar.")
    esperado = EXTENSOES.get(extensao)
    if dados and esperado and esperado != real:
        laudo.alerta("atencao", f"A extensão .{extensao} não corresponde ao conteúdo ({real})",
                     "O tipo real é reconhecido pelos primeiros bytes do arquivo (a assinatura), não pelo nome. "
                     "Extensão trocada pode ser engano, mas também é um jeito de fazer um arquivo passar por outro.")
    if cartao in CARTOES and dados and real not in CARTOES[cartao]:
        laudo.alerta("info", f"Você escolheu \"{NOMES_CARTAO[cartao]}\", mas o arquivo é {real}",
                     "O laudo abaixo é o do tipo real do arquivo.")

    extra = {}
    try:
        if tipo == "pdf":
            extra = pericia_pdf.periciar(dados, laudo)
        elif tipo == "office":
            extra = pericia_office.periciar(dados, laudo)
            formato = extra.get("formato", real)
        elif tipo == "imagem":
            extra = pericia_imagem.periciar(dados, real, laudo)
        elif real == "OLE":
            laudo.secao("Documento Office em formato antigo").observacao(
                "Este é um arquivo no formato binário OLE: um .doc, .xls ou .ppt antigo, ou um documento atual "
                "protegido por senha (o Office guarda o arquivo cifrado dentro de um OLE). A perícia detalhada "
                "cobre DOCX, XLSX e PPTX sem senha; aqui ficam a identificação e os hashes.")
        elif dados:
            laudo.secao("Arquivo não reconhecido").observacao(
                "A assinatura não é de PDF, de documento Office nem de imagem. Ficam a identificação, os hashes e "
                "os primeiros bytes.").texto(hexdump(dados), titulo="Primeiros bytes")
    except Exception as erro:  # arquivo malformado não pode derrubar o laudo: fica o que já foi apurado
        traceback.print_exc(file=sys.stderr)
        laudo.alerta("atencao", "A análise foi interrompida por um erro",
                     f"O arquivo tem uma estrutura que a perícia não conseguiu ler até o fim ({type(erro).__name__}: "
                     f"{erro}). As seções abaixo mostram o que foi apurado antes do erro; arquivos malformados de "
                     "propósito também causam isso.")

    resultado = laudo.como_dict()
    resultado.update({
        "tipo": tipo,
        "formato": formato,
        "arquivo": {
            "Nome": nome,
            "Tamanho": f"{tamanho_legivel(len(dados))} ({milhar(len(dados))} bytes)",
            "Formato real": formato + (f" (a extensão diz .{extensao})" if esperado and esperado != real else ""),
            "MD5": hashlib.md5(dados).hexdigest(),
            "SHA-1": hashlib.sha1(dados).hexdigest(),
            "SHA-256": hashlib.sha256(dados).hexdigest(),
        },
        "largura": extra.get("largura"),
        "altura": extra.get("altura"),
    })
    return resultado
