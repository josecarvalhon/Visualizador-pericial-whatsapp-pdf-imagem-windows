"""Exame dos bytes colados depois do fim lógico de um arquivo (JPEG, PNG, PDF ou pacote ZIP).

Além de descrever o trecho, abre o que ele contém: lista e extrai as entradas de um ZIP, mostra
imagens e textos embutidos e reconhece o trailer que os celulares Samsung gravam nas fotos (SEF).
Tudo em memória; nada é gravado nem executado.
"""
import base64
import hashlib
import io
import struct
import zipfile
from datetime import datetime, timedelta, timezone

from metadados import formato_real, milhar, tamanho_legivel
from pericia_comum import ASSINATURAS, assinatura_provavel, hexdump

LIMITE_DOWNLOAD = 24 * 1024 * 1024    # maior trecho devolvido inteiro ao navegador para download
LIMITE_ENTRADA = 16 * 1024 * 1024     # maior entrada de ZIP extraída
LIMITE_EXTRAIDO = 40 * 1024 * 1024    # soma das entradas extraídas
MAX_ENTRADAS = 60                     # entradas de ZIP abertas (as demais ficam só listadas)
LIMITE_TEXTO = 20000                  # entradas de texto mostradas por inteiro até este tamanho

MIMES = {"JPEG": "image/jpeg", "PNG": "image/png", "GIF": "image/gif", "BMP": "image/bmp", "WebP": "image/webp",
         "PDF": "application/pdf", "ZIP": "application/zip", "OLE": "application/vnd.ms-office",
         "TIFF": "image/tiff", "HEIC": "image/heic", "AVIF": "image/avif"}
IMAGENS = ("JPEG", "PNG", "GIF", "BMP", "WebP")
CARTOES = {"PDF": "pdf", "ZIP": "office", "OLE": "office"}
METODOS_ZIP = {0: "sem compressão", 8: "deflate", 9: "deflate64", 12: "bzip2", 14: "LZMA", 93: "zstd",
               95: "xz", 98: "PPMd", 99: "AES (cifrada)"}

# Blocos do trailer Samsung (SEF) com nome conhecido
NOMES_SEF = {
    "Image_UTC_Data": "Data e hora da captura (relógio do aparelho)",
    "MCC_Data": "Código do país da operadora (MCC)",
    "DualShot_1": "Segunda imagem (modo retrato/zoom)", "DualShot_2": "Segunda imagem (modo retrato/zoom)",
    "DualShot_DepthMap_1": "Mapa de profundidade (modo retrato)", "DualShot_Extra_Info": "Dados do modo retrato",
    "SoundShot_000": "Áudio gravado com a foto", "Single_Relighting_Bokeh_Info": "Dados do efeito de desfoque",
    "Burst_Shot_Info": "Sequência de disparos (rajada)", "Camera_Capture_Mode_Info": "Modo de captura",
    "Camera_Sticker_Info": "Adesivos aplicados pela câmera", "Front_Cam_Selfie_Info": "Selfie (câmera frontal)",
    "Panorama_Shot_Info": "Panorâmica", "Motion_Panorama_Info": "Panorâmica em movimento",
    "Live_Focus_Photo": "Foto com foco dinâmico", "SmartAlbum": "Álbum inteligente",
    "Image_Quality_Info": "Qualidade da imagem", "Single_Take_Info": "Captura única (Single Take)",
    "Original_Path_Hash_Key": "Hash do caminho original", "PhotoEditor_Re_Edit_Data": "Dados de reedição do editor Samsung",
    "Document_Scan_Info": "Digitalização de documento", "Watermark_Info": "Marca d'água",
    "MotionPhoto_Data": "Vídeo do Motion Photo", "Embedded_Video": "Vídeo embutido",
}
PAISES_MCC = {
    724: "Brasil", 722: "Argentina", 748: "Uruguai", 744: "Paraguai", 730: "Chile", 736: "Bolívia", 716: "Peru",
    732: "Colômbia", 734: "Venezuela", 740: "Equador", 738: "Guiana", 746: "Suriname", 742: "Guiana Francesa",
    334: "México", 302: "Canadá", 310: "Estados Unidos", 311: "Estados Unidos", 312: "Estados Unidos",
    313: "Estados Unidos", 314: "Estados Unidos", 315: "Estados Unidos", 316: "Estados Unidos",
    268: "Portugal", 214: "Espanha", 208: "França", 222: "Itália", 262: "Alemanha", 234: "Reino Unido",
    235: "Reino Unido", 272: "Irlanda", 204: "Países Baixos", 206: "Bélgica", 228: "Suíça", 232: "Áustria",
    460: "China", 461: "China", 440: "Japão", 441: "Japão", 450: "Coreia do Sul", 404: "Índia", 405: "Índia",
    505: "Austrália", 655: "África do Sul", 621: "Nigéria", 630: "República Democrática do Congo",
    642: "Burundi", 634: "Sudão", 602: "Egito", 425: "Israel", 424: "Emirados Árabes Unidos", 286: "Turquia",
    250: "Rússia", 255: "Ucrânia", 260: "Polônia", 230: "Tchéquia", 240: "Suécia", 242: "Noruega",
    238: "Dinamarca", 244: "Finlândia", 515: "Filipinas", 510: "Indonésia", 520: "Tailândia", 452: "Vietnã",
    502: "Malásia", 525: "Singapura", 466: "Taiwan", 454: "Hong Kong", 410: "Paquistão", 470: "Bangladesh",
    0: "sem cartão SIM ou não informado",
}
BRASILIA = timezone(timedelta(hours=-3))


