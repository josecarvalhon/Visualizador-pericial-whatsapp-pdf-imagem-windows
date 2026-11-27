"""Perícia de PDF direto sobre os bytes: estrutura, revisões, metadados e conteúdo oculto ou ativo.

Nada do arquivo é executado. O JavaScript encontrado é só extraído como texto.
"""
import base64
import bisect
import binascii
import hashlib
import re
import struct
import zlib
from datetime import datetime

from metadados import milhar, tamanho_legivel
from pericia_comum import assinatura_provavel, hexdump
import pericia_imagem
from pericia_imagem import ler_xmp

LIMITE_STREAM = 20 * 1024 * 1024      # teto de cada stream descomprimido
LIMITE_TOTAL = 150 * 1024 * 1024      # teto da soma dos streams descomprimidos
LIMITE_OBJETOS = 60000                # acima disto, os objetos são só contados
LIMITE_IMAGENS = 40 * 1024 * 1024     # teto da soma das imagens extraídas devolvidas ao navegador
MAX_IMAGENS = 300                     # imagens extraídas por arquivo
MAX_PIXELS = 40_000_000               # maior imagem reconstruída em PNG

_BRANCOS = b"\x00\t\n\x0c\r "
_DELIMITADORES = b"()<>[]{}/%"
_OBJ = re.compile(rb"(?<![\d.+\-])(\d{1,10})[ \t\r\n\x00\x0c]+(\d{1,5})[ \t\r\n\x00\x0c]+obj(?![A-Za-z0-9])")
_FIM_OU_STREAM = re.compile(rb"endobj|stream(?:\r\n|\n|\r)")
_REF = re.compile(rb"\s*(\d+)\s+(\d+)\s+R\s*")
_REFS = re.compile(rb"(\d+)\s+\d+\s+R")

# Palavras contadas como no pdfid; as marcadas pedem atenção quando aparecem
CHAVES = ["/Page", "/Encrypt", "/ObjStm", "/JS", "/JavaScript", "/AA", "/OpenAction", "/AcroForm",
          "/JBIG2Decode", "/RichMedia", "/Launch", "/EmbeddedFile", "/XFA", "/URI", "/Annot", "/OCG", "/Sig"]
ESTRUTURA = [b"obj", b"endobj", b"stream", b"endstream", b"xref", b"trailer", b"startxref", b"%%EOF"]

EDITORES_PDF = ("ilovepdf", "smallpdf", "pdfescape", "sejda", "phantompdf", "foxit pdf editor", "pdf-xchange",
                "nitro", "pdftk", "pdfsam", "pdfelement", "wondershare", "pdf24", "soda pdf", "pdffiller",
                "pdf candy", "xodo", "pdf expert", "inkscape", "illustrator", "photoshop", "coreldraw", "canva",
                "acrobat pro", "adobe acrobat")

ANOTACOES = {"Text": "nota", "FreeText": "caixa de texto", "Highlight": "marca-texto", "Underline": "sublinhado",
             "StrikeOut": "tachado", "Squiggly": "sublinhado ondulado", "Stamp": "carimbo", "Ink": "desenho à mão",
             "Line": "linha", "Square": "retângulo", "Circle": "elipse", "Polygon": "polígono", "PolyLine": "polilinha",
             "Caret": "inserção", "FileAttachment": "arquivo anexado", "Sound": "som", "Redact": "tarja de redação",
             "Popup": "janela de nota", "Link": "link", "Widget": "campo de formulário", "Watermark": "marca d'água",
             "Screen": "mídia", "RichMedia": "mídia rica", "3D": "modelo 3D", "Movie": "vídeo"}


# ---------- Leitura de sintaxe ----------

def _nome(bruto):
    """Nome PDF sem a barra, desfazendo os escapes #xx usados para disfarçar palavras."""
    return re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), bruto).decode("latin-1")


def _tokens(d, limite=40000):
    i, n, saida = 0, len(d), []
    while i < n and len(saida) < limite:
        c = d[i]
        if c in _BRANCOS:
            i += 1
        elif c == 0x25:  # % comentário
            while i < n and d[i] not in b"\r\n":
                i += 1
        elif c == 0x2F:  # /nome
            j = i + 1
            while j < n and d[j] not in _BRANCOS and d[j] not in _DELIMITADORES:
                j += 1
            saida.append(("nome", i, j))
            i = j
        elif c == 0x28:  # (string)
            j, prof = i + 1, 1
            while j < n and prof:
                b = d[j]
                if b == 0x5C:
                    j += 2
                    continue
                prof += (b == 0x28) - (b == 0x29)
                j += 1
            saida.append(("texto", i, j))
            i = j
        elif c == 0x3C:
            if d[i + 1:i + 2] == b"<":
                saida.append(("abre", i, i + 2))
                i += 2
            else:
                j = d.find(b">", i)
                j = n if j < 0 else j + 1
                saida.append(("hex", i, j))
                i = j
        elif c == 0x3E:
            if d[i + 1:i + 2] == b">":
                saida.append(("fecha", i, i + 2))
                i += 2
            else:
                i += 1
        elif c == 0x5B:
            saida.append(("abre", i, i + 1))
            i += 1
        elif c == 0x5D:
            saida.append(("fecha", i, i + 1))
            i += 1
        elif c in b"{}":
            i += 1
        else:
            j = i
            while j < n and d[j] not in _BRANCOS and d[j] not in _DELIMITADORES:
                j += 1
            saida.append(("palavra", i, j))
            i = j
    return saida


def dicionario(d):
    """Chaves do primeiro dicionário de `d`, só as do nível de cima: {nome: bytes do valor}."""
    toks = _tokens(d)
    k = next((i for i, t in enumerate(toks) if t[0] == "abre" and t[2] - t[1] == 2), None)
    if k is None:
        return {}
    saida, i, total = {}, k + 1, len(toks)
    while i < total:
        tipo, ini_chave, fim_chave = toks[i]
        if tipo == "fecha":
            break
        if tipo != "nome":
            i += 1
            continue
        chave = _nome(d[ini_chave + 1:fim_chave])
        i += 1
        if i >= total or toks[i][0] == "fecha":
            break
        tipo_v, ini, fim = toks[i]
        i += 1
        if tipo_v == "abre":
            prof = 1
            while i < total and prof:
                prof += (toks[i][0] == "abre") - (toks[i][0] == "fecha")
                i += 1
            fim = toks[i - 1][2]
        elif tipo_v == "palavra" and i + 1 < total and toks[i][0] == "palavra" \
                and d[toks[i + 1][1]:toks[i + 1][2]] == b"R" and d[ini:fim].isdigit():
            fim = toks[i + 1][2]
            i += 2
        saida.setdefault(chave, d[ini:fim])
    return saida


_ESCAPES = {0x6E: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12, 0x28: 0x28, 0x29: 0x29, 0x5C: 0x5C}


def _bytes_da_string(v):
    """Conteúdo de uma string PDF literal `(…)` ou hexadecimal `<…>`."""
    v = v.strip()
    if v[:1] == b"<" and v[:2] != b"<<":
        hexa = re.sub(rb"[^0-9A-Fa-f]", b"", v[1:-1])
        if len(hexa) % 2:
            hexa += b"0"
        return binascii.unhexlify(hexa)
    if v[:1] != b"(":
        return None
    corpo, saida, i = v[1:-1] if v[-1:] == b")" else v[1:], bytearray(), 0
    while i < len(corpo):
        c = corpo[i]
        if c != 0x5C:
            saida.append(c)
            i += 1
            continue
        i += 1
        if i >= len(corpo):
            break
        c = corpo[i]
        if c in _ESCAPES:
            saida.append(_ESCAPES[c])
            i += 1
        elif 0x30 <= c <= 0x37:
            j = i
            while j < len(corpo) and j < i + 3 and 0x30 <= corpo[j] <= 0x37:
                j += 1
            saida.append(int(corpo[i:j], 8) & 255)
            i = j
        elif c in (10, 13):  # barra no fim da linha: continuação
            i += 2 if corpo[i:i + 2] == b"\r\n" else 1
        else:
            saida.append(c)
            i += 1
    return bytes(saida)


