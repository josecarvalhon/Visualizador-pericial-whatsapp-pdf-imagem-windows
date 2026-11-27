"""Perícia de imagens: marcadores do JPEG, chunks do PNG, EXIF completo e dados escondidos.

Tudo é lido direto dos bytes. A análise de nível de erro (ELA) é feita no navegador.
"""
import base64
import hashlib
import re
import struct
import zlib

from metadados import _graus, _ler_ifd, milhar, tamanho_legivel
from pericia_comum import assinatura_provavel, hexdump

EDITORES = ("photoshop", "gimp", "lightroom", "snapseed", "picsart", "canva", "pixelmator", "affinity",
            "paint.net", "facetune", "photoscape", "corel", "paintshop", "inkscape", "illustrator", "luminar")

# ---------- EXIF ----------

TAGS = {
    0x010E: "Descrição", 0x010F: "Fabricante", 0x0110: "Modelo", 0x0112: "Orientação",
    0x0131: "Software", 0x0132: "Data de modificação", 0x013B: "Artista", 0x013C: "Computador",
    0x8298: "Direitos autorais", 0x829A: "Tempo de exposição (s)", 0x829D: "Abertura (f/)",
    0x8827: "ISO", 0x9003: "Data da foto (original)", 0x9004: "Data de digitalização",
    0x9010: "Fuso da modificação", 0x9011: "Fuso da foto", 0x9209: "Flash", 0x920A: "Distância focal (mm)",
    0xA002: "Largura registrada no EXIF", 0xA003: "Altura registrada no EXIF",
    0xA420: "ID único da imagem", 0xA431: "Número de série da câmera", 0xA433: "Fabricante da lente",
    0xA434: "Modelo da lente",
}


def _limpo(valor):
    if isinstance(valor, bytes):
        return None
    if isinstance(valor, float):
        return f"{valor:.4g}".replace(".", ",")
    if isinstance(valor, tuple):
        if not valor:
            return None
        return ", ".join(f"{v:.4g}" if isinstance(v, float) else str(v) for v in valor)
    return valor


def ler_exif(tiff):
    """Lê o bloco TIFF do EXIF. Devolve (campos legíveis, dados auxiliares)."""
    extra = {}
    if len(tiff) < 8 or tiff[:2] not in (b"II", b"MM"):
        return {}, extra
    ordem = "<" if tiff[:2] == b"II" else ">"
    (ifd0,) = struct.unpack(ordem + "I", tiff[4:8])
    tags = _ler_ifd(tiff, ifd0, ordem)
    # A miniatura fica no IFD1, apontado logo depois das entradas do IFD0
    if ifd0 + 2 <= len(tiff):
        (n,) = struct.unpack(ordem + "H", tiff[ifd0:ifd0 + 2])
        fim = ifd0 + 2 + n * 12
        if fim + 4 <= len(tiff):
            (ifd1,) = struct.unpack(ordem + "I", tiff[fim:fim + 4])
            if ifd1:
                mini = _ler_ifd(tiff, ifd1, ordem)
                inicio, tamanho = mini.get(0x0201), mini.get(0x0202)
                if isinstance(inicio, int) and isinstance(tamanho, int) and tamanho > 0:
                    extra["miniatura"] = tiff[inicio:inicio + tamanho]
    if isinstance(tags.get(0x8769), int):
        tags.update(_ler_ifd(tiff, tags[0x8769], ordem))
    campos = {}
    for codigo, nome in TAGS.items():
        valor = _limpo(tags.get(codigo))
        if valor not in (None, ""):
            campos[nome] = valor
    if 0x927C in tags:
        campos["Notas do fabricante (MakerNote)"] = "presentes"
    if isinstance(tags.get(0x8825), int):
        gps = _ler_ifd(tiff, tags[0x8825], ordem)
        lat, lon = _graus(gps.get(2), gps.get(1)), _graus(gps.get(4), gps.get(3))
        if lat is not None and lon is not None:
            campos["GPS"] = f"{lat:.6f}, {lon:.6f}"
            extra["gps"] = [lat, lon]
        if isinstance(gps.get(6), tuple) and gps[6]:
            campos["Altitude (m)"] = f"{gps[6][0]:.1f}".replace(".", ",")
        if isinstance(gps.get(0x1D), str) and gps[0x1D]:
            hora = gps.get(7)
            hora = ":".join(f"{int(v):02d}" for v in hora) if isinstance(hora, tuple) and len(hora) == 3 else ""
            campos["Data/hora do GPS (UTC)"] = f"{gps[0x1D]} {hora}".strip()
    extra["tags"] = tags
    return campos, extra