def _item_arquivo(nome, conteudo, formato=None):
    """Item para a seção de arquivos/imagens: prévia (se imagem), download e botão de periciar."""
    formato = formato or formato_real(conteudo)
    texto = formato == "desconhecido" and _e_texto(conteudo)
    campos = {"Tamanho": f"{tamanho_legivel(len(conteudo))} ({milhar(len(conteudo))} bytes)",
              "Formato real": "texto" if texto else formato, "SHA-256": hashlib.sha256(conteudo).hexdigest()}
    if formato in ("JPEG", "PNG"):
        import pericia_imagem  # importação tardia: pericia_imagem usa este módulo
        campos.update(pericia_imagem.resumo(conteudo, formato))
    item = {"nome": nome, "arquivo": nome.rsplit("/", 1)[-1] or "arquivo", "campos": campos,
            "mime": "text/plain" if texto else MIMES.get(formato, "application/octet-stream"),
            "base64": base64.b64encode(conteudo).decode("ascii"), "periciavel": not texto,
            "cartao": "imagem" if formato in IMAGENS else CARTOES.get(formato)}
    if formato not in IMAGENS:
        item["sem_previa"] = True
    return item


def _extensao(formato):
    return {"JPEG": "jpg", "PNG": "png", "GIF": "gif", "BMP": "bmp", "WebP": "webp", "PDF": "pdf", "ZIP": "zip",
            "OLE": "doc", "TIFF": "tif"}.get(formato, "bin")


def _e_texto(conteudo):
    amostra = conteudo[:4096]
    return bool(amostra) and sum(32 <= b < 127 or b in (9, 10, 13) or b >= 128 for b in amostra) / len(amostra) > 0.95 \
        and b"\x00" not in amostra


# ---------- ZIP embutido ----------