def texto_pdf(v):
    """String PDF decodificada (UTF-16 com BOM, UTF-8 com BOM ou PDFDocEncoding ≈ Latin-1)."""
    b = _bytes_da_string(v) if v is not None else None
    if b is None:
        return None
    if b[:2] == b"\xfe\xff":
        return b[2:].decode("utf-16-be", "replace")
    if b[:2] == b"\xff\xfe":
        return b[2:].decode("utf-16-le", "replace")
    if b[:3] == b"\xef\xbb\xbf":
        return b[3:].decode("utf-8", "replace")
    return b.decode("latin-1")


def data_pdf(texto):
    """D:20220305141434-03'00' → 05/03/2022 14:14:34 (UTC-03:00). Devolve o original se não reconhecer."""
    if not texto:
        return texto
    m = re.match(r"\s*(?:D:)?(\d{4})(\d\d)?(\d\d)?(\d\d)?(\d\d)?(\d\d)?\s*([Zz+\-])?(\d\d)?'?(\d\d)?", texto)
    if not m:
        return texto
    ano, mes, dia, h, mi, s, sinal, fh, fm = m.groups()
    saida = f"{dia or '01'}/{mes or '01'}/{ano}"
    if h:
        saida += f" {h}:{mi or '00'}:{s or '00'}"
    if sinal in ("Z", "z"):
        saida += " (UTC)"
    elif sinal:
        saida += f" (UTC{sinal}{fh or '00'}:{fm or '00'})"
    return saida


def _valor_nome(v):
    v = (v or b"").strip()
    return _nome(v[1:]) if v[:1] == b"/" else None


def _ref(v):
    m = _REF.fullmatch(v or b"")
    return int(m.group(1)) if m else None


def _inflar(bruto, limite):
    for janela, dados in ((15, bruto), (-15, bruto[2:]), (-15, bruto)):
        try:
            return zlib.decompressobj(janela).decompress(dados, limite)
        except zlib.error:
            continue
    return None


# ---------- Modelo do arquivo ----------

class Objeto:
    __slots__ = ("num", "ger", "offset", "corpo", "stream", "origem", "revisao", "_chaves")

    def __init__(self, num, ger, offset, corpo, stream=None, origem=None):
        self.num, self.ger, self.offset, self.corpo = num, ger, offset, corpo
        self.stream = stream      # (início, fim) dos bytes do stream no arquivo
        self.origem = origem      # número do /ObjStm que contém o objeto, se for o caso
        self.revisao = 0
        self._chaves = None

    @property
    def chaves(self):
        if self._chaves is None:
            self._chaves = dicionario(self.corpo[:262144]) if self.corpo.lstrip()[:2] == b"<<" else {}
        return self._chaves

    def nome(self, chave):
        return _valor_nome(self.chaves.get(chave))


class Pdf:
    def __init__(self, dados):
        self.dados = dados
        self.objetos = []          # todas as definições, na ordem do arquivo
        self.por_numero = {}       # número → definições (a última é a que vale)
        self.gasto = 0             # bytes já descomprimidos (teto LIMITE_TOTAL)
        self.objetos_demais = False
        self._varrer()

    def _varrer(self):
        dados, pos = self.dados, 0
        while True:
            m = _OBJ.search(dados, pos)
            if not m:
                break
            marca = _FIM_OU_STREAM.search(dados, m.end())
            if not marca:
                corpo, stream, pos = dados[m.end():m.end() + 4096], None, m.end()
            elif marca.group(0) == b"endobj":
                corpo, stream, pos = dados[m.end():marca.start()], None, marca.end()
            else:
                corpo = dados[m.end():marca.start()]
                inicio, fim = marca.end(), None
                declarado = re.search(rb"/Length\s+(\d+)(?!\s+\d+\s+R)", corpo)
                if declarado:
                    tentativa = inicio + int(declarado.group(1))
                    if dados[tentativa:tentativa + 16].lstrip(b"\r\n ").startswith(b"endstream"):
                        fim = tentativa
                if fim is None:
                    fim = dados.find(b"endstream", inicio)
                    if fim < 0:
                        fim = len(dados)
                    elif dados[fim - 2:fim] == b"\r\n":
                        fim -= 2
                    elif dados[fim - 1:fim] in (b"\n", b"\r"):
                        fim -= 1
                stream, pos = (inicio, fim), fim
            if len(self.objetos) >= LIMITE_OBJETOS:
                self.objetos_demais = True
                break
            self._registrar(Objeto(int(m.group(1)), int(m.group(2)), m.start(), corpo, stream))

    def _registrar(self, obj):
        self.objetos.append(obj)
        self.por_numero.setdefault(obj.num, []).append(obj)

    def atual(self, numero):
        versoes = self.por_numero.get(numero)
        return versoes[-1] if versoes else None

    def resolver(self, valor):
        """Segue `N G R` até o objeto; devolve (objeto ou None, bytes do valor)."""
        numero = _ref(valor)
        if numero is None:
            return None, valor
        obj = self.atual(numero)
        return obj, (obj.corpo if obj else b"")

    def filtros(self, obj):
        bruto = obj.chaves.get("Filter", b"")
        return [_nome(n[1:]) for n in re.findall(rb"/[^\s/\[\]<>()]+", bruto)]

    def conteudo(self, obj, limite=LIMITE_STREAM):
        """Stream decodificado (Flate, ASCIIHex, ASCII85). None se não der ou passar do teto."""
        if not obj or not obj.stream:
            return None
        bruto = self.dados[obj.stream[0]:obj.stream[1]]
        for filtro in self.filtros(obj):
            if self.gasto > LIMITE_TOTAL or bruto is None:
                return None
            if filtro in ("FlateDecode", "Fl"):
                bruto = _inflar(bruto, limite)
            elif filtro in ("ASCIIHexDecode", "AHx"):
                hexa = re.sub(rb"[^0-9A-Fa-f]", b"", bruto.split(b">")[0])
                bruto = binascii.unhexlify(hexa + (b"0" if len(hexa) % 2 else b""))
            elif filtro in ("ASCII85Decode", "A85"):
                try:
                    corpo = bruto.strip()
                    corpo = corpo[2:] if corpo.startswith(b"<~") else corpo
                    bruto = base64.a85decode(b"<~" + corpo.split(b"~>")[0] + b"~>", adobe=True)
                except ValueError:
                    return None
            else:
                return None  # imagem (DCT, JPX, JBIG2, CCITT) ou filtro não tratado
            if bruto is not None:
                self.gasto += len(bruto)
        return bruto

    def abrir_objstm(self):
        """Acrescenta os objetos guardados dentro de streams de objetos (/ObjStm)."""
        for recipiente in [o for o in self.objetos if o.nome("Type") == "ObjStm"]:
            conteudo = self.conteudo(recipiente)
            try:
                quantidade = int(recipiente.chaves.get("N", b"0"))
                primeiro = int(recipiente.chaves.get("First", b"0"))
            except ValueError:
                continue
            if not conteudo or quantidade <= 0 or len(self.objetos) + quantidade > LIMITE_OBJETOS:
                continue
            numeros = conteudo[:primeiro].split()
            pares = [(int(numeros[k]), int(numeros[k + 1])) for k in range(0, min(len(numeros) - 1, quantidade * 2), 2)
                     if numeros[k].isdigit() and numeros[k + 1].isdigit()]
            for k, (numero, desloc) in enumerate(pares):
                fim = primeiro + pares[k + 1][1] if k + 1 < len(pares) else len(conteudo)
                obj = Objeto(numero, 0, recipiente.offset, conteudo[primeiro + desloc:fim], origem=recipiente.num)
                self._registrar(obj)


# ---------- Extração de imagens ----------

def _bloco_png(tipo, conteudo):
    return struct.pack(">I", len(conteudo)) + tipo + conteudo + struct.pack(">I", zlib.crc32(tipo + conteudo))


def _montar_png(largura, altura, bits, tipo_cor, linhas, paleta=None):
    """PNG a partir de linhas já no formato do PNG (1 byte de filtro + pixels de cada linha)."""
    partes = [b"\x89PNG\r\n\x1a\n", _bloco_png(b"IHDR", struct.pack(">IIBBBBB", largura, altura, bits, tipo_cor, 0, 0, 0))]
    if paleta is not None:
        partes.append(_bloco_png(b"PLTE", paleta))
    partes += [_bloco_png(b"IDAT", zlib.compress(linhas, 6)), _bloco_png(b"IEND", b"")]
    return b"".join(partes)