def ler_xmp(pacote):
    """Campos mais úteis de um pacote XMP (texto XML), sem interpretar o XML inteiro."""
    texto = pacote.decode("utf-8", "replace")
    campos = {}
    for rotulo, etiqueta in (
        ("Ferramenta de criação (XMP)", "xmp:CreatorTool"), ("Criado em (XMP)", "xmp:CreateDate"),
        ("Modificado em (XMP)", "xmp:ModifyDate"), ("Metadados alterados em (XMP)", "xmp:MetadataDate"),
        ("Produtor (XMP)", "pdf:Producer"), ("ID do documento (XMP)", "xmpMM:DocumentID"),
        ("ID da instância (XMP)", "xmpMM:InstanceID"), ("ID do documento original (XMP)", "xmpMM:OriginalDocumentID"),
    ):
        achado = re.search(etiqueta + r'(?:\s*=\s*"|>)([^<"]+)', texto)
        if achado:
            campos[rotulo] = achado.group(1).strip()
    autores = re.search(r"<dc:creator>.*?</dc:creator>", texto, re.S)
    if autores:
        nomes = re.findall(r"<rdf:li[^>]*>([^<]+)</rdf:li>", autores.group(0))
        if nomes:
            campos["Autor (XMP)"] = ", ".join(n.strip() for n in nomes)
    historico = re.findall(r'stEvt:softwareAgent\s*=\s*"([^"]+)"', texto) + \
        re.findall(r"<stEvt:softwareAgent>([^<]+)<", texto)
    if historico:
        campos["Histórico de edição (XMP)"] = " → ".join(dict.fromkeys(historico))
    return campos


# ---------- JPEG ----------

NOMES_JPEG = {
    0xD8: "SOI (início da imagem)", 0xD9: "EOI (fim da imagem)", 0xDA: "SOS (início da varredura)",
    0xDB: "DQT (tabela de quantização)", 0xC4: "DHT (tabela de Huffman)", 0xDD: "DRI (intervalo de reinício)",
    0xFE: "COM (comentário)", 0xC0: "SOF0 (quadro baseline)", 0xC1: "SOF1 (quadro sequencial estendido)",
    0xC2: "SOF2 (quadro progressivo)", 0xC3: "SOF3 (sem perdas)", 0xCC: "DAC (codificação aritmética)",
}

# Tabela de luminância padrão do JPEG (ordem natural) e o percurso em zigue-zague do arquivo
_LUMA = (16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56,
         14, 17, 22, 29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
         49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99)
_ZIGUEZAGUE = (0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20,
               13, 6, 7, 14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52,
               45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63)
_PROXIMO_MARCADOR = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")


def estimar_qualidade(tabela):
    """Qualidade (1–100) que geraria esta tabela de luminância na fórmula padrão (IJG)."""
    razao = sum(100 * tabela[i] / _LUMA[_ZIGUEZAGUE[i]] for i in range(64)) / 64
    if razao <= 0:
        return 100
    qualidade = (200 - razao) / 2 if razao <= 100 else 5000 / razao
    return max(1, min(100, round(qualidade)))


def _nome_marcador(m):
    if m in NOMES_JPEG:
        return NOMES_JPEG[m]
    if 0xE0 <= m <= 0xEF:
        return f"APP{m - 0xE0} (dados de aplicativo)"
    if 0xD0 <= m <= 0xD7:
        return f"RST{m - 0xD0} (reinício)"
    if 0xC5 <= m <= 0xCF:
        return f"SOF{m - 0xC0} (quadro)"
    return "marcador reservado"