def abrir_zip(secao, trecho, rotulo="ZIP escondido"):
    """Lista as entradas do ZIP e extrai o que couber. Devolve (quantidade, nomes abertos) ou None."""
    try:
        z = zipfile.ZipFile(io.BytesIO(trecho))
        entradas = [i for i in z.infolist() if not i.is_dir()]
    except (zipfile.BadZipFile, OSError, ValueError, OverflowError, struct.error):
        return None
    linhas, imagens, arquivos, textos, total, abertos = [], [], [], [], 0, []
    for k, info in enumerate(entradas):
        cifrada = bool(info.flag_bits & 1)
        metodo = METODOS_ZIP.get(info.compress_type, f"método {info.compress_type}")
        data = "%02d/%02d/%04d %02d:%02d:%02d" % (info.date_time[2], info.date_time[1], info.date_time[0], *info.date_time[3:])
        conteudo, situacao = None, ""
        if cifrada:
            situacao = "cifrada: só com a senha"
        elif k >= MAX_ENTRADAS:
            situacao = "não aberta (limite de entradas)"
        elif info.file_size > LIMITE_ENTRADA or total + info.file_size > LIMITE_EXTRAIDO:
            situacao = "não aberta (limite de tamanho)"
        else:
            try:
                with z.open(info) as f:
                    conteudo = f.read(LIMITE_ENTRADA + 1)
                if len(conteudo) > LIMITE_ENTRADA:
                    conteudo, situacao = None, "não aberta (limite de tamanho)"
            except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError, zipfile.LargeZipFile):
                situacao = "não foi possível descomprimir"
        if conteudo is not None:
            total += len(conteudo)
            formato = formato_real(conteudo)
            abertos.append(info.filename)
            if formato in IMAGENS:
                imagens.append(_item_arquivo(info.filename, conteudo, formato))
                situacao = f"imagem {formato}: veja abaixo"
            elif formato != "desconhecido":
                arquivos.append(_item_arquivo(info.filename, conteudo, formato))
                situacao = f"{formato}: veja abaixo"
            elif _e_texto(conteudo):
                textos.append((info.filename, conteudo.decode("utf-8", "replace")))
                arquivos.append(_item_arquivo(info.filename, conteudo, formato))
                situacao = "texto: transcrito abaixo"
            elif not conteudo:
                situacao = "vazia"
            else:
                arquivos.append(_item_arquivo(info.filename, conteudo, formato))
                situacao = "dados binários: veja abaixo"
        linhas.append((info.filename, milhar(info.file_size), milhar(info.compress_size), metodo, data, situacao))
    secao.tabela(["Entrada", "Tamanho", "Comprimido", "Compressão", "Data no ZIP", "Situação"], linhas,
                 titulo=f"Conteúdo do {rotulo} ({len(entradas)} entrada(s))",
                 nota="As entradas foram abertas em memória, sem gravar nada em disco. A data é a que o compactador "
                      "registrou e vale como indício, não como prova.")
    for nome, texto in textos:
        secao.texto(texto, titulo=f"Texto de {nome}", limite=LIMITE_TEXTO)
    if imagens:
        secao.imagens(imagens, titulo=f"Imagens dentro do {rotulo}")
    if arquivos:
        secao.arquivos(arquivos, titulo=f"Arquivos dentro do {rotulo}, para baixar")
    comentario = z.comment.decode("utf-8", "replace").strip() if z.comment else ""
    if comentario:
        secao.texto(comentario, titulo=f"Comentário do {rotulo}")
    return len(entradas), abertos


# ---------- Trailer da Samsung (SEF) ----------

def ler_sef(trecho):
    """Blocos do trailer Samsung: [(nome, dados)] ou None se o trecho não for um trailer SEF válido.

    Estrutura (do fim para o início): 'SEFT', 4 bytes com o tamanho do diretório, e o diretório, que começa
    com 'SEFH', versão e contagem, seguido de entradas (tipo, deslocamento para trás, tamanho). Cada bloco
    apontado tem tipo, tamanho do nome, nome e dados.
    """
    if len(trecho) < 20 or trecho[-4:] != b"SEFT":
        return None
    (tam_dir,) = struct.unpack("<I", trecho[-8:-4])
    inicio_dir = len(trecho) - 8 - tam_dir
    if inicio_dir < 0 or trecho[inicio_dir:inicio_dir + 4] != b"SEFH" or tam_dir < 12:
        return None
    (quantidade,) = struct.unpack("<I", trecho[inicio_dir + 8:inicio_dir + 12])
    if quantidade > 200 or 12 + 12 * quantidade > tam_dir:
        return None
    blocos = []
    for k in range(quantidade):
        p = inicio_dir + 12 + 12 * k
        _tipo, recuo, tamanho = struct.unpack("<III", trecho[p:p + 12])
        ini = inicio_dir - recuo
        if ini < 0 or ini + tamanho > inicio_dir or tamanho < 8:
            return None
        bloco = trecho[ini:ini + tamanho]
        (tam_nome,) = struct.unpack("<I", bloco[4:8])
        if 8 + tam_nome > len(bloco):
            return None
        nome = bloco[8:8 + tam_nome].decode("latin-1")
        blocos.append((nome, bloco[8 + tam_nome:]))
    return blocos