def _espaco_de_cor(pdf, valor, nivel=0):
    """(componentes por pixel, paleta RGB ou None, nome para exibir). Componentes 0: não tratado."""
    valor = (valor or b"").strip()
    if nivel > 4 or not valor:
        return 0, None, "desconhecido"
    obj, corpo = pdf.resolver(valor)
    if obj is not None:
        return _espaco_de_cor(pdf, corpo, nivel + 1)
    if valor[:1] == b"/":
        nome = _nome(valor[1:])
        componentes = {"DeviceGray": 1, "G": 1, "CalGray": 1, "DeviceRGB": 3, "RGB": 3, "CalRGB": 3,
                       "DeviceCMYK": 4, "CMYK": 4}.get(nome, 0)
        return componentes, None, nome
    toks = _tokens(valor)
    if len(toks) < 2 or toks[0][0] != "abre" or toks[1][0] != "nome":
        return 0, None, "desconhecido"
    familia = _nome(valor[toks[1][1] + 1:toks[1][2]])

    def valor_em(i):
        """Bytes do valor que começa no token i (nome, string, sub-array ou referência) e o índice seguinte."""
        if i >= len(toks):
            return b"", i
        tipo, ini, fim = toks[i]
        if tipo == "abre":
            prof, j = 1, i + 1
            while j < len(toks) and prof:
                prof += (toks[j][0] == "abre") - (toks[j][0] == "fecha")
                j += 1
            return valor[ini:toks[j - 1][2]], j
        if tipo == "palavra" and i + 2 < len(toks) and valor[toks[i + 2][1]:toks[i + 2][2]] == b"R":
            return valor[ini:toks[i + 2][2]], i + 3
        return valor[ini:fim], i + 1

    if familia == "ICCBased":
        perfil, _ = pdf.resolver(valor_em(2)[0])
        try:
            n = int(perfil.chaves.get("N", b"3")) if perfil else 3
        except ValueError:
            n = 3
        return n, None, f"ICC ({ {1: 'cinza', 3: 'RGB', 4: 'CMYK'}.get(n, n) })"
    if familia in ("CalRGB", "CalGray"):
        return (3 if familia == "CalRGB" else 1), None, familia
    if familia == "Separation":
        return 1, None, "Separation (tinta especial)"
    if familia == "Indexed":
        base, i = valor_em(2)
        componentes_base, _p, nome_base = _espaco_de_cor(pdf, base, nivel + 1)
        tabela, _ = valor_em(i + 1)
        alvo, corpo_tabela = pdf.resolver(tabela)
        if alvo is not None and alvo.stream:
            cores = pdf.conteudo(alvo) if pdf.filtros(alvo) else pdf.dados[alvo.stream[0]:alvo.stream[1]]
        else:
            cores = _bytes_da_string(corpo_tabela if alvo is not None else tabela)
        if not cores or componentes_base not in (1, 3):
            return 0, None, f"paleta sobre {nome_base}"
        if componentes_base == 1:
            cores = bytes(b for c in cores for b in (c, c, c))
        cores = cores[:768]
        return 1, cores[:len(cores) - len(cores) % 3], f"paleta sobre {nome_base}"
    return 0, None, familia


def _extrair_imagem(pdf, obj):
    """Devolve (bytes, mime, extensão, observação). bytes None quando não dá para reconstruir."""
    filtros = pdf.filtros(obj)
    bruto = pdf.dados[obj.stream[0]:obj.stream[1]]
    finais = {"DCTDecode": ("image/jpeg", "jpg"), "DCT": ("image/jpeg", "jpg"), "JPXDecode": ("image/jp2", "jp2")}
    for k, filtro in enumerate(filtros):
        if filtro in finais:
            return (bruto, *finais[filtro], "") if k == len(filtros) - 1 else (None, None, None, "filtros em ordem não tratada")
        if filtro in ("FlateDecode", "Fl"):
            bruto = _inflar(bruto, LIMITE_STREAM)
        elif filtro in ("ASCIIHexDecode", "AHx"):
            hexa = re.sub(rb"[^0-9A-Fa-f]", b"", bruto.split(b">")[0])
            bruto = binascii.unhexlify(hexa + (b"0" if len(hexa) % 2 else b""))
        elif filtro in ("ASCII85Decode", "A85"):
            try:
                corpo = bruto.strip()
                corpo = corpo[2:] if corpo.startswith(b"<~") else corpo
                bruto = base64.a85decode(b"<~" + corpo.split(b"~>")[0] + b"~>", adobe=True)
            except ValueError:
                bruto = None
        else:
            nomes = {"CCITTFaxDecode": "fax (CCITT)", "JBIG2Decode": "JBIG2", "LZWDecode": "LZW", "RunLengthDecode": "RunLength"}
            return None, None, None, f"compressão {nomes.get(filtro, filtro)} não é convertida; a imagem fica só listada"
        if bruto is None:
            return None, None, None, "não foi possível descomprimir o stream"
        pdf.gasto += len(bruto)

    # Pixels crus: monta um PNG
    try:
        largura, altura = int(obj.chaves.get("Width", b"0")), int(obj.chaves.get("Height", b"0"))
        mascara = obj.chaves.get("ImageMask", b"").strip() == b"true"
        bits = 1 if mascara else int(obj.chaves.get("BitsPerComponent", b"8"))
    except ValueError:
        return None, None, None, "dimensões ilegíveis"
    if largura <= 0 or altura <= 0 or largura * altura > MAX_PIXELS:
        return None, None, None, "dimensões fora do limite para reconstrução"
    componentes, paleta, _nome_cor = (1, None, "máscara") if mascara else _espaco_de_cor(pdf, obj.chaves.get("ColorSpace"))
    if componentes not in (1, 3) or bits not in (1, 2, 4, 8, 16) or (componentes == 3 and bits < 8):
        return None, None, None, "espaço de cor não convertido (CMYK ou especial); a imagem fica só listada"
    por_linha = (largura * componentes * bits + 7) // 8
    parametros = obj.chaves.get("DecodeParms", b"")
    _alvo, parametros = pdf.resolver(parametros) if _ref(parametros) is not None else (None, parametros)
    preditor = re.search(rb"/Predictor\s+(\d+)", parametros)
    preditor = int(preditor.group(1)) if preditor else 1
    if preditor >= 10:
        # O preditor PNG do PDF já grava as linhas no formato do PNG (byte de filtro + linha)
        if len(bruto) < altura * (por_linha + 1):
            return None, None, None, "dados da imagem incompletos"
        linhas = bruto[:altura * (por_linha + 1)]
    elif preditor == 1:
        if len(bruto) < altura * por_linha:
            return None, None, None, "dados da imagem incompletos"
        linhas = b"".join(b"\x00" + bruto[k * por_linha:(k + 1) * por_linha] for k in range(altura))
    else:
        return None, None, None, "preditor TIFF não convertido; a imagem fica só listada"
    tipo_cor = 3 if paleta is not None else (0 if componentes == 1 else 2)
    if paleta is not None and bits == 16:
        return None, None, None, "paleta com 16 bits não convertida"
    return _montar_png(largura, altura, bits, tipo_cor, linhas, paleta), "image/png", "png", "reconstruída em PNG a partir dos pixels"