def analisar_jpeg(dados):
    """Percorre os segmentos. Devolve dict com 'marcadores', 'sof', 'tabelas', 'apps', 'fim', etc."""
    r = {"marcadores": [], "tabelas": {}, "comentarios": [], "apps": [], "exif": None, "xmp": None,
         "fim": None, "sof": None, "varreduras": 0}
    r["marcadores"].append((0, "FFD8", NOMES_JPEG[0xD8], "", ""))
    i, n = 2, len(dados)
    while i + 1 < n:
        if dados[i] != 0xFF:
            r["quebrado"] = i
            break
        while i + 1 < n and dados[i + 1] == 0xFF:  # bytes de preenchimento
            i += 1
        marcador = dados[i + 1]
        if marcador == 0xD9:
            r["marcadores"].append((i, "FFD9", NOMES_JPEG[0xD9], "", ""))
            r["fim"] = i + 2
            break
        if i + 4 > n:
            break
        (comp,) = struct.unpack(">H", dados[i + 2:i + 4])
        bloco = dados[i + 4:i + 2 + comp]
        detalhe = ""
        if marcador == 0xE0 and bloco[:5] == b"JFIF\0" and len(bloco) >= 12:
            unidade = {0: "sem unidade", 1: "pontos/pol", 2: "pontos/cm"}.get(bloco[7], "?")
            dx, dy = struct.unpack(">HH", bloco[8:12])
            detalhe = f"JFIF {bloco[5]}.{bloco[6]:02d}, densidade {dx}×{dy} {unidade}"
        elif marcador == 0xE1 and bloco[:6] == b"Exif\0\0":
            detalhe = "EXIF (dados da câmera)"
            if r["exif"] is None:
                r["exif"] = bloco[6:]
        elif marcador == 0xE1 and bloco[:29] == b"http://ns.adobe.com/xap/1.0/\0":
            detalhe = "XMP (metadados Adobe)"
            r["xmp"] = bloco[29:]
        elif marcador == 0xE2 and bloco[:12] == b"ICC_PROFILE\0":
            detalhe = "perfil de cor ICC"
        elif marcador == 0xE2 and bloco[:4] == b"MPF\0":
            detalhe = "MPF (mais de uma imagem no arquivo)"
            r["mpf"] = True
        elif marcador == 0xED and bloco[:13] == b"Photoshop 3.0":
            detalhe = "recursos do Photoshop (IPTC/IRB)"
            r["photoshop"] = True
        elif marcador == 0xEE and bloco[:5] == b"Adobe":
            detalhe = "marcador Adobe"
        elif 0xE0 <= marcador <= 0xEF:
            rotulo = bloco[:24].split(b"\0", 1)[0].decode("latin-1", "replace")
            detalhe = "identificador: " + "".join(c if c.isprintable() else "." for c in rotulo) if rotulo else ""
        elif marcador == 0xFE:
            texto = bloco.decode("utf-8", "replace").strip("\0 \r\n")
            r["comentarios"].append(texto)
            detalhe = texto[:80]
        elif marcador == 0xDB:
            p, ids = 0, []
            while p < len(bloco):
                precisao, ident = bloco[p] >> 4, bloco[p] & 15
                tam = 128 if precisao else 64
                bruto = bloco[p + 1:p + 1 + tam]
                if len(bruto) < tam:
                    break
                valores = struct.unpack(">64H", bruto) if precisao else tuple(bruto)
                r["tabelas"][ident] = valores
                ids.append(str(ident))
                p += 1 + tam
            detalhe = "tabela(s) " + ", ".join(ids)
        elif marcador in (0xC0, 0xC1, 0xC2, 0xC3) and len(bloco) >= 6:
            altura, largura = struct.unpack(">HH", bloco[1:5])
            r["sof"] = {"largura": largura, "altura": altura, "bits": bloco[0], "componentes": bloco[5],
                        "progressivo": marcador == 0xC2}
            detalhe = f"{largura}×{altura} px, {bloco[5]} componente(s), {bloco[0]} bits"
        elif marcador == 0xDA:
            r["varreduras"] += 1
        if len(r["marcadores"]) < 300:
            r["marcadores"].append((i, f"FF{marcador:02X}", _nome_marcador(marcador), comp, detalhe))
        i += 2 + comp
        if marcador == 0xDA:  # depois do cabeçalho da varredura vêm os dados comprimidos
            achado = _PROXIMO_MARCADOR.search(dados, i)
            if not achado:
                r["truncado"] = True
                break
            r["marcadores"].append((i, "—", "dados comprimidos da imagem", achado.start() - i, ""))
            i = achado.start()
    return r