def _secao_sef(secao, blocos):
    """Campos legíveis do trailer Samsung; devolve (campos, imagens embutidas)."""
    campos, imagens = {}, []
    for nome, dados in blocos:
        rotulo = NOMES_SEF.get(nome, nome)
        texto = dados.decode("utf-8", "replace").strip("\0 \r\n\t")
        if nome == "Image_UTC_Data" and texto.isdigit():
            momento = datetime.fromtimestamp(int(texto) / 1000, tz=timezone.utc)
            campos[rotulo] = (f"{momento.astimezone(BRASILIA):%d/%m/%Y %H:%M:%S} (horário de Brasília) = "
                              f"{momento:%d/%m/%Y %H:%M:%S} UTC; valor gravado: {texto} ms desde 1970")
        elif nome == "MCC_Data" and texto.isdigit():
            codigo = int(texto)
            campos[rotulo] = f"{codigo} ({PAISES_MCC.get(codigo, 'país não identificado')})"
        elif dados[:3] == b"\xff\xd8\xff":
            imagens.append(_item_arquivo(f"{nome}.jpg", dados, "JPEG"))
            campos[rotulo] = f"imagem JPEG de {tamanho_legivel(len(dados))} (veja abaixo)"
        elif _e_texto(dados) and len(texto) <= 300:
            campos[rotulo] = texto or "(vazio)"
        else:
            campos[rotulo] = f"{tamanho_legivel(len(dados))} de dados binários ({assinatura_provavel(dados)})"
    secao.campos(campos, titulo="Trailer da Samsung (SEF)")
    if imagens:
        secao.imagens(imagens, titulo="Imagens guardadas no trailer da Samsung")
    secao.observacao("Celulares Samsung gravam depois do fim do JPEG um bloco próprio com a data da captura pelo "
                     "relógio do aparelho, o país da operadora e, conforme o modo, uma segunda imagem ou áudio. A "
                     "Galeria da Samsung lê esse bloco; os demais programas o ignoram. É o esperado nessas fotos.")
    return campos, imagens


# ---------- Entrada ----------