def _secao_imagens(pdf, laudo):
    imagens = [o for o in pdf.objetos if o.stream and o.nome("Subtype") == "Image"]
    if not imagens:
        return
    itens, nao_extraidas, total = [], [], 0
    for o in imagens:
        antiga = o is not pdf.atual(o.num)
        try:
            largura, altura = int(o.chaves.get("Width", b"0")), int(o.chaves.get("Height", b"0"))
        except ValueError:
            largura = altura = 0
        _c, _p, cor = _espaco_de_cor(pdf, o.chaves.get("ColorSpace")) if "ColorSpace" in o.chaves else (0, None, "máscara de 1 bit")
        filtros = ", ".join(pdf.filtros(o)) or "sem compressão"
        rotulo = f"Objeto {o.num}" + (" (versão antiga, substituída)" if antiga else "")
        conteudo, mime, extensao, observacao = (None, None, None, "limite de imagens extraídas atingido")
        if len(itens) < MAX_IMAGENS and total < LIMITE_IMAGENS and pdf.gasto < LIMITE_TOTAL:
            conteudo, mime, extensao, observacao = _extrair_imagem(pdf, o)
        if conteudo is None or total + len(conteudo) > LIMITE_IMAGENS:
            nao_extraidas.append((o.num, o.revisao + 1, f"{largura} × {altura}", cor, filtros,
                                  tamanho_legivel(o.stream[1] - o.stream[0]), observacao or "limite de tamanho atingido"))
            continue
        total += len(conteudo)
        campos = {"Dimensões": f"{largura} × {altura} px", "Cor": cor, "Compressão no PDF": filtros,
                  "Seção": o.revisao + 1, "Tamanho extraído": tamanho_legivel(len(conteudo)),
                  "SHA-256": hashlib.sha256(conteudo).hexdigest(), "Observação": observacao or None}
        if "SMask" in o.chaves or "Mask" in o.chaves:
            campos["Transparência"] = "tem máscara separada (não aplicada aqui)"
        if mime == "image/jpeg":
            campos.update({k: v for k, v in pericia_imagem.resumo(conteudo, "JPEG").items() if k != "Dimensões"})
        itens.append({"nome": rotulo, "arquivo": f"objeto-{o.num}-secao-{o.revisao + 1}.{extensao}", "mime": mime,
                      "base64": base64.b64encode(conteudo).decode("ascii"), "campos": campos,
                      "periciavel": mime != "image/jp2", "sem_previa": mime == "image/jp2"})
    s = laudo.secao(f"Imagens extraídas do PDF ({len(itens)} de {len(imagens)})")
    s.imagens(itens)
    s.tabela(["Objeto", "Seção", "Dimensões", "Cor", "Compressão", "Tamanho", "Motivo"], nao_extraidas,
             titulo="Imagens que ficaram só listadas")
    s.observacao("Imagens gravadas em JPEG (DCTDecode) saem exatamente como estão no PDF, com o EXIF que tiverem; por "
                 "isso podem ser periciadas como qualquer foto. As guardadas como pixels comprimidos (FlateDecode) "
                 "são reconstruídas em PNG: os pixels são os mesmos, mas o arquivo PNG é montado aqui. Uma imagem "
                 "aparece inteira mesmo quando a página a mostra recortada, coberta ou reduzida.")
    antigas = [i["nome"] for i in itens if "versão antiga" in i["nome"]]
    if antigas:
        laudo.alerta("atencao", f"{len(antigas)} imagem(ns) de versão anterior continuam no PDF",
                     "São imagens que foram substituídas numa edição, mas não saíram do arquivo: "
                     + ", ".join(antigas[:10]) + ". Compare com as versões atuais na seção de imagens extraídas.")


# ---------- Análise ----------

def _texto_de(pdf, valor, limite=200000):
    """Texto de um valor que pode ser string direta ou referência a string/stream."""
    obj, corpo = pdf.resolver(valor)
    if obj is not None:
        if obj.stream:
            bruto = pdf.conteudo(obj, limite)
            if bruto is None:
                return None
            if bruto[:2] in (b"\xfe\xff", b"\xff\xfe"):
                return bruto.decode("utf-16", "replace")
            return bruto.decode("latin-1")
        return texto_pdf(corpo)
    return texto_pdf(valor)


def _curto(bruto, n=80):
    texto = re.sub(r"\s+", " ", bruto.decode("latin-1")).strip()
    return texto if len(texto) <= n else texto[:n] + "…"


def _posicoes(dados, palavra, sem_letra_antes=False):
    """Posições de `palavra` no arquivo. bytes.find é bem mais rápido que regex em arquivos grandes."""
    saida, p = [], dados.find(palavra)
    while p >= 0:
        if not (sem_letra_antes and p and 97 <= dados[p - 1] <= 122):
            saida.append(p)
        p = dados.find(palavra, p + 1)
    return saida


def _revisoes(dados):
    """Fim (exclusivo) de cada seção terminada em %%EOF, já contando a quebra de linha."""
    fins = []
    for inicio in _posicoes(dados, b"%%EOF"):
        fim = inicio + 5
        if dados[fim:fim + 2] == b"\r\n":
            fim += 2
        elif dados[fim:fim + 1] in (b"\r", b"\n"):
            fim += 1
        fins.append(fim)
    return fins


_ANTES_DO_TR = re.compile(rb"(?<![\d.])3[ \t\r\n]+$")


def _tem_texto_invisivel(conteudo):
    """Há o operador `3 Tr` (texto que não é desenhado)? Parte das ocorrências de "Tr", que são raras:
    uma expressão regular sobre o stream inteiro leva segundos em streams binários grandes."""
    for p in _posicoes(conteudo, b"Tr"):
        seguinte = conteudo[p + 2:p + 3]
        if not seguinte.isalnum() and _ANTES_DO_TR.search(conteudo[max(0, p - 8):p]):
            return True
    return False


def _distantes(data_a, data_b, segundos=120):
    """As duas datas PDF (D:AAAAMMDDHHMMSS…) diferem em mais do que `segundos`?"""
    momentos = []
    for texto in (data_a, data_b):
        digitos = re.sub(r"\D", "", texto.split("+")[0].split("-")[0].split("Z")[0])[:14]
        try:
            momentos.append(datetime.strptime(digitos.ljust(14, "0") if len(digitos) >= 8 else "", "%Y%m%d%H%M%S"))
        except ValueError:
            return data_a != data_b
    return abs((momentos[0] - momentos[1]).total_seconds()) > segundos


def _tabelas_xref(dados):
    """Tabelas xref clássicas: offset, entradas em uso, livres e objetos marcados como apagados."""
    tabelas = []
    inicio_secao = re.compile(rb"xref[ \t]*[\r\n]+")
    for inicio in _posicoes(dados, b"xref", sem_letra_antes=True):
        m = inicio_secao.match(dados, inicio)
        if not m:
            continue
        pos, em_uso, livres, apagados = m.end(), 0, 0, []
        while True:
            cab = re.compile(rb"(\d+)[ \t]+(\d+)[ \t]*[\r\n]+").match(dados, pos)
            if not cab:
                break
            primeiro, quantidade, pos = int(cab.group(1)), int(cab.group(2)), cab.end()
            for k in range(min(quantidade, 200000)):
                linha = re.compile(rb"(\d{10}) (\d{5}) ([nf])[ \t\r\n]{0,2}").match(dados, pos)
                if not linha:
                    break
                pos = linha.end()
                if linha.group(3) == b"n":
                    em_uso += 1
                else:
                    livres += 1
                    if primeiro + k != 0:
                        apagados.append(primeiro + k)
        chaves, bruto = {}, b""
        trailer = re.compile(rb"\s*trailer\s*").match(dados, pos)
        if trailer:
            fim = dados.find(b"startxref", trailer.end(), trailer.end() + 8192)
            bruto = dados[trailer.end():fim if fim > 0 else trailer.end() + 8192]
            chaves = dicionario(bruto)
        tabelas.append({"offset": m.start(), "tipo": "tabela", "em_uso": em_uso, "livres": livres,
                        "apagados": apagados, "chaves": chaves, "bruto": bruto})
    return tabelas


def _contagens(pdf, textos_brutos):
    """Contagem de palavras-chave nos dicionários (inclui objetos de /ObjStm) e disfarces com #xx."""
    junto_bruto = b"\n".join(textos_brutos)
    junto = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), junto_bruto)
    linhas, disfarcadas = [], []
    diretos = [o for o in pdf.objetos if o.origem is None]
    for palavra in ESTRUTURA:
        if palavra == b"obj":
            n = len(diretos)
        elif palavra == b"xref":
            n = len(_posicoes(pdf.dados, b"xref", sem_letra_antes=True))
        elif palavra == b"stream":
            n = sum(1 for o in diretos if o.stream)
        else:
            n = pdf.dados.count(palavra)
        linhas.append((palavra.decode(), milhar(n) + ("+" if pdf.objetos_demais and palavra in (b"obj", b"stream") else ""), ""))
    contagem = {}
    for chave in CHAVES:
        padrao = re.compile(re.escape(chave.encode()) + rb"(?![A-Za-z0-9])")
        n, n_bruto = len(padrao.findall(junto)), len(padrao.findall(junto_bruto))
        contagem[chave] = n
        obs = ""
        if n > n_bruto:
            obs = f"{n - n_bruto} escrita(s) com escape #xx (disfarce)"
            disfarcadas.append(chave)
        linhas.append((chave, milhar(n), obs))
    return linhas, contagem, disfarcadas