def _imagem_embutida(nome, dados, mime):
    return {"nome": nome, "mime": mime, "base64": base64.b64encode(dados).decode("ascii"),
            "campos": {"Tamanho": tamanho_legivel(len(dados))}}


def _sobra(laudo, secao, dados, inicio, depois_de, benigno=None):
    """Registra bytes que ficam depois do fim lógico da imagem."""
    sobra = dados[inicio:]
    if not sobra.strip(b"\x00\r\n\t "):
        return
    parece = assinatura_provavel(sobra)
    secao.campos({
        "Posição": f"byte {milhar(inicio)}", "Tamanho": f"{tamanho_legivel(len(sobra))} ({milhar(len(sobra))} bytes)",
        "Parece ser": parece, "SHA-256 do trecho": hashlib.sha256(sobra).hexdigest(),
    }, titulo=f"Dados depois do {depois_de}")
    secao.texto(hexdump(sobra), titulo="Primeiros bytes do trecho")
    if benigno:
        laudo.alerta("info", f"Há {tamanho_legivel(len(sobra))} depois do {depois_de}", benigno)
    else:
        laudo.alerta(
            "alerta", f"Há {tamanho_legivel(len(sobra))} de dados escondidos depois do {depois_de}",
            f"Os visualizadores de imagem ignoram tudo o que vem depois do {depois_de}, por isso esse espaço é usado "
            f"para ocultar arquivos ou mensagens. O trecho parece ser: {parece}. Alguns aparelhos e programas também "
            "anexam dados próprios ali; examine o trecho antes de concluir.")


def _alertas_exif(laudo, campos, extra, largura, altura):
    software = str(campos.get("Software", ""))
    if any(e in software.lower() for e in EDITORES):
        laudo.alerta("atencao", f"O EXIF registra um programa de edição: {software}",
                     "A imagem passou por um editor depois de capturada. Isso mostra que foi regravada por esse "
                     "programa, mas não diz o que foi alterado (pode ter sido só um corte ou ajuste de cor).")
    original, modificacao = campos.get("Data da foto (original)"), campos.get("Data de modificação")
    if original and modificacao and original != modificacao:
        laudo.alerta("info", "A data de modificação do EXIF difere da data da foto",
                     f"Foto: {original}; modificação: {modificacao}. Indica que o arquivo foi regravado depois da "
                     "captura. Lembre que o EXIF pode ser editado à mão.")
    tags = extra.get("tags", {})
    lx, ax = tags.get(0xA002), tags.get(0xA003)
    if isinstance(lx, int) and isinstance(ax, int) and largura and {lx, ax} != {largura, altura}:
        laudo.alerta("atencao", "As dimensões gravadas no EXIF não batem com as da imagem",
                     f"O EXIF diz {lx}×{ax} px e a imagem tem {largura}×{altura} px: ela foi redimensionada ou "
                     "recortada depois da captura por um programa que não atualizou o EXIF.")


