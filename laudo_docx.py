"""Gera o laudo da perícia em DOCX (Word), editável, sem bibliotecas externas.

Um DOCX é um ZIP com arquivos XML; aqui o pacote é montado em memória a partir do laudo em dicionário
(o mesmo JSON que a interface exibe) e das imagens do visor que o navegador envia (original, ELA, planos
de bits). Tudo o que vem do arquivo periciado entra como texto escapado, nunca como XML.
"""
import base64
import io
import re
import struct
import zipfile
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from metadados import formato_real

EMU_POR_CM = 360000
LARGURA_UTIL = 16 * EMU_POR_CM         # A4 com margens de 2,5 cm
ALTURA_MAXIMA = 18 * EMU_POR_CM
LARGURA_MINIATURA = 7 * EMU_POR_CM     # imagens embutidas (EXIF, ZIP, PDF) saem menores
MAX_LINHAS_TABELA = 300
MAX_CARACTERES_CELULA = 1200
MAX_CARACTERES_TEXTO = 30000
MAX_IMAGEM = 12 * 1024 * 1024          # imagens maiores ficam só mencionadas

NIVEIS = {"alerta": "ALERTA", "atencao": "ATENÇÃO", "info": "INFORMAÇÃO"}
CORES = {"alerta": "C0392B", "atencao": "B9770E", "info": "1F618D"}

_INVALIDOS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def _t(valor):
    """Texto seguro para dentro de <w:t>: escapado e sem caracteres que o XML não aceita."""
    return escape(_INVALIDOS.sub("", str(valor if valor is not None else "")))


def _run(texto, negrito=False, italico=False, mono=False, tamanho=None, cor=None):
    props = ""
    if mono:
        props += '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>'
    if negrito:
        props += "<w:b/>"
    if italico:
        props += "<w:i/>"
    if cor:
        props += f'<w:color w:val="{cor}"/>'
    if tamanho:
        props += f'<w:sz w:val="{tamanho * 2}"/><w:szCs w:val="{tamanho * 2}"/>'
    partes = str(texto).split("\n")
    corpo = '<w:br/>'.join(f'<w:t xml:space="preserve">{_t(p)}</w:t>' for p in partes)
    return f"<w:r>{f'<w:rPr>{props}</w:rPr>' if props else ''}{corpo}</w:r>"


def _p(conteudo, estilo=None, **props_run):
    """Parágrafo. `conteudo` é texto (vira um run) ou uma lista de runs já montados."""
    runs = conteudo if isinstance(conteudo, list) else [_run(conteudo, **props_run)]
    ppr = f'<w:pPr><w:pStyle w:val="{estilo}"/></w:pPr>' if estilo else ""
    return f"<w:p>{ppr}{''.join(runs)}</w:p>"


def _celula(texto, largura_pct, negrito=False, mono=False, sombreada=False):
    texto = str(texto if texto is not None else "")
    if len(texto) > MAX_CARACTERES_CELULA:
        texto = texto[:MAX_CARACTERES_CELULA] + "…"
    shd = '<w:shd w:val="clear" w:color="auto" w:fill="E8EEF4"/>' if sombreada else ""
    return (f'<w:tc><w:tcPr><w:tcW w:w="{largura_pct}" w:type="pct"/>{shd}</w:tcPr>'
            f'{_p(texto, negrito=negrito, mono=mono, tamanho=9 if mono else None)}</w:tc>')


def _tabela(colunas, linhas, larguras=None, mono_colunas=()):
    linhas = list(linhas)
    n = len(colunas) or (len(larguras) if larguras else max((len(l) for l in linhas), default=1)) or 1
    larguras = larguras or [round(5000 / n)] * n
    grade = "".join(f'<w:gridCol w:w="{round(9000 * l / 5000)}"/>' for l in larguras)
    saida = ['<w:tbl><w:tblPr><w:tblStyle w:val="TabelaGrade"/><w:tblW w:w="5000" w:type="pct"/>'
             '<w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" w:firstColumn="0" w:lastColumn="0" w:noHBand="0" w:noVBand="1"/>'
             f'</w:tblPr><w:tblGrid>{grade}</w:tblGrid>']
    if colunas:
        saida.append('<w:tr><w:trPr><w:tblHeader/></w:trPr>' + "".join(
            _celula(c, larguras[k], negrito=True, sombreada=True) for k, c in enumerate(colunas)) + "</w:tr>")
    for linha in linhas:
        celulas = list(linha) + [""] * (n - len(linha))
        saida.append("<w:tr>" + "".join(_celula(v, larguras[k], mono=k in mono_colunas) for k, v in enumerate(celulas[:n])) + "</w:tr>")
    saida.append("</w:tbl>" + _p(""))
    return "".join(saida)


