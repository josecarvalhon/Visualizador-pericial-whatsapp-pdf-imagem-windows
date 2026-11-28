"""Testes da perícia. Os arquivos de exemplo são montados aqui mesmo, byte a byte.

Rode na raiz do projeto: python -m unittest discover testes
"""
import hashlib
import io
import struct
import sys
import unittest
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pericia_imagem  # noqa: E402
from pericia import periciar  # noqa: E402
from pericia_pdf import data_pdf, dicionario, texto_pdf  # noqa: E402


# ---------- Montagem dos exemplos ----------

def montar_pdf(objetos, raiz=1, info=None, base=b"", anterior=None, tamanho=None):
    """Monta um PDF (ou uma atualização incremental sobre `base`) com xref e trailer corretos."""
    saida = bytearray(base or b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    posicoes = {}
    for numero, corpo in objetos.items():
        posicoes[numero] = len(saida)
        saida += b"%d 0 obj\n" % numero + corpo + b"\nendobj\n"
    inicio_xref = len(saida)
    saida += b"xref\n"
    if not base:
        saida += b"0 1\n0000000000 65535 f \n"
    for numero in sorted(posicoes):
        saida += b"%d 1\n%010d 00000 n \n" % (numero, posicoes[numero])
    saida += b"trailer\n<< /Size %d /Root %d 0 R" % (tamanho or max(posicoes) + 1, raiz)
    if info:
        saida += b" /Info %d 0 R" % info
    if anterior is not None:
        saida += b" /Prev %d" % anterior
    saida += b" >>\nstartxref\n%d\n%%%%EOF\n" % inicio_xref
    return bytes(saida), inicio_xref


def com_stream(conteudo, extras=b""):
    return b"<< /Length %d %s>>\nstream\n" % (len(conteudo), extras) + conteudo + b"\nendstream"


def pdf_simples():
    pagina = b"BT /F1 12 Tf 72 720 Td (Ola turma, nosso exemplo de PDF.) Tj ET"
    return montar_pdf({
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>",
        4: com_stream(pagina),
        5: b"<< /Author (Jo\\343o Silva) /Creator (Microsoft Word) /Producer (Microsoft Word 2016) "
           b"/CreationDate (D:20220305141434-03'00') /ModDate (D:20220305141434-03'00') >>",
    }, info=5)


def pdf_editado():
    """O simples, mais uma atualização incremental que troca a página e os metadados e põe JavaScript."""
    base, xref = pdf_simples()
    codigo = zlib.compress(b"app.alert({cMsg: 'Hello from PDF JavaScript'});")
    return montar_pdf({
        1: b"<< /Type /Catalog /Pages 2 0 R /OpenAction 7 0 R >>",
        4: com_stream(b"BT /F1 12 Tf 72 720 Td (Valor alterado.) Tj ET"),
        5: b"<< /Author (Maria Santos) /Creator (Microsoft Word) /Producer (iLovePDF) "
           b"/CreationDate (D:20220305141434-03'00') /ModDate (D:20230110090000-03'00') >>",
        7: b"<< /Type /Action /S /J#61vaScript /JS 8 0 R >>",
        8: com_stream(codigo, b"/Filter /FlateDecode "),
        9: b"<< /Type /Annot /Subtype /Text /Rect [10 10 30 30] /T (Revisor) /Contents (Conferir este valor) /F 2 >>",
    }, info=5, base=base, anterior=xref, tamanho=10)[0]


def bloco_png(tipo, conteudo):
    return struct.pack(">I", len(conteudo)) + tipo + conteudo + struct.pack(">I", zlib.crc32(tipo + conteudo))


def montar_png(extra=b"", sobra=b""):
    pixels = zlib.compress(b"\x00\xff\x00\x00" * 2)  # 1×2 px RGB
    return (b"\x89PNG\r\n\x1a\n" + bloco_png(b"IHDR", struct.pack(">IIBBBBB", 1, 2, 8, 2, 0, 0, 0))
            + extra + bloco_png(b"IDAT", pixels) + bloco_png(b"IEND", b"") + sobra)


def tabela_qualidade(q):
    escala = 5000 / q if q < 50 else 200 - 2 * q
    return bytes(max(1, min(255, int((pericia_imagem._LUMA[z] * escala + 50) / 100))) for z in pericia_imagem._ZIGUEZAGUE)


def montar_jpeg(qualidade=80, sobra=b"", software=b"Adobe Photoshop 25.0"):
    def segmento(marcador, conteudo):
        return bytes([0xFF, marcador]) + struct.pack(">H", len(conteudo) + 2) + conteudo
    fabricante = b"Canon\0"
    programa = software + b"\0"
    inicio_dados = 8 + 2 + 2 * 12 + 4
    tiff = (b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", 2)
            + struct.pack("<HHII", 0x010F, 2, len(fabricante), inicio_dados)
            + struct.pack("<HHII", 0x0131, 2, len(programa), inicio_dados + len(fabricante))
            + struct.pack("<I", 0) + fabricante + programa)
    return (b"\xff\xd8" + segmento(0xE0, b"JFIF\0\x01\x01\x01\x00\x48\x00\x48\x00\x00")
            + segmento(0xE1, b"Exif\0\0" + tiff) + segmento(0xDB, b"\x00" + tabela_qualidade(qualidade))
            + segmento(0xC0, b"\x08" + struct.pack(">HH", 375, 389) + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01")
            + segmento(0xDA, b"\x03\x01\x00\x02\x11\x03\x11\x00\x3f\x00") + b"\x12\x34\xff\x00\x56\xff\xd0\x78"
            + b"\xff\xd9" + sobra)


def montar_zip(arquivos, data=(1980, 1, 1, 0, 0, 0)):
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, conteudo in arquivos.items():
            z.writestr(zipfile.ZipInfo(nome, data), conteudo)
    return memoria.getvalue()


NUCLEO = """<?xml version="1.0" encoding="UTF-8"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/">
<dc:creator>João Silva</dc:creator><cp:lastModifiedBy>Maria Santos</cp:lastModifiedBy>
<cp:revision>12</cp:revision><dcterms:created>2021-03-06T05:48:31Z</dcterms:created>
<dcterms:modified>2021-03-07T10:00:00Z</dcterms:modified></cp:coreProperties>"""
APP = """<?xml version="1.0"?><Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">
<Application>Microsoft Office Word</Application><TotalTime>95</TotalTime><Company>ACME</Company></Properties>"""
NS_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def montar_docx():
    documento = f"""<w:document {NS_W}><w:body><w:p>
<w:r><w:t>Valor do contrato: </w:t></w:r>
<w:del w:author="Maria Santos" w:date="2021-03-07T09:59:00Z"><w:r><w:delText>R$ 10.000</w:delText></w:r></w:del>
<w:ins w:author="Maria Santos" w:date="2021-03-07T09:59:00Z"><w:r><w:t>R$ 100.000</w:t></w:r></w:ins>
<w:r><w:rPr><w:vanish/></w:rPr><w:t>texto escondido</w:t></w:r>
</w:p></w:body></w:document>"""
    comentarios = f"""<w:comments {NS_W}><w:comment w:id="0" w:author="Revisor" w:date="2021-03-06T12:00:00Z">
<w:p><w:r><w:t>Confirmar valor</w:t></w:r></w:p></w:comment></w:comments>"""
    config = f"""<w:settings {NS_W}><w:rsids><w:rsid w:val="001"/><w:rsid w:val="002"/><w:rsid w:val="003"/></w:rsids></w:settings>"""
    relacoes = """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/attachedTemplate"
 Target="http://exemplo.invalid/modelo.dotm" TargetMode="External"/></Relationships>"""
    return montar_zip({
        "[Content_Types].xml": "<Types/>", "docProps/core.xml": NUCLEO, "docProps/app.xml": APP,
        "word/document.xml": documento, "word/comments.xml": comentarios, "word/settings.xml": config,
        "word/_rels/settings.xml.rels": relacoes, "word/media/image1.jpeg": montar_jpeg(software=b"Camera"),
    })


def montar_xlsx():
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" ' \
         'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    pasta = f"""<workbook {ns}><sheets><sheet name="Resumo" sheetId="1" r:id="rId1"/>
<sheet name="Caixa 2" sheetId="2" state="veryHidden" r:id="rId2"/></sheets></workbook>"""
    relacoes = """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="x/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="x/worksheet" Target="worksheets/sheet2.xml"/></Relationships>"""
    aba = f"""<worksheet {ns}><dimension ref="A1:C9"/><sheetData><row r="1"/><row r="2" hidden="1"/></sheetData></worksheet>"""
    return montar_zip({
        "[Content_Types].xml": "<Types/>", "docProps/core.xml": NUCLEO, "xl/workbook.xml": pasta,
        "xl/_rels/workbook.xml.rels": relacoes, "xl/worksheets/sheet1.xml": aba, "xl/worksheets/sheet2.xml": aba,
    }, data=(2024, 5, 6, 7, 8, 10))


# ---------- Utilidades de conferência ----------

def titulos(laudo):
    return [a["titulo"] for a in laudo["alertas"]]


def tem_alerta(laudo, trecho, nivel=None):
    return any(trecho in a["titulo"] and (nivel is None or a["nivel"] == nivel) for a in laudo["alertas"])


def secao(laudo, comeco):
    return next(s for s in laudo["secoes"] if s["titulo"].startswith(comeco))


def campos(laudo, comeco):
    juntos = {}
    for bloco in secao(laudo, comeco)["blocos"]:
        if bloco["tipo"] == "campos":
            juntos.update(bloco["itens"])
    return juntos


def texto_do_laudo(laudo):
    import json
    return json.dumps(laudo, ensure_ascii=False)


# ---------- Testes ----------

class Sintaxe(unittest.TestCase):
    def test_dicionario_so_nivel_de_cima(self):
        d = dicionario(b"<< /Type /Page /Resources << /Font << /Type /Font >> >> /Parent 2 0 R /Kids [3 0 R 4 0 R] /N 5 >>")
        self.assertEqual(d["Type"], b"/Page")
        self.assertEqual(d["Parent"], b"2 0 R")
        self.assertEqual(d["Kids"], b"[3 0 R 4 0 R]")
        self.assertEqual(d["N"], b"5")
        self.assertTrue(d["Resources"].startswith(b"<<"))

    def test_strings(self):
        self.assertEqual(texto_pdf(b"(Jo\\343o \\(teste\\))"), "João (teste)")
        self.assertEqual(texto_pdf(b"<FEFF004F006C00E1>"), "Olá")
        self.assertEqual(data_pdf("D:20220305141434-03'00'"), "05/03/2022 14:14:34 (UTC-03:00)")


class Pdf(unittest.TestCase):
    def test_simples_nao_alarma(self):
        laudo = periciar("exemplo.pdf", pdf_simples()[0])
        self.assertEqual(laudo["tipo"], "pdf")
        geral = campos(laudo, "PDF: visão geral")
        self.assertEqual(geral["Versão no cabeçalho"], "PDF 1.7")
        self.assertEqual(geral["Atualizações incrementais"], 0)
        self.assertEqual(geral["Páginas (objetos /Page)"], "1")
        self.assertEqual(campos(laudo, "Metadados")["Autor"], "João Silva")
        self.assertFalse([a for a in laudo["alertas"] if a["nivel"] != "info"], titulos(laudo))

    def test_editado(self):
        laudo = periciar("exemplo.pdf", pdf_editado())
        self.assertEqual(campos(laudo, "PDF: visão geral")["Atualizações incrementais"], 1)
        self.assertTrue(tem_alerta(laudo, "1 atualização(ões) incremental(is)", "atencao"))
        self.assertTrue(tem_alerta(laudo, "contém JavaScript", "alerta"))
        self.assertTrue(tem_alerta(laudo, "disfarçadas", "alerta"))
        self.assertTrue(tem_alerta(laudo, "ação automática", "alerta"))
        self.assertTrue(tem_alerta(laudo, "versão anterior continua", "atencao"))
        self.assertTrue(tem_alerta(laudo, "programa capaz de editar", "atencao"))
        self.assertTrue(tem_alerta(laudo, "oculta(s)", "atencao"))
        tudo = texto_do_laudo(laudo)
        self.assertIn("app.alert({cMsg: 'Hello from PDF JavaScript'});", tudo)   # código descomprimido
        self.assertIn("Maria Santos", tudo)   # metadado atual
        self.assertIn("João Silva", tudo)     # metadado anterior, ainda no arquivo
        self.assertIn("Conferir este valor", tudo)
        redefinidos = next(b for b in secao(laudo, "Revisões")["blocos"] if b.get("titulo", "") and "substituídos" in b["titulo"])
        self.assertEqual([l[0] for l in redefinidos["linhas"]], [1, 4, 5])

    def test_dados_depois_do_fim_e_antes_do_cabecalho(self):
        base = pdf_simples()[0]
        self.assertTrue(tem_alerta(periciar("a.pdf", base + b"PK\x03\x04segredo"), "depois do último %%EOF", "alerta"))
        self.assertTrue(tem_alerta(periciar("a.pdf", b"GIF89a lixo\n" + base), "antes do cabeçalho", "atencao"))

    def test_tabela_extra_sem_objetos_nao_e_edicao(self):
        """O Word e o PowerPoint gravam uma segunda tabela xref vazia: não é atualização incremental."""
        base, xref = pdf_simples()
        hibrido = base + b"xref\n0 0\ntrailer\n<< /Size 6 /Root 1 0 R /Info 5 0 R /Prev %d >>\nstartxref\n%d\n%%%%EOF\n" % (xref, len(base))
        laudo = periciar("a.pdf", hibrido)
        geral = campos(laudo, "PDF: visão geral")
        self.assertEqual((geral["Seções terminadas em %%EOF"], geral["Atualizações incrementais"]), (2, 0))
        self.assertFalse(tem_alerta(laudo, "incremental"))

    def test_objeto_apagado_que_continua_no_arquivo(self):
        base, xref = pdf_simples()
        apagado = base + b"xref\n4 1\n0000000000 00001 f \ntrailer\n<< /Size 6 /Root 1 0 R /Prev %d >>\nstartxref\n%d\n%%%%EOF\n" % (xref, len(base))
        laudo = periciar("a.pdf", apagado)
        self.assertTrue(tem_alerta(laudo, "1 objeto(s) apagado(s) continuam", "atencao"))

    def test_texto_invisivel(self):
        from pericia_pdf import _tem_texto_invisivel
        self.assertTrue(_tem_texto_invisivel(b"BT /F1 12 Tf 3 Tr (oculto) Tj ET"))
        self.assertTrue(_tem_texto_invisivel(b"BT\n3\nTr\n(oculto) Tj ET"))
        for normal in (b"BT 0 Tr (visivel) Tj ET", b"BT 13 Tr ET", b"BT 0.3 Tr ET", b"BT 3 Trx ET", b"BT (3 Transporte) Tj ET"):
            self.assertFalse(_tem_texto_invisivel(normal), normal)

    def test_extrai_imagens(self):
        import base64
        foto = montar_jpeg(software=b"Camera")
        pixels = bytes(range(12))  # 2×2 RGB
        paleta = b"<FF0000 00FF00>"
        laudo = periciar("a.pdf", montar_pdf({
            1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Count 0 /Kids [] >>",
            3: com_stream(foto, b"/Type /XObject /Subtype /Image /Width 389 /Height 375 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode "),
            4: com_stream(zlib.compress(pixels), b"/Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "),
            5: com_stream(b"\x00\x01\x01\x00", b"/Subtype /Image /Width 2 /Height 2 /ColorSpace [/Indexed /DeviceRGB 1 " + paleta + b"] /BitsPerComponent 8 "),
            6: com_stream(b"xxxx", b"/Subtype /Image /Width 8 /Height 8 /ColorSpace /DeviceGray /BitsPerComponent 1 /Filter /CCITTFaxDecode "),
        })[0])
        s = secao(laudo, "Imagens extraídas do PDF (3 de 4)")
        itens = next(b for b in s["blocos"] if b["tipo"] == "imagens")["itens"]
        self.assertEqual(base64.b64decode(itens[0]["base64"]), foto)          # JPEG sai idêntico
        self.assertEqual(itens[0]["campos"]["Fabricante"], "Canon")
        self.assertEqual(itens[0]["arquivo"], "objeto-3-secao-1.jpg")
        for item, cor in ((itens[1], 2), (itens[2], 3)):                       # PNG reconstruído e válido
            png = base64.b64decode(item["base64"])
            reanalise = periciar("x.png", png)
            self.assertEqual(reanalise["alertas"], [])
            self.assertEqual((reanalise["largura"], reanalise["altura"]), (2, 2))
            self.assertEqual(png[25], cor)
        idat = base64.b64decode(itens[1]["base64"])
        inicio = idat.index(b"IDAT") + 4
        tamanho = struct.unpack(">I", idat[inicio - 8:inicio - 4])[0]
        self.assertEqual(zlib.decompress(idat[inicio:inicio + tamanho]), b"\x00" + pixels[:6] + b"\x00" + pixels[6:])
        tabela = next(b for b in s["blocos"] if b["tipo"] == "tabela")
        self.assertIn("CCITT", tabela["linhas"][0][6])

    def test_conteudo_ativo_sempre_aparece(self):
        verificado = campos(periciar("a.pdf", pdf_simples()[0]), "Conteúdo ativo")
        self.assertEqual(verificado["Código JavaScript (/JS)"], "não encontrado")
        self.assertEqual(campos(periciar("a.pdf", pdf_editado()), "Conteúdo ativo")["Código JavaScript (/JS)"], "1 bloco(s) encontrado(s)")

    def test_objetos_em_objstm(self):
        interno = b"<< /Type /Action /S /JavaScript /JS (app.alert\\(1\\)) >>"
        conteudo = b"10 0 " + interno
        base = montar_pdf({
            1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Count 0 /Kids [] >>",
            3: com_stream(zlib.compress(conteudo), b"/Type /ObjStm /N 1 /First 5 /Filter /FlateDecode "),
        })[0]
        laudo = periciar("a.pdf", base)
        self.assertTrue(tem_alerta(laudo, "contém JavaScript", "alerta"))
        self.assertIn("app.alert(1)", texto_do_laudo(laudo))


class Imagens(unittest.TestCase):
    def test_png_limpo(self):
        laudo = periciar("a.png", montar_png())
        self.assertEqual(campos(laudo, "Imagem PNG")["Dimensões"], "1 × 2 px")
        self.assertEqual(laudo["alertas"], [])
        self.assertEqual((laudo["largura"], laudo["altura"]), (1, 2))

    def test_png_com_texto_sobra_e_crc(self):
        texto = bloco_png(b"tEXt", b"Software\0GIMP 2.10") + bloco_png(b"zTXt", b"Comment\0\0" + zlib.compress(b"mensagem secreta"))
        laudo = periciar("a.png", montar_png(extra=texto + bloco_png(b"prVt", b"xyz"), sobra=b"PK\x03\x04escondido"))
        self.assertTrue(tem_alerta(laudo, "depois do IEND", "alerta"))
        self.assertTrue(tem_alerta(laudo, "programa de edição: GIMP", "atencao"))
        self.assertTrue(tem_alerta(laudo, "fora do padrão PNG: prVt", "atencao"))
        self.assertIn("mensagem secreta", texto_do_laudo(laudo))
        ruim = bytearray(montar_png(extra=bloco_png(b"tEXt", b"Autor\0Fulano")))
        ruim[ruim.index(b"Fulano")] ^= 1
        self.assertTrue(tem_alerta(periciar("a.png", bytes(ruim)), "CRC inválido", "atencao"))

    def test_jpeg(self):
        laudo = periciar("foto.jpg", montar_jpeg(qualidade=80, sobra=b"mensagem depois do fim"))
        geral = campos(laudo, "Imagem JPEG")
        self.assertEqual(geral["Dimensões"], "389 × 375 px")
        self.assertIn("≈ 80%", geral["Qualidade estimada"])
        exif = campos(laudo, "EXIF")
        self.assertEqual((exif["Fabricante"], exif["Software"]), ("Canon", "Adobe Photoshop 25.0"))
        self.assertTrue(tem_alerta(laudo, "programa de edição: Adobe Photoshop", "atencao"))
        self.assertTrue(tem_alerta(laudo, "depois do fim do JPEG", "alerta"))
        marcadores = next(b for b in secao(laudo, "Marcadores")["blocos"] if b["tipo"] == "tabela")
        self.assertEqual([l[1] for l in marcadores["linhas"]], ["FFD8", "FFE0", "FFE1", "FFDB", "FFC0", "FFDA", "—", "FFD9"])

    def test_qualidade_estimada(self):
        for q in (30, 50, 75, 90, 95):
            self.assertLessEqual(abs(pericia_imagem.estimar_qualidade(tabela_qualidade(q)) - q), 1, q)

    def test_extensao_trocada(self):
        laudo = periciar("documento.pdf", montar_png(), cartao="pdf")
        self.assertEqual(laudo["tipo"], "imagem")
        self.assertTrue(tem_alerta(laudo, "não corresponde ao conteúdo", "atencao"))
        self.assertTrue(tem_alerta(laudo, "Você escolheu", "info"))


def montar_sef(blocos, versao=0x65):
    """Trailer Samsung (SEF) como as fotos da Galeria trazem: blocos, diretório SEFH e fecho SEFT."""
    corpo, entradas, posicao = bytearray(), [], 0
    for tipo, nome, dados in blocos:
        bloco = struct.pack("<II", tipo, len(nome)) + nome + dados
        entradas.append((tipo, len(bloco), posicao))
        corpo += bloco
        posicao += len(bloco)
    inicio_dir = len(corpo)
    diretorio = b"SEFH" + struct.pack("<II", versao, len(entradas))
    for tipo, tamanho, posicao in entradas:
        diretorio += struct.pack("<III", tipo, inicio_dir - posicao, tamanho)
    return bytes(corpo) + diretorio + struct.pack("<I", len(diretorio)) + b"SEFT"


def bloco_de(laudo, comeco_secao, tipo, titulo_contem=None):
    return next(b for b in secao(laudo, comeco_secao)["blocos"]
                if b["tipo"] == tipo and (titulo_contem is None or titulo_contem in (b.get("titulo") or "")))


class Anexos(unittest.TestCase):
    """Dados colados depois do fim do arquivo: o laudo abre o que estiver lá."""

    def test_zip_colado_no_jpeg(self):
        import base64
        foto = montar_jpeg(software=b"Camera")
        memoria = io.BytesIO()
        with zipfile.ZipFile(memoria, "w") as z:
            z.writestr(zipfile.ZipInfo("secret.txt", (2016, 1, 2, 3, 4, 6)), b"supa_secret_flagzor\n", zipfile.ZIP_STORED)
            z.writestr(zipfile.ZipInfo("got2.jpg", (2016, 1, 2, 3, 4, 6)), foto, zipfile.ZIP_DEFLATED)
        colado = montar_jpeg(sobra=memoria.getvalue())
        laudo = periciar("ctf.jpg", colado)
        alerta = next(a for a in laudo["alertas"] if "depois do fim do JPEG" in a["titulo"])
        self.assertEqual(alerta["nivel"], "alerta")
        self.assertIn("ZIP com 2 entrada(s): secret.txt, got2.jpg", alerta["detalhe"])
        tabela = bloco_de(laudo, "Dados fora da imagem", "tabela", "Conteúdo do ZIP")
        self.assertEqual([l[0] for l in tabela["linhas"]], ["secret.txt", "got2.jpg"])
        self.assertEqual(tabela["linhas"][0][3], "sem compressão")
        self.assertEqual(tabela["linhas"][1][3], "deflate")
        self.assertEqual(bloco_de(laudo, "Dados fora da imagem", "texto", "secret.txt")["conteudo"], "supa_secret_flagzor\n")
        imagem = bloco_de(laudo, "Dados fora da imagem", "imagens", "dentro do ZIP")["itens"][0]
        self.assertEqual(base64.b64decode(imagem["base64"]), foto)   # a imagem escondida sai íntegra
        self.assertEqual((imagem["nome"], imagem["mime"], imagem["cartao"]), ("got2.jpg", "image/jpeg", "imagem"))
        self.assertTrue(imagem["periciavel"])
        self.assertEqual(imagem["campos"]["Fabricante"], "Canon")
        download = bloco_de(laudo, "Dados fora da imagem", "arquivos", "Baixar o trecho")["itens"][0]
        self.assertEqual(base64.b64decode(download["base64"]), memoria.getvalue())
        self.assertEqual(download["arquivo"], f"trecho-byte-{len(colado) - len(memoria.getvalue())}.zip")

    def test_pdf_e_png_colados_no_jpeg(self):
        import base64
        pdf = pdf_simples()[0]
        laudo = periciar("a.jpg", montar_jpeg(sobra=pdf))
        item = bloco_de(laudo, "Dados fora da imagem", "arquivos", "Arquivo escondido")["itens"][0]
        self.assertEqual((item["mime"], item["cartao"], item["sem_previa"]), ("application/pdf", "pdf", True))
        self.assertEqual(base64.b64decode(item["base64"]), pdf)
        self.assertIn("documento PDF", campos(laudo, "Dados fora da imagem")["Parece ser"])
        png = montar_png()
        laudo = periciar("a.jpg", montar_jpeg(sobra=b"\x00\x00" + png))   # preenchimento antes da imagem
        item = bloco_de(laudo, "Dados fora da imagem", "imagens", "Imagem escondida")["itens"][0]
        self.assertEqual(base64.b64decode(item["base64"]), png)
        self.assertEqual(item["campos"]["Dimensões"], "1 × 2 px")

    def test_trailer_samsung_e_informacao(self):
        from datetime import datetime, timezone
        momento = datetime(2026, 2, 24, 10, 29, 21, tzinfo=timezone.utc)   # 07:29:21 em Brasília
        sef = montar_sef([
            (0x0A01, b"Image_UTC_Data", str(int(momento.timestamp() * 1000)).encode()),
            (0x0AB3, b"MCC_Data", b"724"),
        ])
        laudo = periciar("samsung.jpg", montar_jpeg(sobra=sef, software=b"Camera"))
        self.assertFalse([a for a in laudo["alertas"] if a["nivel"] == "alerta"], titulos(laudo))
        self.assertTrue(tem_alerta(laudo, "depois do fim do JPEG", "info"))
        dados = campos(laudo, "Dados fora da imagem")
        self.assertTrue(dados["Data e hora da captura (relógio do aparelho)"].startswith("24/02/2026 07:29:21 (horário de Brasília) = 24/02/2026 10:29:21 UTC"))
        self.assertEqual(dados["Código do país da operadora (MCC)"], "724 (Brasil)")
        # Qualquer byte fora do lugar e o trecho deixa de ser reconhecido como SEF (volta a ser alerta)
        self.assertTrue(tem_alerta(periciar("x.jpg", montar_jpeg(sobra=sef[:-1] + b"X")), "dados escondidos", "alerta"))

    def test_zip_comum_abre_as_entradas(self):
        import base64
        foto = montar_jpeg(software=b"Camera")
        laudo = periciar("trecho.zip", montar_zip({"secret.txt": "supa_secret_flagzor\n", "pasta/got2.jpg": foto}))
        self.assertEqual((laudo["tipo"], laudo["formato"]), ("office", "ZIP"))
        self.assertEqual(bloco_de(laudo, "Arquivo ZIP", "texto", "secret.txt")["conteudo"], "supa_secret_flagzor\n")
        imagem = bloco_de(laudo, "Arquivo ZIP", "imagens")["itens"][0]
        self.assertEqual((imagem["nome"], imagem["arquivo"]), ("pasta/got2.jpg", "got2.jpg"))
        self.assertEqual(base64.b64decode(imagem["base64"]), foto)
        self.assertEqual(bloco_de(laudo, "Arquivo ZIP", "tabela")["titulo"], "Conteúdo do ZIP (2 entrada(s))")
        texto = bloco_de(laudo, "Arquivo ZIP", "arquivos", "para baixar")["itens"][0]   # o texto também se baixa
        self.assertEqual((texto["arquivo"], texto["mime"], texto["periciavel"]), ("secret.txt", "text/plain", False))
        self.assertEqual(base64.b64decode(texto["base64"]), b"supa_secret_flagzor\n")

    def test_zip_colado_no_pdf_e_no_docx(self):
        escondido = montar_zip({"nota.txt": "valor combinado: 100"})
        laudo = periciar("a.pdf", pdf_simples()[0] + escondido)
        self.assertTrue(tem_alerta(laudo, "depois do último %%EOF", "alerta"))
        self.assertIn("valor combinado: 100", bloco_de(laudo, "Dados fora do PDF", "texto", "nota.txt")["conteudo"])
        laudo = periciar("a.docx", montar_docx() + b"texto solto depois do pacote")
        self.assertTrue(tem_alerta(laudo, "depois do fim do ZIP", "alerta"))
        self.assertIn("texto solto", campos(laudo, "Dados fora do pacote")["Parece ser"] + bloco_de(laudo, "Dados fora do pacote", "texto")["conteudo"])


class LaudoWord(unittest.TestCase):
    def test_docx_do_laudo(self):
        import base64
        import xml.etree.ElementTree as ET
        import laudo_docx
        foto = montar_jpeg(software=b"Camera")
        laudo = periciar("ctf.jpg", montar_jpeg(sobra=montar_zip({"secret.txt": "supa_secret_flagzor", "got2.jpg": foto})))
        extras = [{"titulo": "Imagem e análises feitas no navegador", "blocos": [
            {"tipo": "imagens", "itens": [{"nome": "ELA: qualidade 90", "mime": "image/png", "base64": base64.b64encode(montar_png()).decode()}]},
            {"tipo": "tabela", "titulo": "Regiões da ELA", "colunas": ["#", "Posição"], "linhas": [[1, "10, 20"]], "nota": "resumo"},
            {"tipo": "nota", "conteudo": "Texto com <sinais> & \"aspas\" e controle \x01 removido"},
        ]}]
        docx = laudo_docx.gerar(laudo, extras, gerado_em="27/11/2026 23:00:00")
        with zipfile.ZipFile(io.BytesIO(docx)) as z:
            nomes = set(z.namelist())
            self.assertTrue({"[Content_Types].xml", "word/document.xml", "word/styles.xml", "word/_rels/document.xml.rels"} <= nomes)
            documento = z.read("word/document.xml").decode("utf-8")
            for parte in ("word/document.xml", "word/styles.xml", "word/_rels/document.xml.rels", "docProps/core.xml", "[Content_Types].xml"):
                ET.fromstring(z.read(parte))   # XML bem formado
            midias = sorted(n for n in nomes if n.startswith("word/media/"))
            self.assertEqual(midias, ["word/media/image1.png", "word/media/image2.jpg"])  # ELA (extra) e got2.jpg (do ZIP)
            self.assertEqual(z.read("word/media/image2.jpg"), foto)
        for trecho in ("Laudo de perícia: ctf.jpg", "Resumo dos achados", "dados escondidos depois do fim do JPEG",
                       "supa_secret_flagzor", "Regiões da ELA", "ELA: qualidade 90", "Dados fora da imagem",
                       "&lt;sinais&gt; &amp; \"aspas\"", "27/11/2026 23:00:00", "rIdImg1", "rIdImg2"):
            self.assertIn(trecho, documento, trecho)
        self.assertNotIn("\x01", documento)
        # Tabela de campos com rótulo e valor na mesma linha
        self.assertRegex(documento, r"<w:tr>(?:(?!</w:tr>).)*>Formato real<(?:(?!</w:tr>).)*>JPEG<")
        # O próprio documento passa pela perícia como um DOCX válido, com as imagens embutidas
        reanalise = periciar("laudo.docx", docx)
        self.assertEqual(reanalise["formato"], "DOCX")
        self.assertEqual([i["nome"] for i in next(b for b in secao(reanalise, "Imagens embutidas")["blocos"] if b["tipo"] == "imagens")["itens"]],
                         ["word/media/image1.png", "word/media/image2.jpg"])

    def test_docx_sem_extras_e_laudo_vazio(self):
        import laudo_docx
        docx = laudo_docx.gerar(periciar("vazio.pdf", b""))
        with zipfile.ZipFile(io.BytesIO(docx)) as z:
            self.assertIn("O arquivo está vazio", z.read("word/document.xml").decode("utf-8"))


class Office(unittest.TestCase):
    def test_docx(self):
        laudo = periciar("contrato.docx", montar_docx())
        self.assertEqual((laudo["tipo"], laudo["formato"]), ("office", "DOCX"))
        meta = campos(laudo, "Metadados do documento")
        self.assertEqual(meta["Autor"], "João Silva")
        self.assertEqual(meta["Último editor"], "Maria Santos")
        self.assertEqual(meta["Número de revisões"], "12")
        self.assertEqual(meta["Tempo total de edição"], "95 min (1 h 35 min)")
        self.assertEqual(meta["Criado em"], "06/03/2021 05:48:31 (UTC)")
        self.assertEqual(campos(laudo, "Documento Word")["Sessões de edição registradas (rsid)"], 3)
        self.assertTrue(tem_alerta(laudo, "alteração(ões) controlada(s)", "atencao"))
        self.assertTrue(tem_alerta(laudo, "texto formatado como oculto", "atencao"))
        self.assertTrue(tem_alerta(laudo, "fora do arquivo", "alerta"))
        self.assertFalse(tem_alerta(laudo, "datas reais"))
        tudo = texto_do_laudo(laudo)
        for trecho in ("R$ 10.000", "Confirmar valor", "texto escondido", "modelo.dotm"):
            self.assertIn(trecho, tudo)
        imagens = next(b for b in secao(laudo, "Imagens embutidas")["blocos"] if b["tipo"] == "imagens")["itens"]
        self.assertEqual(imagens[0]["nome"], "word/media/image1.jpeg")
        self.assertEqual(imagens[0]["campos"]["Fabricante"], "Canon")
        self.assertTrue(imagens[0]["base64"])

    def test_xlsx(self):
        laudo = periciar("planilha.xlsx", montar_xlsx())
        self.assertEqual(laudo["formato"], "XLSX")
        self.assertTrue(tem_alerta(laudo, "1 aba(s) oculta(s)", "atencao"))
        self.assertTrue(tem_alerta(laudo, "linhas ou colunas ocultas", "info"))
        self.assertTrue(tem_alerta(laudo, "datas reais", "info"))
        abas = next(b for b in secao(laudo, "Planilha Excel")["blocos"] if b.get("titulo") == "Abas")
        self.assertEqual(abas["linhas"][1][:3], ["Caixa 2", "muito oculta", "A1:C9"])

    def test_zip_quebrado_e_arquivo_qualquer(self):
        self.assertTrue(tem_alerta(periciar("a.docx", b"PK\x03\x04" + b"\0" * 40), "pacote está quebrado", "atencao"))
        laudo = periciar("notas.txt", b"apenas texto")
        self.assertEqual(laudo["tipo"], "outro")
        self.assertEqual(laudo["arquivo"]["MD5"], hashlib.md5(b"apenas texto").hexdigest())
        self.assertEqual(periciar("vazio.pdf", b"")["alertas"][0]["titulo"], "O arquivo está vazio")


if __name__ == "__main__":
    unittest.main()