def _secao_exif(laudo, bloco_tiff, largura, altura):
    try:
        campos, extra = ler_exif(bloco_tiff)
    except (struct.error, IndexError, ValueError, ZeroDivisionError):
        campos, extra = {}, {}
        laudo.alerta("atencao", "O bloco EXIF está malformado",
                     "Não foi possível ler as tabelas do EXIF. Pode ser corrupção ou edição manual do arquivo.")
    s = laudo.secao("EXIF (dados da câmera)")
    if campos:
        s.campos(campos)
    else:
        s.observacao("O bloco EXIF existe, mas não traz câmera, datas nem GPS.")
    if extra.get("gps"):
        laudo.alerta("info", "A imagem tem coordenadas de GPS",
                     f"Local registrado: {campos['GPS']}. Mostra onde o aparelho diz ter feito a foto.")
    mini = extra.get("miniatura")
    if mini and mini[:3] == b"\xff\xd8\xff":
        item = _imagem_embutida("Miniatura do EXIF", mini, "image/jpeg")
        sof = analisar_jpeg(mini)["sof"]
        if sof:
            item["campos"]["Dimensões"] = f"{sof['largura']} × {sof['altura']} px"
            if largura and altura and sof["altura"]:
                principal, pequena = largura / altura, sof["largura"] / sof["altura"]
                if abs(principal - pequena) / principal > 0.05 and abs(principal - 1 / pequena) / principal > 0.05:
                    laudo.alerta("atencao", "A miniatura do EXIF tem proporção diferente da imagem",
                                 "A miniatura é gravada pela câmera na captura. Proporção diferente indica que a "
                                 "imagem principal foi recortada depois e a miniatura antiga ficou. Compare as duas.")
        s.imagens([item], titulo="Miniatura embutida")
        s.observacao("A miniatura é gravada no momento da captura. Se ela mostrar algo diferente da imagem "
                     "principal, a imagem foi editada depois.")
    _alertas_exif(laudo, campos, extra, largura, altura)
    return campos


def periciar_jpeg(dados, laudo):
    r = analisar_jpeg(dados)
    sof = r["sof"] or {}
    largura, altura = sof.get("largura"), sof.get("altura")
    geral = laudo.secao("Imagem JPEG")
    campos = {}
    if sof:
        campos["Dimensões"] = f"{largura} × {altura} px"
        campos["Megapixels"] = f"{largura * altura / 1e6:.2f}".replace(".", ",")
        campos["Codificação"] = ("progressiva" if sof["progressivo"] else "baseline (sequencial)") + \
            f", {sof['componentes']} componente(s), {sof['bits']} bits"
    if 0 in r["tabelas"]:
        campos["Qualidade estimada"] = f"≈ {estimar_qualidade(r['tabelas'][0])}% (pela tabela de quantização)"
        assinatura = hashlib.md5(repr(sorted(r["tabelas"].items())).encode()).hexdigest()[:16]
        campos["Assinatura das tabelas de quantização"] = assinatura
    campos["Segmentos de aplicativo"] = ", ".join(dict.fromkeys(
        m[4].split(",")[0].split(" (")[0] for m in r["marcadores"] if m[1].startswith("FFE") and m[4])) or None
    geral.campos(campos)
    if 0 in r["tabelas"]:
        geral.observacao("A qualidade é uma estimativa: câmeras e o Photoshop usam tabelas próprias. A assinatura "
                         "das tabelas serve para comparar arquivos: imagens salvas pelo mesmo aparelho ou programa, "
                         "na mesma qualidade, costumam ter a mesma assinatura.")
    if r["comentarios"]:
        geral.texto("\n\n".join(r["comentarios"]), titulo="Comentários gravados no arquivo (COM)")

    laudo.secao("Marcadores do JPEG", aberta=False).tabela(
        ["Offset", "Marcador", "Significado", "Tamanho", "Detalhe"],
        [(milhar(o), cod, nome, milhar(t) if t != "" else "", det) for o, cod, nome, t, det in r["marcadores"]],
        nota="Cada segmento começa com o byte FF seguido do identificador; o tamanho inclui os 2 bytes do próprio campo.")

    exif = {}
    if r["exif"] is not None:
        exif = _secao_exif(laudo, r["exif"], largura, altura)
    else:
        laudo.alerta("info", "A imagem não tem EXIF",
                     "Sem dados de câmera, data ou GPS. É o normal em capturas de tela e em imagens que passaram por "
                     "WhatsApp, redes sociais ou conversores, que apagam o EXIF. Sozinho, não indica adulteração.")
    if r["xmp"]:
        xmp = ler_xmp(r["xmp"])
        laudo.secao("XMP (metadados Adobe)").campos(xmp)
        ferramenta = xmp.get("Ferramenta de criação (XMP)", "") + xmp.get("Histórico de edição (XMP)", "")
        if any(e in ferramenta.lower() for e in EDITORES) and "Software" not in exif:
            laudo.alerta("atencao", "O XMP registra um programa de edição",
                         f"{ferramenta}. A imagem foi regravada por esse programa.")
    if r.get("photoshop") and not any(a["titulo"].startswith(("O EXIF registra", "O XMP registra")) for a in laudo.alertas):
        laudo.alerta("info", "O arquivo tem um bloco de recursos do Photoshop (APP13)",
                     "Esse bloco é gravado por programas da Adobe e também por alguns outros que seguem o padrão IPTC.")

    estrutura = laudo.secao("Dados fora da imagem")
    if r.get("quebrado") is not None:
        laudo.alerta("atencao", "A sequência de marcadores do JPEG está quebrada",
                     f"No byte {milhar(r['quebrado'])} deveria começar um marcador (FF) e não começa. O arquivo "
                     "está corrompido ou foi alterado à mão.")
    if r["fim"] is None:
        laudo.alerta("atencao", "O JPEG não tem o marcador de fim (FFD9)",
                     "O arquivo está truncado ou incompleto.")
    else:
        benigno = None
        if r.get("mpf"):
            benigno = ("O arquivo declara mais de uma imagem (MPF), como fazem celulares em fotos com profundidade, "
                       "HDR ou modo retrato: as imagens extras ficam depois do fim da principal. É o esperado, mas o "
                       "trecho está descrito abaixo para conferência.")
        _sobra(laudo, estrutura, dados, r["fim"], "fim do JPEG (FFD9)", benigno)
    return {"largura": largura, "altura": altura}