def _campos_info(pdf, obj, cifrado):
    rotulos = (("Title", "Título"), ("Author", "Autor"), ("Subject", "Assunto"), ("Keywords", "Palavras-chave"),
               ("Creator", "Criador (programa de origem)"), ("Producer", "Produtor (gerador do PDF)"),
               ("CreationDate", "Data de criação"), ("ModDate", "Data de modificação"), ("Trapped", "Trapped"),
               ("Company", "Empresa"), ("SourceModified", "Origem modificada em"))
    campos = {}
    for chave, rotulo in rotulos:
        if chave not in obj.chaves:
            continue
        if cifrado:
            campos[rotulo] = "(cifrado)"
            continue
        valor = _texto_de(pdf, obj.chaves[chave]) or _valor_nome(obj.chaves[chave]) or ""
        campos[rotulo] = data_pdf(valor) if "Date" in chave or chave == "SourceModified" else valor.strip("\0 ")
    for chave in obj.chaves:  # chaves fora do padrão também contam
        if chave not in dict(rotulos) and not cifrado:
            valor = _texto_de(pdf, obj.chaves[chave])
            if valor:
                campos[f"{chave} (campo personalizado)"] = valor[:300]
    return campos


def periciar(dados, laudo):
    pdf = Pdf(dados)
    pdf.abrir_objstm()
    fins = _revisoes(dados)
    for obj in pdf.objetos:
        obj.revisao = min(bisect.bisect_left(fins, obj.offset + 1), max(len(fins) - 1, 0)) if fins else 0

    # --- Cabeçalho e trailers ---
    cabecalho = re.search(rb"%PDF-(\d\.\d)", dados[:1024])
    tabelas = _tabelas_xref(dados)
    for obj in pdf.objetos:
        if obj.nome("Type") == "XRef":
            tabelas.append({"offset": obj.offset, "tipo": "stream (objeto %d)" % obj.num, "em_uso": None,
                            "livres": None, "apagados": [], "chaves": obj.chaves, "bruto": b""})
    tabelas.sort(key=lambda t: t["offset"])
    com_raiz = [t for t in tabelas if "Root" in t["chaves"]]
    com_info = [t for t in tabelas if "Info" in t["chaves"]]
    cifrado = any("Encrypt" in t["chaves"] for t in tabelas)
    linearizado = any("Linearized" in o.chaves for o in pdf.objetos[:3])
    assinaturas = [o for o in pdf.objetos if o.origem is None and "ByteRange" in o.chaves and "Contents" in o.chaves]
    paginas = {o.num for o in pdf.objetos if o.nome("Type") == "Page"}

    # Seções terminadas em %%EOF. Não contam como edição: a primeira (documento original), a segunda de
    # um PDF linearizado (resto do original) e as que não definem objeto nenhum, só outra tabela xref,
    # como o Word e o PowerPoint gravam ao exportar ("arquivo híbrido").
    n_secoes = len(fins)
    por_secao = [set() for _ in range(max(n_secoes, 1))]
    for o in pdf.objetos:
        por_secao[o.revisao].add(o.num)
    originais = 2 if linearizado and n_secoes > 1 else 1
    incrementais = sum(1 for r in range(originais, n_secoes) if por_secao[r])

    geral = laudo.secao("PDF: visão geral")
    geral.campos({
        "Versão no cabeçalho": f"PDF {cabecalho.group(1).decode()}" if cabecalho else "cabeçalho não encontrado",
        "Posição do cabeçalho": f"byte {cabecalho.start()}" if cabecalho else None,
        "Páginas (objetos /Page)": milhar(len(paginas)),
        "Objetos definidos": milhar(len(pdf.objetos)) + (" (limite atingido; há mais)" if pdf.objetos_demais else ""),
        "Objetos com stream": milhar(sum(1 for o in pdf.objetos if o.stream)),
        "Seções terminadas em %%EOF": n_secoes,
        "Atualizações incrementais": incrementais,
        "Linearizado (otimizado para web)": "sim" if linearizado else "não",
        "Cifrado": "sim" if cifrado else "não",
        "Assinaturas digitais": len(assinaturas) or None,
    })
    if not cabecalho:
        laudo.alerta("atencao", "O cabeçalho %PDF não foi encontrado no início",
                     "Todo PDF começa com %PDF-versão. Sem ele, o arquivo está corrompido ou não é um PDF.")
    elif cabecalho.start() > 0:
        laudo.alerta("atencao", f"Há {cabecalho.start()} byte(s) antes do cabeçalho %PDF",
                     "Leitores toleram lixo antes do cabeçalho, e isso é usado para embutir outro formato no mesmo "
                     "arquivo (arquivo poliglota). O trecho parece ser: "
                     + assinatura_provavel(dados[:cabecalho.start()]) + ".")
        geral.texto(hexdump(dados[:cabecalho.start()]), titulo="Bytes antes do cabeçalho")
    if cifrado:
        laudo.alerta("info", "O PDF está cifrado",
                     "Textos e streams estão criptografados: a perícia mostra a estrutura e as contagens, mas não "
                     "consegue ler metadados, JavaScript nem anotações. Abra uma cópia sem senha para a análise completa.")

    # --- Contagem de palavras-chave ---
    textos = [o.corpo for o in pdf.objetos] + [t["bruto"] for t in tabelas]
    linhas_chave, contagem, disfarcadas = _contagens(pdf, textos)
    laudo.secao("Palavras-chave (como o pdfid)", aberta=False).tabela(
        ["Palavra", "Ocorrências", "Observação"], linhas_chave,
        nota="As palavras de estrutura são contadas no arquivo bruto. As demais são contadas nos dicionários dos "
             "objetos, inclusive os guardados em streams de objetos (/ObjStm), que o pdfid não abre.")
    if disfarcadas:
        laudo.alerta("alerta", "Há palavras-chave disfarçadas com escapes #xx: " + ", ".join(disfarcadas),
                     "Escrever /J#61vaScript em vez de /JavaScript não muda o comportamento do PDF, só dificulta a "
                     "detecção por ferramentas. Geradores legítimos não fazem isso.")

    # --- Revisões (atualizações incrementais) ---
    limites = [0] + fins
    startxrefs = [int(m.group(1)) for m in re.finditer(rb"startxref\s+(\d+)", dados)]
    ja_vistos, linhas_rev, redefinidos = set(), [], {}
    for r in range(n_secoes):
        numeros = por_secao[r]
        repetidos = sorted(numeros & ja_vistos)
        for numero in repetidos:
            redefinidos.setdefault(numero, []).append(r + 1)
        if r == 0:
            papel = "primeira página (linearização)" if linearizado and n_secoes > 1 else "documento original"
        elif r == 1 and linearizado:
            papel = "restante do documento original"
        elif not numeros:
            papel = "só outra tabela xref, sem conteúdo novo"
        else:
            papel = "atualização incremental"
        linhas_rev.append((r + 1, papel, milhar(limites[r + 1]), tamanho_legivel(limites[r + 1] - limites[r]),
                           milhar(len(numeros)), milhar(len(repetidos)),
                           milhar(startxrefs[r]) if r < len(startxrefs) else ""))
        ja_vistos |= numeros
    s_rev = laudo.secao("Revisões e atualização incremental")
    s_rev.tabela(["Seção", "Papel", "Termina no byte", "Tamanho", "Objetos definidos", "Objetos redefinidos",
                  "startxref"], linhas_rev,
                 nota="Ao editar e salvar, muitos programas não reescrevem o PDF: acrescentam ao final os objetos "
                      "novos, outra tabela xref e outro %%EOF. O conteúdo antigo continua no arquivo.")
    if redefinidos:
        s_rev.tabela(
            ["Objeto", "Tipo (versão atual)", "Redefinido na(s) seção(ões)", "Versões no arquivo"],
            [(n, (pdf.atual(n).nome("Type") or "") + ("/" + pdf.atual(n).nome("Subtype") if pdf.atual(n).nome("Subtype") else ""),
              ", ".join(map(str, secoes)), len(pdf.por_numero[n])) for n, secoes in sorted(redefinidos.items())],
            titulo="Objetos substituídos por versões mais novas",
            nota="As versões antigas continuam no arquivo e podem ser lidas com um editor hexadecimal ou com o qpdf.")
    if incrementais:
        if assinaturas:
            detalhe = ("O arquivo também tem assinatura digital, e assinar um PDF acrescenta legitimamente uma "
                       "atualização incremental. Veja na seção de assinaturas se alguma cobre o arquivo inteiro.")
        else:
            detalhe = ("O arquivo foi salvo de novo depois de criado, e o conteúdo anterior continua dentro dele. É o "
                       "principal vestígio de edição em PDF, mas também acontece em usos legítimos: preencher "
                       "formulário, comentar ou assinar. Veja quais objetos foram substituídos.")
        laudo.alerta("atencao", f"O PDF tem {incrementais} atualização(ões) incremental(is)", detalhe)
    # Entrada 'f' (livre) só interessa quando o objeto ainda está no corpo do arquivo. Em arquivos híbridos
    # (Word, PowerPoint) os objetos guardados em /ObjStm, e os próprios /ObjStm e /XRef, aparecem como
    # livres na tabela clássica para ficarem fora do alcance de leitores antigos: isso é normal.
    livres = {n for t in tabelas for n in t["apagados"]}
    apagados = sorted(n for n in livres if any(o.origem is None and o.nome("Type") not in ("ObjStm", "XRef")
                                               for o in pdf.por_numero.get(n, [])))
    if apagados:
        s_rev.tabela(["Objeto", "Tipo", "Seção em que foi definido"],
                     [(n, (pdf.atual(n).nome("Type") or "") + ("/" + pdf.atual(n).nome("Subtype") if pdf.atual(n).nome("Subtype") else ""),
                       pdf.atual(n).revisao + 1) for n in apagados],
                     titulo="Objetos marcados como apagados que continuam no arquivo")
        laudo.alerta("atencao", f"{len(apagados)} objeto(s) apagado(s) continuam dentro do arquivo",
                     "A tabela xref marca esses objetos como livres ('f'), ou seja, removidos numa edição, mas o "
                     "conteúdo deles não foi retirado do arquivo e pode ser recuperado. Números: "
                     + ", ".join(map(str, apagados[:30])) + ("…" if len(apagados) > 30 else "") + ".")
    if fins:
        sobra = dados[fins[-1]:]
        if sobra.strip(b"\x00\r\n\t "):
            s_rev.campos({"Posição": f"byte {milhar(fins[-1])}", "Tamanho": tamanho_legivel(len(sobra)),
                          "Parece ser": assinatura_provavel(sobra),
                          "SHA-256 do trecho": hashlib.sha256(sobra).hexdigest()},
                         titulo="Dados depois do último %%EOF")
            s_rev.texto(hexdump(sobra), titulo="Primeiros bytes do trecho")
            laudo.alerta("alerta", f"Há {tamanho_legivel(len(sobra))} de dados depois do último %%EOF",
                         "O leitor de PDF ignora o que vem depois do fim do arquivo, por isso esse espaço serve para "
                         "esconder outro arquivo. O trecho parece ser: " + assinatura_provavel(sobra) + ".")
    else:
        laudo.alerta("atencao", "O PDF não tem o marcador %%EOF", "O arquivo está truncado ou corrompido.")

    # --- Tabelas xref e trailers ---
    s_xref = laudo.secao("Tabelas xref e trailers", aberta=False)
    s_xref.tabela(
        ["Offset", "Tipo", "Em uso (n)", "Livres (f)", "/Size", "/Root", "/Info", "/Prev", "/Encrypt"],
        [(milhar(t["offset"]), t["tipo"], "" if t["em_uso"] is None else milhar(t["em_uso"]),
          "" if t["livres"] is None else milhar(t["livres"]),
          *(_curto(t["chaves"].get(k, b""), 24) for k in ("Size", "Root", "Info", "Prev", "Encrypt")))
         for t in tabelas],
        nota="A leitura do PDF começa pelo fim: startxref aponta a tabela mais recente, e /Prev encadeia as "
             "anteriores. Em arquivos que também usam stream de referências (Word, PowerPoint), os objetos "
             "comprimidos aparecem como livres na tabela clássica.")
    ids = [t["chaves"]["ID"] for t in tabelas if "ID" in t["chaves"]]
    if ids:
        partes = re.findall(rb"<([0-9A-Fa-f\s]*)>", ids[-1])
        if len(partes) == 2:
            a, b = (re.sub(rb"\s", b"", p).decode().lower() for p in partes)
            s_xref.campos({"ID permanente (da criação)": a, "ID da versão atual": b}, titulo="Identificador do arquivo (/ID)")
            s_xref.observacao("A primeira metade do /ID é fixada na criação e a segunda muda a cada gravação. Metades "
                              "iguais indicam arquivo nunca regravado; diferentes não provam edição, porque vários "
                              "geradores já criam o arquivo assim. Dois arquivos com a mesma primeira metade "
                              "descendem do mesmo original.")

    # --- Metadados ---
    s_meta = laudo.secao("Metadados")
    info, moddate_bruta, criacao_bruta = {}, "", ""
    if com_info:
        numero = _ref(com_info[-1]["chaves"]["Info"])
        versoes = pdf.por_numero.get(numero, []) if numero is not None else []
        if versoes:
            info = _campos_info(pdf, versoes[-1], cifrado)
            moddate_bruta = _texto_de(pdf, versoes[-1].chaves.get("ModDate")) or ""
            criacao_bruta = _texto_de(pdf, versoes[-1].chaves.get("CreationDate")) or ""
            s_meta.campos(info, titulo=f"Dicionário Info (objeto {numero})")
            for k, antiga in enumerate(versoes[:-1]):
                campos_antigos = _campos_info(pdf, antiga, cifrado)
                if campos_antigos != info:
                    s_meta.campos(campos_antigos, titulo=f"Versão anterior do Info (seção {antiga.revisao + 1}), ainda no arquivo")
            if len(versoes) > 1:
                laudo.alerta("atencao", "Os metadados foram regravados e a versão anterior continua no arquivo",
                             "O dicionário Info tem mais de uma versão. Compare a atual com as anteriores na seção "
                             "de metadados: elas mostram autor, programa e datas de antes da edição.")
    if not info and not cifrado:
        s_meta.observacao("O arquivo não tem dicionário Info (ou ele está vazio).")
    pacotes = []
    for obj in pdf.objetos:
        if obj.nome("Type") == "Metadata" and obj.stream and not cifrado:
            bruto = pdf.conteudo(obj) if pdf.filtros(obj) else dados[obj.stream[0]:obj.stream[1]]
            if bruto:
                pacotes.append((obj, bruto))
    xmp = {}
    for k, (obj, bruto) in enumerate(pacotes):
        campos_xmp = ler_xmp(bruto)
        if k == len(pacotes) - 1:
            xmp = campos_xmp
        rotulo = "XMP atual" if k == len(pacotes) - 1 else f"XMP anterior (seção {obj.revisao + 1}), ainda no arquivo"
        s_meta.campos(campos_xmp, titulo=f"{rotulo}, objeto {obj.num}")
    criacao, modificacao = info.get("Data de criação"), info.get("Data de modificação")
    # Geradores gravam as duas datas com segundos de diferença; só interessa intervalo acima de 2 minutos
    if criacao and modificacao and _distantes(criacao_bruta, moddate_bruta):
        laudo.alerta("info", "A data de modificação é diferente da data de criação",
                     f"Criação: {criacao}. Modificação: {modificacao}. O documento foi regravado depois de criado. "
                     "Essas datas vêm do relógio do computador de quem gerou o arquivo e podem ser editadas.")
    programas = " | ".join(str(info.get(k, "")) for k in ("Criador (programa de origem)", "Produtor (gerador do PDF)"))
    programas += " | " + str(xmp.get("Ferramenta de criação (XMP)", "")) + " | " + str(xmp.get("Produtor (XMP)", ""))
    achados = [e for e in EDITORES_PDF if e in programas.lower()]
    if achados:
        laudo.alerta("atencao", "Os metadados citam um programa capaz de editar PDF",
                     f"Programas registrados: {programas.strip(' |')}. Um documento que deveria ter saído direto de um "
                     "sistema (banco, órgão público, ERP) e aparece gerado por editor merece conferência. Para "
                     "documentos feitos pela própria pessoa, é normal.")
    # Compara até o minuto (AAAAMMDDHHMM); os dois blocos gravam a mesma hora local
    def _so_digitos(texto):
        return re.sub(r"\D", "", texto)[:12]
    if moddate_bruta and not cifrado and xmp.get("Modificado em (XMP)") and \
            _so_digitos(moddate_bruta) != _so_digitos(xmp["Modificado em (XMP)"]):
        laudo.alerta("atencao", "A data de modificação do Info difere da do XMP",
                     f"Info: {info['Data de modificação']}. XMP: {xmp['Modificado em (XMP)']}. Os dois blocos deveriam "
                     "andar juntos; divergência indica que um deles foi alterado por ferramenta que não atualiza o outro.")

    # --- Objetos ---
    def _descricao(o):
        return (o.nome("Type") or "") + ("/" + o.nome("Subtype") if o.nome("Subtype") else "")
    laudo.secao("Objetos", aberta=False).tabela(
        ["Nº", "Geração", "Offset", "Seção", "Tipo/Subtipo", "Filtros", "Stream"],
        [(o.num, o.ger, milhar(o.offset) if o.origem is None else f"em ObjStm {o.origem}", o.revisao + 1,
          _descricao(o), ", ".join(pdf.filtros(o)), tamanho_legivel(o.stream[1] - o.stream[0]) if o.stream else "")
         for o in pdf.objetos],
        limite=1500, nota="Tudo num PDF é objeto: páginas, fontes, imagens, formulários, metadados. "
                          "Objetos repetidos com o mesmo número são versões sucessivas.")

    if cifrado:
        return {}

    _secao_imagens(pdf, laudo)

    # --- Comentários e anotações ---
    linhas_anot, ocultas, contagem_tipos = [], 0, {}
    for o in pdf.objetos:
        subtipo = o.nome("Subtype")
        if not subtipo or not (o.nome("Type") == "Annot" or ("Rect" in o.chaves and subtipo in ANOTACOES)):
            continue
        contagem_tipos[subtipo] = contagem_tipos.get(subtipo, 0) + 1
        try:
            sinal = int(o.chaves.get("F", b"0"))
        except ValueError:
            sinal = 0
        escondida = bool(sinal & 2 or sinal & 32)
        if subtipo in ("Link", "Widget", "Popup") and not escondida:
            continue
        ocultas += escondida
        linhas_anot.append((o.num, o.revisao + 1, ANOTACOES.get(subtipo, subtipo), _texto_de(pdf, o.chaves.get("T")) or "",
                            data_pdf(_texto_de(pdf, o.chaves.get("M")) or ""),
                            (_texto_de(pdf, o.chaves.get("Contents")) or "")[:500],
                            "oculta" if escondida else ""))
    if contagem_tipos:
        s_anot = laudo.secao("Comentários e anotações")
        s_anot.campos({ANOTACOES.get(t, t): n for t, n in sorted(contagem_tipos.items())}, titulo="Quantidade por tipo")
        s_anot.tabela(["Objeto", "Seção", "Tipo", "Autor", "Data", "Texto", "Visibilidade"], linhas_anot,
                      nota="Links, campos de formulário e janelas de nota só entram na tabela quando estão ocultos.")
        if ocultas:
            laudo.alerta("atencao", f"{ocultas} anotação(ões) marcada(s) como oculta(s)",
                         "Anotações com o sinalizador Hidden ou NoView existem no arquivo, mas não aparecem na tela.")
        if contagem_tipos.get("Redact"):
            laudo.alerta("atencao", "Há tarjas de redação ainda não aplicadas",
                         "Uma anotação /Redact só marca a área: enquanto não for aplicada, o texto por baixo continua "
                         "no arquivo e pode ser copiado.")
        visiveis = [l for l in linhas_anot if not l[6]]
        if visiveis:
            laudo.alerta("info", f"O PDF tem {len(visiveis)} comentário(s) ou marcação(ões)",
                         "Comentários guardam autor e data próprios, às vezes diferentes dos metadados do documento.")

    # --- Camadas e texto invisível ---
    camadas = {o.num: _texto_de(pdf, o.chaves.get("Name")) or f"(objeto {o.num})" for o in pdf.objetos if o.nome("Type") == "OCG"}
    desligadas = set()
    for o in pdf.objetos:
        if b"/OFF" in o.corpo:
            for trecho in re.findall(rb"/OFF\s*\[([^\]]*)\]", o.corpo):
                desligadas |= {int(n) for n in _REFS.findall(trecho)}
    invisivel, analisados = 0, 0
    for o in pdf.objetos:
        if not o.stream or o.nome("Type") or o.nome("Subtype") or "Length1" in o.chaves or analisados >= 3000:
            continue
        if any(f not in ("FlateDecode", "Fl", "ASCIIHexDecode", "ASCII85Decode") for f in pdf.filtros(o)):
            continue
        conteudo = pdf.conteudo(o, 4 * 1024 * 1024) if pdf.filtros(o) else dados[o.stream[0]:o.stream[0] + 4 * 1024 * 1024]
        analisados += 1
        if conteudo and b"BT" in conteudo and _tem_texto_invisivel(conteudo):
            invisivel += 1
    if camadas or invisivel:
        s_cam = laudo.secao("Camadas e conteúdo invisível")
        s_cam.tabela(["Objeto", "Camada", "Estado padrão"],
                     [(n, nome, "desligada (não aparece)" if n in desligadas else "ligada") for n, nome in camadas.items()])
        fora = [nome for n, nome in camadas.items() if n in desligadas]
        if fora:
            laudo.alerta("atencao", f"{len(fora)} camada(s) desligada(s) por padrão",
                         "O conteúdo dessas camadas está no arquivo, mas não aparece ao abrir: " + ", ".join(fora[:10])
                         + ". Ligue-as no painel de camadas do leitor para ver.")
        if invisivel:
            s_cam.campos({"Streams de página com texto em modo invisível (3 Tr)": invisivel})
            laudo.alerta("info", f"{invisivel} trecho(s) de página usam texto invisível",
                         "O modo de renderização 3 desenha texto que não aparece. É o normal em documentos "
                         "digitalizados com OCR (o texto fica atrás da imagem), mas também serve para esconder "
                         "conteúdo. Selecione tudo e copie o texto do PDF para comparar com o que se vê.")

    # --- Conteúdo ativo ---
    s_ativo = laudo.secao("Conteúdo ativo e sinais de código malicioso")
    codigos = []
    for o in pdf.objetos:
        if "JS" in o.chaves:
            codigo = _texto_de(pdf, o.chaves["JS"])
            codigos.append((o, codigo if codigo is not None else "(não foi possível decodificar o código)"))
    for o, codigo in codigos[:20]:
        s_ativo.texto(codigo, titulo=f"JavaScript no objeto {o.num} (seção {o.revisao + 1})")
    if codigos:
        laudo.alerta("alerta", f"O PDF contém JavaScript ({len(codigos)} bloco(s))",
                     "JavaScript em PDF é o meio mais comum de entrega de código malicioso, embora formulários "
                     "legítimos também usem (validação e cálculo de campos). O código está transcrito na seção de "
                     "conteúdo ativo; ele não foi executado.")
    acoes = []
    for o in pdf.objetos:
        for gatilho in ("OpenAction", "AA"):
            if gatilho not in o.chaves:
                continue
            valor = o.chaves[gatilho]
            alvo, corpo = pdf.resolver(valor)
            if valor.lstrip()[:1] == b"[" or corpo.lstrip()[:1] == b"[":
                tipo_acao = "ir para uma página (destino)"
            else:
                chaves = alvo.chaves if alvo else dicionario(valor)
                tipo_acao = _valor_nome(chaves.get("S")) or ("várias ações" if gatilho == "AA" else "?")
                if gatilho == "AA":
                    internos = set(re.findall(rb"/S\s*/(\w+)", corpo if alvo else valor))
                    for ref in _REFS.findall(corpo if alvo else valor):
                        destino = pdf.atual(int(ref))
                        if destino and destino.nome("S"):
                            internos.add(destino.nome("S").encode())
                    if internos:
                        tipo_acao = ", ".join(sorted(i.decode() for i in internos))
            acoes.append((o.num, _descricao(o), "/" + gatilho, tipo_acao, _curto(valor, 60)))
    s_ativo.tabela(["Objeto", "Tipo do objeto", "Gatilho", "Ação", "Valor"], acoes, titulo="Ações automáticas",
                   nota="/OpenAction roda ao abrir o documento; /AA roda em eventos (abrir página, fechar, focar campo).")
    perigosas = [a for a in acoes if any(p in a[3] for p in ("JavaScript", "Launch", "ImportData", "SubmitForm", "URI", "GoToR", "GoToE"))]
    if perigosas:
        laudo.alerta("alerta", "Há ação automática que executa algo ao abrir ou usar o PDF",
                     "Ações encontradas: " + "; ".join(f"{a[2]} → {a[3]} (objeto {a[0]})" for a in perigosas[:8])
                     + ". Combinada com JavaScript ou /Launch, é o padrão de PDFs maliciosos.")
    elif any(a[2] == "/OpenAction" for a in acoes):
        laudo.alerta("info", "O PDF define uma ação de abertura",
                     "Neste arquivo ela só posiciona a visualização (página ou zoom), o que é comum e inofensivo.")
    lancamentos = [(o.num, _curto(o.corpo, 200)) for o in pdf.objetos if o.nome("S") == "Launch"]
    s_ativo.tabela(["Objeto", "Conteúdo"], lancamentos, titulo="Ações /Launch (abrir programa ou arquivo)")
    if lancamentos:
        laudo.alerta("alerta", "O PDF tenta abrir um programa ou arquivo externo (/Launch)",
                     "A ação /Launch pede ao leitor que execute algo no computador. Não há uso legítimo comum.")

    embutidos = []
    for o in pdf.objetos:
        if o.nome("Type") != "Filespec" and "EF" not in o.chaves:
            continue
        nome_arquivo = _texto_de(pdf, o.chaves.get("UF")) or _texto_de(pdf, o.chaves.get("F")) or "(sem nome)"
        alvo_ef, corpo_ef = pdf.resolver(o.chaves.get("EF", b""))
        ref = re.search(rb"/(?:F|UF)\s+(\d+)\s+\d+\s+R", corpo_ef if alvo_ef else o.chaves.get("EF", b""))
        fluxo = pdf.atual(int(ref.group(1))) if ref else None
        conteudo = pdf.conteudo(fluxo) if fluxo and pdf.filtros(fluxo) else \
            (dados[fluxo.stream[0]:fluxo.stream[1]] if fluxo and fluxo.stream else None)
        embutidos.append((o.num, nome_arquivo, tamanho_legivel(len(conteudo)) if conteudo is not None else "?",
                          assinatura_provavel(conteudo) if conteudo else "",
                          hashlib.sha256(conteudo).hexdigest() if conteudo is not None else ""))
    s_ativo.tabela(["Objeto", "Nome", "Tamanho", "Parece ser", "SHA-256"], embutidos, titulo="Arquivos embutidos")
    if embutidos:
        laudo.alerta("atencao", f"O PDF carrega {len(embutidos)} arquivo(s) embutido(s)",
                     "Nomes: " + ", ".join(e[1] for e in embutidos[:10]) + ". Anexos são legítimos em notas fiscais "
                     "(XML) e portfólios, mas também são um meio de entregar arquivos perigosos.")
    urls = []
    for o in pdf.objetos:
        if "URI" in o.chaves and o.chaves["URI"].lstrip()[:1] in (b"(", b"<") and o.chaves["URI"].lstrip()[:2] != b"<<":
            url = texto_pdf(o.chaves["URI"])
            if url and url not in urls:
                urls.append(url)
    s_ativo.tabela(["Endereço"], [(u,) for u in urls], titulo="Links para fora do documento", limite=300)
    s_ativo.blocos.insert(0, {"tipo": "campos", "titulo": "O que foi verificado", "itens": {
        "Código JavaScript (/JS)": f"{len(codigos)} bloco(s) encontrado(s)" if codigos else "não encontrado",
        "Ação ao abrir (/OpenAction)": "presente" if any(a[2] == "/OpenAction" for a in acoes) else "não encontrada",
        "Ações em eventos (/AA)": "presentes" if any(a[2] == "/AA" for a in acoes) else "não encontradas",
        "Abrir programa (/Launch)": f"{len(lancamentos)} encontrada(s)" if lancamentos else "não encontrado",
        "Arquivos embutidos": len(embutidos) if embutidos else "nenhum",
        "Links externos": len(urls) if urls else "nenhum",
        "Formulário XFA / mídia rica": "presente" if contagem.get("/XFA") or contagem.get("/RichMedia") else "não encontrado",
    }})
    s_ativo.observacao("O JavaScript é procurado em todos os objetos, inclusive nos comprimidos (/ObjStm) e nos escritos "
                       "com disfarce (#xx). Quando existe, o código aparece transcrito acima, sem ser executado.")
    if urls:
        laudo.alerta("info", f"O PDF tem {len(urls)} link(s) externo(s)",
                     "Confira os endereços na seção de conteúdo ativo: em golpes, o texto visível do link costuma "
                     "esconder um destino diferente.")
    for chave, titulo, detalhe in (
        ("/XFA", "O PDF usa formulário XFA", "XFA é um formato antigo de formulário dinâmico, com scripts próprios, "
         "já explorado em ataques. Leitores atuais quase não o suportam."),
        ("/RichMedia", "O PDF tem mídia rica (Flash/3D)", "Conteúdo /RichMedia foi muito usado para explorar o Flash."),
        ("/JBIG2Decode", "O PDF usa o filtro JBIG2", "É um compressor de imagens em preto e branco comum em "
         "digitalizações; aparece aqui porque já teve falhas exploradas. Sozinho, não indica problema."),
    ):
        if contagem.get(chave):
            laudo.alerta("info" if chave == "/JBIG2Decode" else "atencao", titulo, detalhe)

    # --- Assinaturas ---
    if assinaturas:
        linhas_ass = []
        for o in assinaturas:
            faixa = [int(n) for n in re.findall(rb"\d+", o.chaves.get("ByteRange", b""))]
            cobre = ""
            if len(faixa) == 4:
                fim_assinado = faixa[2] + faixa[3]
                cobre = "o arquivo inteiro" if fim_assinado >= len(dados.rstrip(b"\r\n \x00")) else \
                    f"só até o byte {milhar(fim_assinado)} de {milhar(len(dados))}"
                if fim_assinado < len(dados.rstrip(b"\r\n \x00")) and o is assinaturas[-1]:
                    laudo.alerta("atencao", "Há conteúdo acrescentado depois da última assinatura digital",
                                 f"A assinatura cobre até o byte {milhar(fim_assinado)}, e o arquivo tem "
                                 f"{milhar(len(dados))}. O que veio depois não está protegido por ela. Pode ser uma "
                                 "atualização permitida (carimbo do tempo, dados de validação) ou alteração posterior.")
            linhas_ass.append((o.num, _texto_de(pdf, o.chaves.get("Name")) or "", data_pdf(_texto_de(pdf, o.chaves.get("M")) or ""),
                               _valor_nome(o.chaves.get("SubFilter")) or "", _texto_de(pdf, o.chaves.get("Reason")) or "",
                               _texto_de(pdf, o.chaves.get("Location")) or "", cobre))
        laudo.secao("Assinaturas digitais").tabela(
            ["Objeto", "Nome", "Data declarada", "Formato", "Motivo", "Local", "Cobre"], linhas_ass,
            nota="A perícia mostra o que a assinatura declara e que parte do arquivo ela cobre. Ela NÃO confere a "
                 "validade criptográfica nem o certificado: use o validador do ITI (validar.iti.gov.br) ou o Acrobat.")
        laudo.alerta("info", f"O PDF tem {len(assinaturas)} assinatura(s) digital(is)",
                     "A validade criptográfica não é conferida aqui; veja a seção de assinaturas.")
    return {}