def _dimensoes(dados, formato):
    """(largura, altura) em pixels de um PNG ou JPEG; None se não der para ler."""
    try:
        if formato == "PNG" and len(dados) >= 24:
            return struct.unpack(">II", dados[16:24])
        if formato == "JPEG":
            import pericia_imagem
            sof = pericia_imagem.analisar_jpeg(dados)["sof"]
            if sof and sof["largura"] and sof["altura"]:
                return sof["largura"], sof["altura"]
    except (struct.error, ValueError, KeyError):
        pass
    return None


class Documento:
    def __init__(self):
        self.corpo = []
        self.imagens = []   # (nome interno, bytes)
        self.contador = 0

    def paragrafo(self, *args, **kwargs):
        self.corpo.append(_p(*args, **kwargs))

    def tabela(self, *args, **kwargs):
        self.corpo.append(_tabela(*args, **kwargs))

    def imagem(self, dados, legenda=None, largura_maxima=LARGURA_UTIL):
        """Insere PNG ou JPEG; outros formatos ou arquivos grandes viram só uma linha de texto."""
        formato = formato_real(dados)
        dim = _dimensoes(dados, formato) if formato in ("PNG", "JPEG") else None
        if dim is None or len(dados) > MAX_IMAGEM or not dim[0] or not dim[1]:
            motivo = "formato que o Word não embute" if formato not in ("PNG", "JPEG") else "imagem grande demais para o documento"
            self.paragrafo(f"[{legenda or 'Imagem'}: {motivo}; ela está disponível no laudo em tela.]", italico=True)
            return
        self.contador += 1
        extensao = "png" if formato == "PNG" else "jpg"
        nome = f"image{self.contador}.{extensao}"
        self.imagens.append((nome, dados))
        largura, altura = dim
        cx = min(largura_maxima, largura * 9525)  # 9525 EMU por pixel a 96 dpi
        cy = round(cx * altura / largura)
        if cy > ALTURA_MAXIMA:
            cy = ALTURA_MAXIMA
            cx = round(cy * largura / altura)
        rid = f"rIdImg{self.contador}"
        desenho = (
            f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
            f'<wp:docPr id="{self.contador}" name="Imagem {self.contador}"/>'
            '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:nvPicPr><pic:cNvPr id="{self.contador}" name="{nome}"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
            '</wp:inline></w:drawing></w:r>')
        self.corpo.append(f'<w:p><w:pPr><w:keepNext/></w:pPr>{desenho}</w:p>')
        if legenda:
            self.paragrafo(legenda, estilo="Legenda")

    # ----- montagem do pacote -----

    def documento_xml(self):
        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<w:body>{"".join(self.corpo)}'
            '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1417" w:right="1417" w:bottom="1417" w:left="1417" w:header="708" w:footer="708" w:gutter="0"/>'
            '</w:sectPr></w:body></w:document>')

    def pacote(self, titulo):
        agora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rels_doc = "".join(
            f'<Relationship Id="rIdImg{k + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/{nome}"/>'
            for k, (nome, _d) in enumerate(self.imagens))
        arquivos = {
            "[Content_Types].xml": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Default Extension="png" ContentType="image/png"/><Default Extension="jpg" ContentType="image/jpeg"/>'
                '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
                '</Types>'),
            "_rels/.rels": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
                '</Relationships>'),
            "word/_rels/document.xml.rels": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                f'{rels_doc}</Relationships>'),
            "word/document.xml": self.documento_xml(),
            "word/styles.xml": ESTILOS,
            "docProps/core.xml": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f'<dc:title>{_t(titulo)}</dc:title><dc:creator>Visualizador Pericial</dc:creator>'
                f'<dcterms:created xsi:type="dcterms:W3CDTF">{agora}</dcterms:created>'
                f'<dcterms:modified xsi:type="dcterms:W3CDTF">{agora}</dcterms:modified></cp:coreProperties>'),
            "docProps/app.xml": (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
                '<Application>Visualizador Pericial</Application></Properties>'),
        }
        memoria = io.BytesIO()
        with zipfile.ZipFile(memoria, "w", zipfile.ZIP_DEFLATED) as z:
            for nome, conteudo in arquivos.items():
                z.writestr(zipfile.ZipInfo(nome, (1980, 1, 1, 0, 0, 0)), conteudo.encode("utf-8"), zipfile.ZIP_DEFLATED)
            for nome, dados in self.imagens:
                z.writestr(zipfile.ZipInfo("word/media/" + nome, (1980, 1, 1, 0, 0, 0)), dados, zipfile.ZIP_STORED)
        return memoria.getvalue()