# ---------- PNG ----------

CHUNKS = {
    "IHDR": "cabeçalho: dimensões e tipo de cor", "PLTE": "paleta de cores", "IDAT": "pixels comprimidos",
    "IEND": "fim da imagem", "tEXt": "texto", "zTXt": "texto comprimido", "iTXt": "texto internacional (UTF-8)",
    "pHYs": "resolução física", "tIME": "data da última modificação", "tRNS": "transparência",
    "gAMA": "gama", "cHRM": "cromaticidade", "sRGB": "espaço de cor sRGB", "iCCP": "perfil de cor ICC",
    "bKGD": "cor de fundo", "sBIT": "bits significativos", "hIST": "histograma", "sPLT": "paleta sugerida",
    "eXIf": "EXIF", "acTL": "animação (APNG)", "fcTL": "quadro de animação", "fdAT": "dados de quadro",
    "cICP": "espaço de cor (vídeo)", "iDOT": "dado da Apple (capturas de tela)", "caBX": "credenciais de conteúdo (C2PA)",
}
TIPOS_COR = {0: "escala de cinza", 2: "RGB", 3: "paleta (indexada)", 4: "cinza com transparência (alfa)",
             6: "RGB com transparência (alfa)"}


def periciar_png(dados, laudo):
    linhas, textos, campos = [], [], {}
    exif = None
    i, n, fim, visto_ihdr, crc_ruins, desconhecidos = 8, len(dados), None, False, [], []
    idat = None  # [offset, quantidade, bytes]

    def fechar_idat():
        nonlocal idat
        if idat:
            linhas.append((milhar(idat[0]), "IDAT", f"{milhar(idat[2])} em {idat[1]} chunk(s)", "",
                           CHUNKS["IDAT"]))
            idat = None

    posicao = 0
    while i + 12 <= n:
        (tam,) = struct.unpack(">I", dados[i:i + 4])
        tipo_b = dados[i + 4:i + 8]
        if i + 12 + tam > n or not all(65 <= b <= 90 or 97 <= b <= 122 for b in tipo_b):
            laudo.alerta("atencao", "A sequência de chunks do PNG está quebrada",
                         f"No byte {milhar(i)} deveria começar um chunk válido. O arquivo está truncado, "
                         "corrompido ou foi alterado à mão.")
            break
        tipo = tipo_b.decode("ascii")
        conteudo = dados[i + 8:i + 8 + tam]
        (crc,) = struct.unpack(">I", dados[i + 8 + tam:i + 12 + tam])
        crc_ok = zlib.crc32(tipo_b + conteudo) == crc
        if not crc_ok:
            crc_ruins.append(f"{tipo} no byte {milhar(i)}")
        if posicao == 0 and tipo != "IHDR":
            laudo.alerta("atencao", "O primeiro chunk do PNG não é o IHDR",
                         "Todo PNG válido começa pelo IHDR. A estrutura foi alterada.")
        posicao += 1
        detalhe = CHUNKS.get(tipo, "")
        if tipo == "IDAT":
            if idat:
                idat[1] += 1
                idat[2] += tam
            else:
                idat = [i, 1, tam]
        else:
            fechar_idat()
        if tipo == "IHDR" and tam >= 13:
            visto_ihdr = True
            largura, altura, bits, cor, _c, _f, entrelacado = struct.unpack(">IIBBBBB", conteudo[:13])
            campos["Dimensões"] = f"{largura} × {altura} px"
            campos["Megapixels"] = f"{largura * altura / 1e6:.2f}".replace(".", ",")
            campos["Cor"] = f"{TIPOS_COR.get(cor, f'tipo {cor}')}, {bits} bits por canal"
            campos["Entrelaçado"] = "sim (Adam7)" if entrelacado else "não"
            campos["_dim"] = (largura, altura)
        elif tipo == "tEXt":
            chave, _, valor = conteudo.partition(b"\0")
            textos.append((tipo, chave.decode("latin-1"), valor.decode("latin-1")))
        elif tipo == "zTXt":
            chave, _, resto = conteudo.partition(b"\0")
            try:
                valor = zlib.decompressobj().decompress(resto[1:], 1 << 20).decode("latin-1")
            except zlib.error:
                valor = "(não foi possível descomprimir)"
            textos.append((tipo, chave.decode("latin-1"), valor))
        elif tipo == "iTXt":
            chave, _, resto = conteudo.partition(b"\0")
            comprimido = resto[:1] == b"\x01"
            _idioma, _, resto2 = resto[2:].partition(b"\0")
            _traduzida, _, valor_b = resto2.partition(b"\0")
            if comprimido:
                try:
                    valor_b = zlib.decompressobj().decompress(valor_b, 1 << 20)
                except zlib.error:
                    valor_b = b"(nao foi possivel descomprimir)"
            textos.append((tipo, chave.decode("latin-1"), valor_b.decode("utf-8", "replace")))
        elif tipo == "pHYs" and tam >= 9:
            px, py, unidade = struct.unpack(">IIB", conteudo[:9])
            if unidade == 1:
                campos["Resolução"] = f"{round(px * 0.0254)} × {round(py * 0.0254)} DPI"
            else:
                campos["Proporção do pixel"] = f"{px}:{py}"
        elif tipo == "tIME" and tam >= 7:
            ano, mes, dia, h, mi, se = struct.unpack(">HBBBBB", conteudo[:7])
            campos["Última modificação (tIME, UTC)"] = f"{dia:02d}/{mes:02d}/{ano} {h:02d}:{mi:02d}:{se:02d}"
        elif tipo == "eXIf":
            exif = conteudo
        elif tipo == "acTL":
            campos["Animação"] = "sim (APNG)"
        if tipo not in CHUNKS:
            desconhecidos.append(tipo)
            detalhe = "chunk fora do padrão" + (" (privado)" if tipo[1].islower() else "")
        if tipo != "IDAT":
            linhas.append((milhar(i), tipo, milhar(tam), "ok" if crc_ok else "INVÁLIDO", detalhe))
        i += 12 + tam
        if tipo == "IEND":
            fim = i
            break
    fechar_idat()

    dim = campos.pop("_dim", (None, None))
    laudo.secao("Imagem PNG").campos(campos)
    laudo.secao("Chunks do PNG").tabela(
        ["Offset", "Tipo", "Tamanho (bytes)", "CRC", "Significado"], linhas,
        nota="Cada chunk tem tamanho (4 bytes), tipo (4), dados e CRC (4). O CRC foi recalculado e conferido.")
    if textos:
        s = laudo.secao("Textos gravados no PNG (tEXt, zTXt, iTXt)")
        s.tabela(["Chunk", "Chave", "Texto"], [(t, c, v[:300] + ("…" if len(v) > 300 else "")) for t, c, v in textos])
        for t, c, v in textos:
            if len(v) > 300:
                s.texto(v, titulo=f"{c} ({t}) completo")
            if c == "XML:com.adobe.xmp":
                s.campos(ler_xmp(v.encode("utf-8")), titulo="XMP")
        programa = next((v for _t, c, v in textos if c.lower() == "software"), "")
        if any(e in programa.lower() for e in EDITORES):
            laudo.alerta("atencao", f"O PNG registra um programa de edição: {programa}",
                         "A imagem foi gravada por esse programa. Não diz o que foi alterado.")
        laudo.alerta("info", f"O PNG tem {len(textos)} texto(s) embutido(s)",
                     "Chunks de texto guardam programa, autor, comentários e, às vezes, informação que não aparece "
                     "na imagem. Veja a seção de textos.")
    if exif is not None:
        _secao_exif(laudo, exif, *dim)
    if crc_ruins:
        laudo.alerta("atencao", f"{len(crc_ruins)} chunk(s) com CRC inválido",
                     "O CRC é a soma de verificação de cada chunk. CRC errado indica conteúdo alterado depois de "
                     "gravado ou arquivo corrompido: " + "; ".join(crc_ruins[:10]) + ".")
    if desconhecidos:
        laudo.alerta("atencao", "Há chunks fora do padrão PNG: " + ", ".join(dict.fromkeys(desconhecidos)),
                     "Chunks privados são ignorados pelos visualizadores e podem carregar dados arbitrários. "
                     "Alguns programas gravam os seus; confira o conteúdo antes de concluir.")
    if not visto_ihdr:
        laudo.alerta("atencao", "O PNG não tem o chunk IHDR", "Sem o cabeçalho, a imagem não pode ser decodificada.")
    estrutura = laudo.secao("Dados fora da imagem")
    if fim is None:
        laudo.alerta("atencao", "O PNG não tem o chunk IEND", "O arquivo está truncado ou incompleto.")
    else:
        _sobra(laudo, estrutura, dados, fim, "IEND")
    return {"largura": dim[0], "altura": dim[1]}