def examinar_trecho(laudo, secao, dados, inicio, depois_de, quem_ignora="Os visualizadores de imagem ignoram", benigno=None):
    """Descreve, oferece para download e abre os bytes de `dados` a partir de `inicio`.

    `depois_de` completa a frase ("fim do JPEG (FFD9)", "último %%EOF"); `quem_ignora` é o sujeito com o verbo
    ("O leitor de PDF ignora"); `benigno` é a explicação quando o trecho já é esperado (por exemplo, MPF) e
    rebaixa o alerta para informação.
    """
    trecho = dados[inicio:]
    if not trecho.strip(b"\x00\r\n\t "):
        return None
    parece = assinatura_provavel(trecho)
    secao.campos({
        "Posição": f"byte {milhar(inicio)}", "Tamanho": f"{tamanho_legivel(len(trecho))} ({milhar(len(trecho))} bytes)",
        "Parece ser": parece, "SHA-256 do trecho": hashlib.sha256(trecho).hexdigest(),
    }, titulo=f"Dados depois do {depois_de}")
    secao.texto(hexdump(trecho), titulo="Primeiros bytes do trecho")

    # Onde começa de fato o conteúdo: no início do trecho (descontado preenchimento) ou numa assinatura adiante
    deslocamento = len(trecho) - len(trecho.lstrip(b"\x00\r\n\t "))
    formato = formato_real(trecho[deslocamento:])
    if formato == "desconhecido":
        deslocamento = 0
        for marca, _nome in ASSINATURAS[:8]:
            p = trecho[:65536].find(marca)
            if p > 0:
                deslocamento, formato = p, formato_real(trecho[p:])
                break
    conteudo = trecho[deslocamento:]
    if deslocamento:
        secao.observacao(f"Os primeiros {milhar(deslocamento)} bytes do trecho não têm assinatura; o conteúdo "
                         f"reconhecido ({formato}) começa no byte {milhar(inicio + deslocamento)} do arquivo.")

    sef = ler_sef(trecho)
    achados = []
    if sef is not None:
        _secao_sef(secao, sef)
        achados.append("trailer da Samsung")
        if benigno is None:
            benigno = ("É o trailer que os celulares Samsung gravam nas fotos (SEF), com data da captura e país da "
                       "operadora; está decodificado na seção de dados fora da imagem. Não é dado escondido por quem "
                       "editou o arquivo, mas confira se a data combina com o EXIF.")
    elif formato == "ZIP":
        resultado = abrir_zip(secao, conteudo)
        if resultado:
            quantidade, abertos = resultado
            achados.append(f"ZIP com {quantidade} entrada(s)" + (": " + ", ".join(abertos[:6]) + ("…" if len(abertos) > 6 else "") if abertos else ""))
        else:
            secao.observacao("O trecho começa como um ZIP, mas o diretório do pacote não pôde ser lido: está "
                             "truncado, corrompido ou é só uma assinatura solta. Baixe o trecho para examinar.")
    elif formato in IMAGENS:
        secao.imagens([_item_arquivo(f"imagem-escondida.{_extensao(formato)}", conteudo, formato)],
                      titulo="Imagem escondida no trecho")
        achados.append(f"imagem {formato}")
    elif formato not in ("desconhecido",):
        secao.arquivos([_item_arquivo(f"arquivo-escondido.{_extensao(formato)}", conteudo, formato)],
                       titulo="Arquivo escondido no trecho")
        achados.append(formato)
    elif _e_texto(trecho) and len(trecho) > 256:
        secao.texto(trecho.decode("utf-8", "replace"), titulo="Texto completo do trecho", limite=LIMITE_TEXTO)

    if len(trecho) <= LIMITE_DOWNLOAD:
        secao.arquivos([{
            "nome": "Trecho completo, do byte " + milhar(inicio) + " ao fim do arquivo",
            "arquivo": f"trecho-byte-{inicio}.{_extensao(formato) if deslocamento == 0 else 'bin'}",
            "mime": "application/octet-stream", "base64": base64.b64encode(trecho).decode("ascii"),
            "periciavel": formato != "desconhecido" and deslocamento == 0, "cartao": CARTOES.get(formato, "imagem" if formato in IMAGENS else None),
            "campos": {"Tamanho": tamanho_legivel(len(trecho))},
        }], titulo="Baixar o trecho")
    else:
        secao.observacao(f"O trecho tem {tamanho_legivel(len(trecho))}, acima do limite para download pelo laudo. "
                         f"Para extraí-lo, copie os bytes a partir da posição {milhar(inicio)} com um editor hexadecimal.")

    if benigno:
        laudo.alerta("info", f"Há {tamanho_legivel(len(trecho))} depois do {depois_de}", benigno)
    else:
        detalhe = (f"{quem_ignora} tudo o que vem depois do {depois_de}, por isso esse espaço é usado para ocultar "
                   f"arquivos ou mensagens. O trecho parece ser: {parece}.")
        if achados:
            detalhe += " Conteúdo aberto na seção de dados fora do arquivo: " + "; ".join(achados) + "."
        else:
            detalhe += " Alguns aparelhos e programas também anexam dados próprios ali; examine o trecho antes de concluir."
        laudo.alerta("alerta", f"Há {tamanho_legivel(len(trecho))} de dados escondidos depois do {depois_de}", detalhe)
    return achados