ESTILOS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri" w:eastAsia="Calibri"/>'
    '<w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="pt-BR"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Titulo"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:qFormat/>'
    '<w:pPr><w:spacing w:after="240"/></w:pPr><w:rPr><w:b/><w:sz w:val="40"/><w:szCs w:val="40"/><w:color w:val="1B2631"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Titulo1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:qFormat/>'
    '<w:pPr><w:keepNext/><w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr>'
    '<w:rPr><w:b/><w:sz w:val="30"/><w:szCs w:val="30"/><w:color w:val="1B2631"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Titulo2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:qFormat/>'
    '<w:pPr><w:keepNext/><w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="1"/></w:pPr>'
    '<w:rPr><w:b/><w:sz w:val="24"/><w:szCs w:val="24"/><w:color w:val="1F618D"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Legenda"><w:name w:val="caption"/><w:basedOn w:val="Normal"/>'
    '<w:pPr><w:spacing w:after="200"/></w:pPr><w:rPr><w:i/><w:sz w:val="18"/><w:szCs w:val="18"/><w:color w:val="555555"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Nota"><w:name w:val="Nota"/><w:basedOn w:val="Normal"/>'
    '<w:rPr><w:i/><w:sz w:val="19"/><w:szCs w:val="19"/><w:color w:val="555555"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Codigo"><w:name w:val="Codigo"/><w:basedOn w:val="Normal"/>'
    '<w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/><w:shd w:val="clear" w:color="auto" w:fill="F2F4F6"/></w:pPr>'
    '<w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/><w:sz w:val="16"/><w:szCs w:val="16"/></w:rPr></w:style>'
    '<w:style w:type="table" w:default="1" w:styleId="TabelaNormal"><w:name w:val="Normal Table"/>'
    '<w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/>'
    '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
    '<w:style w:type="table" w:styleId="TabelaGrade"><w:name w:val="Table Grid"/><w:basedOn w:val="TabelaNormal"/>'
    '<w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr><w:rPr><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr>'
    '<w:tblPr><w:tblBorders><w:top w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/><w:left w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
    '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/><w:right w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
    '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/><w:insideV w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/></w:tblBorders>'
    '<w:tblCellMar><w:top w:w="40" w:type="dxa"/><w:left w:w="80" w:type="dxa"/><w:bottom w:w="40" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
    '</w:styles>')


# ---------- Do laudo para o documento ----------

def _campos(doc, itens):
    hashes = {"MD5", "SHA-1", "SHA-256", "SHA-256 do trecho"}
    doc.tabela([], [(k, v) for k, v in itens.items()], larguras=[1500, 3500],
               mono_colunas=(1,) if any(k in hashes for k in itens) else ())