# ---------- Entrada ----------

def periciar(dados, formato, laudo):
    """Preenche o laudo de uma imagem. Devolve dados auxiliares para a interface."""
    if formato == "JPEG":
        return periciar_jpeg(dados, laudo)
    if formato == "PNG":
        return periciar_png(dados, laudo)
    laudo.secao(f"Imagem {formato}").observacao(
        f"Para {formato} a perícia mostra só a identificação e os hashes do arquivo. A análise de estrutura "
        "cobre JPEG e PNG.")
    return {}


def resumo(dados, formato):
    """Campos curtos de uma imagem embutida em outro arquivo (DOCX, XLSX)."""
    campos = {}
    if formato == "JPEG":
        r = analisar_jpeg(dados)
        if r["sof"]:
            campos["Dimensões"] = f"{r['sof']['largura']} × {r['sof']['altura']} px"
        if r["exif"] is not None:
            try:
                exif, _extra = ler_exif(r["exif"])
            except (struct.error, IndexError, ValueError, ZeroDivisionError):
                exif = {}
            for chave in ("Fabricante", "Modelo", "Software", "Data da foto (original)", "GPS"):
                if chave in exif:
                    campos[chave] = exif[chave]
        else:
            campos["EXIF"] = "ausente"
    elif formato == "PNG" and len(dados) >= 24:
        largura, altura = struct.unpack(">II", dados[16:24])
        campos["Dimensões"] = f"{largura} × {altura} px"
    return campos