def _bloco(doc, bloco, miniaturas=False):
    tipo = bloco.get("tipo")
    if bloco.get("titulo"):
        doc.paragrafo(bloco["titulo"], negrito=True)
    if tipo == "campos":
        _campos(doc, bloco.get("itens") or {})
    elif tipo == "tabela":
        linhas = bloco.get("linhas") or []
        doc.tabela(bloco.get("colunas") or [], linhas[:MAX_LINHAS_TABELA])
        total = bloco.get("total") or len(linhas)
        if total > min(len(linhas), MAX_LINHAS_TABELA):
            doc.paragrafo(f"Mostrando {min(len(linhas), MAX_LINHAS_TABELA)} de {total} linhas; a lista completa está no JSON do laudo.", estilo="Nota")
        if bloco.get("nota"):
            doc.paragrafo(bloco["nota"], estilo="Nota")
    elif tipo == "texto":
        conteudo = str(bloco.get("conteudo") or "")
        cortado = bloco.get("cortado") or len(conteudo) > MAX_CARACTERES_TEXTO
        for linha in conteudo[:MAX_CARACTERES_TEXTO].split("\n"):
            doc.paragrafo(linha, estilo="Codigo")
        doc.paragrafo("")
        if cortado:
            doc.paragrafo("Texto cortado: o conteúdo é maior do que o reproduzido aqui.", estilo="Nota")
    elif tipo in ("imagens", "arquivos"):
        for item in bloco.get("itens") or []:
            nome = str(item.get("nome") or "arquivo")
            dados = None
            if item.get("base64") and tipo == "imagens" and not item.get("sem_previa"):
                try:
                    dados = base64.b64decode(item["base64"])
                except (ValueError, TypeError):
                    dados = None
            if dados:
                doc.imagem(dados, legenda=nome, largura_maxima=LARGURA_MINIATURA if miniaturas else LARGURA_UTIL)
            else:
                doc.paragrafo(nome, negrito=True)
            if item.get("campos"):
                _campos(doc, item["campos"])
    elif tipo == "nota":
        doc.paragrafo(str(bloco.get("conteudo") or ""), estilo="Nota")


def gerar(laudo, extras=None, gerado_em=None):
    """Bytes do DOCX. `extras`: seções montadas pelo navegador (imagens do visor, regiões da ELA)."""
    doc = Documento()
    arquivo = laudo.get("arquivo") or {}
    nome = str(arquivo.get("Nome") or "arquivo")
    doc.paragrafo(f"Laudo de perícia: {nome}", estilo="Titulo")
    identificacao = dict(arquivo)
    identificacao["Laudo gerado em"] = gerado_em or datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    identificacao["Ferramenta"] = "Visualizador Pericial (análise local, sem envio do arquivo a terceiros)"
    _campos(doc, identificacao)
    doc.paragrafo("Os hashes identificam exatamente este arquivo: qualquer alteração, mesmo de um byte, muda os três.", estilo="Nota")

    doc.paragrafo("Resumo dos achados", estilo="Titulo1")
    alertas = laudo.get("alertas") or []
    if not alertas:
        doc.paragrafo("Nenhum dos sinais verificados apareceu neste arquivo.")
        doc.paragrafo("Isso não prova que o arquivo é autêntico: quer dizer só que as verificações desta ferramenta não "
                      "encontraram vestígios. Uma adulteração bem-feita pode não deixar nenhum.", estilo="Nota")
    for a in alertas:
        nivel = a.get("nivel", "info")
        doc.paragrafo([_run(NIVEIS.get(nivel, nivel.upper()) + "  ", negrito=True, cor=CORES.get(nivel)),
                       _run(str(a.get("titulo") or ""), negrito=True)])
        doc.paragrafo(str(a.get("detalhe") or ""))
    doc.paragrafo("Cada achado é um indício a ser conferido com os demais, não uma prova isolada.", estilo="Nota")

    for secao in extras or []:
        doc.paragrafo(str(secao.get("titulo") or "Imagem e análises"), estilo="Titulo1")
        if secao.get("nota"):
            doc.paragrafo(str(secao["nota"]), estilo="Nota")
        for bloco in secao.get("blocos") or []:
            _bloco(doc, bloco)

    for secao in laudo.get("secoes") or []:
        doc.paragrafo(str(secao.get("titulo") or ""), estilo="Titulo1")
        if secao.get("nota"):
            doc.paragrafo(str(secao["nota"]), estilo="Nota")
        for bloco in secao.get("blocos") or []:
            _bloco(doc, bloco, miniaturas=True)

    return doc.pacote(f"Laudo de perícia: {nome}")
