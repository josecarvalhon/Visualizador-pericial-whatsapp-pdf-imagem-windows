"""Perícia de DOCX, XLSX e PPTX: o pacote ZIP, os metadados em XML e o que fica escondido.

Nada é extraído para o disco nem aberto por programa externo; os XML são só lidos.
"""
import base64
import hashlib
import io
import re
import struct
import xml.etree.ElementTree as ET
import zipfile

import pericia_imagem
from metadados import formato_real, milhar, tamanho_legivel
from pericia_anexo import abrir_zip, examinar_trecho
from pericia_comum import assinatura_provavel

LIMITE_ENTRADA = 40 * 1024 * 1024     # teto de leitura de cada arquivo interno
LIMITE_IMAGENS = 40 * 1024 * 1024     # teto da soma das imagens devolvidas ao navegador
MIMES = {"JPEG": "image/jpeg", "PNG": "image/png", "GIF": "image/gif", "BMP": "image/bmp", "WebP": "image/webp"}

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

NUCLEO = (("creator", "Autor"), ("lastModifiedBy", "Último editor"), ("created", "Criado em"),
          ("modified", "Modificado em"), ("lastPrinted", "Última impressão"), ("revision", "Número de revisões"),
          ("title", "Título"), ("subject", "Assunto"), ("keywords", "Palavras-chave"), ("description", "Comentários"),
          ("category", "Categoria"), ("contentStatus", "Status"), ("language", "Idioma"), ("version", "Versão"))
APLICATIVO = (("Application", "Aplicativo"), ("AppVersion", "Versão do aplicativo"), ("Company", "Empresa"),
              ("Manager", "Gerente"), ("Template", "Modelo"), ("TotalTime", "Tempo total de edição"),
              ("Pages", "Páginas"), ("Words", "Palavras"), ("Characters", "Caracteres"), ("Paragraphs", "Parágrafos"),
              ("Lines", "Linhas"), ("Slides", "Slides"), ("Notes", "Anotações do apresentador"),
              ("HiddenSlides", "Slides ocultos"), ("DocSecurity", "Proteção (DocSecurity)"),
              ("HyperlinkBase", "Base dos hiperlinks"))


def _local(etiqueta):
    return etiqueta.rsplit("}", 1)[-1]


def _data_iso(texto):
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.\d+)?(Z|[+\-]\d\d:\d\d)?", texto or "")
    if not m:
        return texto
    ano, mes, dia, h, mi, s, fuso = m.groups()
    return f"{dia}/{mes}/{ano} {h}:{mi}:{s}" + (" (UTC)" if fuso == "Z" else f" (UTC{fuso})" if fuso else "")


class Pacote:
    def __init__(self, dados, laudo):
        self.dados, self.laudo = dados, laudo
        self.zip = zipfile.ZipFile(io.BytesIO(dados))
        self.entradas = {i.filename: i for i in self.zip.infolist() if not i.is_dir()}
        self.recusados = []

    def ler(self, nome, limite=LIMITE_ENTRADA):
        info = self.entradas.get(nome)
        if info is None or info.flag_bits & 1:
            return None
        try:
            with self.zip.open(info) as f:
                conteudo = f.read(limite + 1)
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError):
            return None
        return None if len(conteudo) > limite else conteudo

    def xml(self, nome):
        """Árvore XML de uma entrada. Recusa DOCTYPE/ENTITY, que não existem em arquivos do Office."""
        bruto = self.ler(nome)
        if bruto is None:
            return None
        if b"<!DOCTYPE" in bruto[:4096] or b"<!ENTITY" in bruto[:65536]:
            self.recusados.append(nome)
            return None
        try:
            return ET.fromstring(bruto)
        except ET.ParseError:
            return None

    def nomes(self, prefixo, sufixo=""):
        return sorted(n for n in self.entradas if n.startswith(prefixo) and n.endswith(sufixo))


def _texto_de(no, etiqueta_texto):
    return "".join(t.text or "" for t in no.iter(etiqueta_texto))


# ---------- Partes comuns ----------

def _pacote_zip(p, laudo, tipo, listar=True):
    dados = p.dados
    s = laudo.secao("Pacote ZIP", aberta=False)
    datas = {i.date_time for i in p.entradas.values()}
    linhas = [(n, milhar(i.file_size), milhar(i.compress_size), f"{i.CRC:08X}",
               "%02d/%02d/%04d %02d:%02d:%02d" % (i.date_time[2], i.date_time[1], i.date_time[0], *i.date_time[3:]),
               "cifrada" if i.flag_bits & 1 else "")
              for n, i in sorted(p.entradas.items())]
    if listar:
        s.tabela(["Entrada", "Tamanho", "Comprimido", "CRC-32", "Data no ZIP", "Obs."], linhas, limite=800,
                 nota="Um DOCX, XLSX ou PPTX é um ZIP com arquivos XML. Renomear para .zip e extrair mostra o mesmo conteúdo.")
    padrao = (1980, 1, 1, 0, 0, 0)
    if tipo and datas - {padrao}:
        reais = sorted(datas - {padrao})
        laudo.alerta(
            "info", "As entradas do pacote têm datas reais",
            "O Word e o Excel atuais gravam todas as entradas com a data fixa 01/01/1980. Datas reais indicam que o "
            "pacote foi montado por outro programa (LibreOffice, Google Docs, uma biblioteca, um compactador) ou por "
            f"versão diferente do Office. A mais recente é %02d/%02d/%04d %02d:%02d:%02d." % (
                reais[-1][2], reais[-1][1], reais[-1][0], *reais[-1][3:]))
    primeiro = dados.find(b"PK\x03\x04")
    if primeiro > 0:
        laudo.alerta("atencao", f"Há {primeiro} byte(s) antes do início do ZIP",
                     "Dados colocados antes do pacote são ignorados pelo Office. O trecho parece ser: "
                     + assinatura_provavel(dados[:primeiro]) + ".")
    fim = dados.rfind(b"PK\x05\x06")
    if fim >= 0 and fim + 22 <= len(dados):
        (comentario,) = struct.unpack("<H", dados[fim + 20:fim + 22])
        if dados[fim + 22 + comentario:].strip(b"\x00\r\n\t "):
            examinar_trecho(laudo, laudo.secao("Dados fora do pacote"), dados, fim + 22 + comentario,
                            "fim do ZIP (diretório central)", quem_ignora="O Office ignora")
        if comentario:
            texto = dados[fim + 22:fim + 22 + comentario].decode("utf-8", "replace")
            s.texto(texto, titulo="Comentário do arquivo ZIP")
    if any(i.flag_bits & 1 for i in p.entradas.values()):
        laudo.alerta("atencao", "Há entradas cifradas dentro do pacote",
                     "Arquivos do Office não usam a cifra do ZIP; o pacote foi montado ou alterado por outra ferramenta.")


def _metadados(p, laudo):
    s = laudo.secao("Metadados do documento")
    nucleo, aplicativo = {}, {}
    arvore = p.xml("docProps/core.xml")
    if arvore is not None:
        valores = {_local(no.tag): (no.text or "").strip() for no in arvore}
        for chave, rotulo in NUCLEO:
            if valores.get(chave):
                nucleo[rotulo] = _data_iso(valores[chave]) if chave in ("created", "modified", "lastPrinted") else valores[chave]
        nucleo["_bruto"] = valores
    arvore = p.xml("docProps/app.xml")
    if arvore is not None:
        valores = {_local(no.tag): (no.text or "").strip() for no in arvore}
        for chave, rotulo in APLICATIVO:
            if valores.get(chave) and not (chave == "DocSecurity" and valores[chave] == "0"):
                aplicativo[rotulo] = valores[chave]
        minutos = valores.get("TotalTime", "")
        if minutos.isdigit():
            m = int(minutos)
            aplicativo["Tempo total de edição"] = f"{m} min" + (f" ({m // 60} h {m % 60:02d} min)" if m >= 60 else "")
    bruto = nucleo.pop("_bruto", {})
    s.campos(nucleo, titulo="Principais (docProps/core.xml)")
    s.campos(aplicativo, titulo="Do aplicativo (docProps/app.xml)")
    arvore = p.xml("docProps/custom.xml")
    if arvore is not None:
        personalizados = {no.get("name", "?"): "".join(no.itertext()).strip() for no in arvore}
        s.campos(personalizados, titulo="Personalizados (docProps/custom.xml)")
    s.observacao("Estes metadados são texto dentro do pacote: podem ser alterados à mão, apagados por ferramentas "
                 "de limpeza ou reescritos numa conversão. Valem como indício, junto com os demais achados.")

    if "docProps/core.xml" not in p.entradas:
        laudo.alerta("atencao", "O pacote não tem docProps/core.xml",
                     "É onde ficam autor, último editor e datas. Sem ele, os metadados foram removidos ou o arquivo "
                     "foi gerado por programa que não os grava.")
    elif not nucleo.get("Autor") and not nucleo.get("Último editor"):
        laudo.alerta("info", "Autor e último editor estão em branco",
                     "Acontece quando o documento passa pelo \"Inspecionar documento\" do Office ou por outra limpeza "
                     "de metadados, e também em arquivos gerados por sistemas.")
    autor, editor = nucleo.get("Autor"), nucleo.get("Último editor")
    if autor and editor and autor != editor:
        laudo.alerta("info", "O último editor não é o autor",
                     f"Criado por \"{autor}\" e salvo por último por \"{editor}\". São os nomes de usuário "
                     "configurados no Office de cada computador.")
    criado, modificado = bruto.get("created", ""), bruto.get("modified", "")
    if criado and modificado and modificado < criado:
        laudo.alerta("atencao", "A data de modificação é anterior à de criação",
                     f"Criado em {_data_iso(criado)}, modificado em {_data_iso(modificado)}. É uma inconsistência: "
                     "relógio errado no computador, cópia a partir de modelo, ou metadado alterado à mão.")
    revisoes, tempo = bruto.get("revision", ""), aplicativo.get("Tempo total de edição", "")
    palavras = aplicativo.get("Palavras", "0")
    if revisoes in ("1", "2") and tempo.startswith(("0 min", "1 min")) and palavras.isdigit() and int(palavras) > 300:
        laudo.alerta("info", "Documento longo com quase nenhum tempo de edição",
                     f"{palavras} palavras, {revisoes} revisão(ões) e {tempo} de edição: o texto provavelmente foi "
                     "colado de outro lugar, convertido de outro formato ou gerado por programa.")


def _relacionamentos(p, laudo):
    externos, links = [], []
    for nome in p.nomes("", ".rels"):
        arvore = p.xml(nome)
        if arvore is None:
            continue
        for rel in arvore:
            if rel.get("TargetMode") != "External":
                continue
            tipo = rel.get("Type", "").rsplit("/", 1)[-1]
            (links if tipo == "hyperlink" else externos).append((nome, tipo, rel.get("Target", "")))
    if externos or links:
        s = laudo.secao("Vínculos externos")
        s.tabela(["Onde está", "Tipo", "Destino"], externos, titulo="Conteúdo buscado fora do arquivo")
        s.tabela(["Onde está", "Tipo", "Destino"], links, titulo="Hiperlinks", limite=300)
    if externos:
        remotos = [e for e in externos if re.match(r"(https?|ftp|file|\\\\)", e[2], re.I)]
        laudo.alerta("alerta" if remotos else "atencao", f"O documento busca {len(externos)} conteúdo(s) fora do arquivo",
                     "Tipos: " + ", ".join(sorted({e[1] for e in externos})) + ". Um modelo, imagem ou objeto remoto é "
                     "carregado ao abrir o documento: serve para rastrear a abertura e para entregar macros "
                     "(\"injeção de modelo remoto\"). Vínculos entre planilhas de uma mesma empresa são comuns e legítimos.")


def _midia(p, laudo, pasta):
    itens, total = [], 0
    for nome in p.nomes(pasta + "/media/"):
        conteudo = p.ler(nome)
        if conteudo is None:
            continue
        formato = formato_real(conteudo)
        campos = {"Tamanho": f"{tamanho_legivel(len(conteudo))} ({milhar(len(conteudo))} bytes)",
                  "Formato real": formato, "SHA-256": hashlib.sha256(conteudo).hexdigest()}
        campos.update(pericia_imagem.resumo(conteudo, formato))
        item = {"nome": nome, "campos": campos}
        if formato in MIMES and total + len(conteudo) <= LIMITE_IMAGENS:
            total += len(conteudo)
            item["mime"] = MIMES[formato]
            item["base64"] = base64.b64encode(conteudo).decode("ascii")
            item["periciavel"] = True
        itens.append(item)
    if itens:
        s = laudo.secao(f"Imagens embutidas ({pasta}/media)")
        s.imagens(itens)
        s.observacao("São os arquivos de imagem como estão guardados no pacote. O Office pode recomprimir a imagem "
                     "ao inserir, então o hash costuma diferir do arquivo original; ainda assim, o EXIF e as "
                     "dimensões originais muitas vezes sobrevivem, mesmo quando a imagem aparece recortada na página.")
        com_gps = [i["nome"] for i in itens if "GPS" in i["campos"]]
        if com_gps:
            laudo.alerta("atencao", "Imagem embutida com coordenadas de GPS",
                         "O EXIF de " + ", ".join(com_gps[:5]) + " guarda o local onde a foto foi feita.")
    embutidos = [(n, tamanho_legivel(p.entradas[n].file_size), assinatura_provavel(p.ler(n, 1 << 20) or b""))
                 for n in p.nomes(pasta + "/embeddings/")]
    if embutidos:
        laudo.secao("Objetos embutidos").tabela(["Entrada", "Tamanho", "Parece ser"], embutidos)
        laudo.alerta("atencao", f"O documento tem {len(embutidos)} objeto(s) embutido(s)",
                     "Outros arquivos (planilhas, PDFs, executáveis empacotados) foram inseridos como objeto. "
                     "Abra-os só depois de conferir o tipo.")


def _macros(p, laudo):
    macros = [n for n in p.entradas if "vbaproject" in n.lower()]
    if macros:
        laudo.alerta("alerta", "O documento contém macros (VBA)",
                     "Entradas: " + ", ".join(macros) + ". Macros são programas que rodam dentro do Office e são o "
                     "meio clássico de infecção por documentos. Não habilite o conteúdo sem saber a origem.")


# ---------- DOCX ----------

def _docx(p, laudo):
    partes = ["word/document.xml"] + p.nomes("word/header") + p.nomes("word/footer") + \
        [n for n in ("word/footnotes.xml", "word/endnotes.xml") if n in p.entradas]
    alteracoes, ocultos, brancos = [], [], []
    rotulos = {"ins": "inserção", "del": "exclusão", "moveFrom": "movido (origem)", "moveTo": "movido (destino)"}
    for nome in partes:
        arvore = p.xml(nome)
        if arvore is None:
            continue
        for no in arvore.iter():
            local = _local(no.tag)
            if local in rotulos and no.tag.startswith(W) and no.get(W + "author") is not None:
                texto = _texto_de(no, W + "delText") if local == "del" else _texto_de(no, W + "t")
                if texto.strip():
                    alteracoes.append((nome.split("/")[-1], rotulos[local], no.get(W + "author", ""),
                                       _data_iso(no.get(W + "date", "")), texto[:400]))
            elif no.tag == W + "r":
                props = no.find(W + "rPr")
                if props is None:
                    continue
                texto = _texto_de(no, W + "t")
                if not texto.strip():
                    continue
                oculto = props.find(W + "vanish")
                if oculto is not None and oculto.get(W + "val") not in ("0", "false"):
                    ocultos.append(texto)
                cor = props.find(W + "color")
                if cor is not None and (cor.get(W + "val") or "").upper() == "FFFFFF" and props.find(W + "highlight") is None \
                        and props.find(W + "shd") is None:
                    brancos.append(texto)

    comentarios = []
    arvore = p.xml("word/comments.xml")
    if arvore is not None:
        for no in arvore.iter(W + "comment"):
            comentarios.append((no.get(W + "author", ""), _data_iso(no.get(W + "date", "")), _texto_de(no, W + "t")[:600]))

    config, campos = p.xml("word/settings.xml"), {}
    if config is not None:
        sessoes = config.find(W + "rsids")
        if sessoes is not None:
            campos["Sessões de edição registradas (rsid)"] = len(sessoes)
        if config.find(W + "trackRevisions") is not None:
            campos["Controle de alterações"] = "ligado"
        protecao = config.find(W + "documentProtection")
        if protecao is not None:
            campos["Proteção do documento"] = protecao.get(W + "edit", "ativa")
    s = laudo.secao("Documento Word")
    s.campos(campos)
    if "Sessões de edição registradas (rsid)" in campos:
        s.observacao("O Word cria um identificador (rsid) a cada sessão de edição salva. Muitos identificadores "
                     "indicam um documento trabalhado várias vezes; um só, um texto gerado ou colado de uma vez.")
    s.tabela(["Autor", "Data", "Comentário"], comentarios, titulo="Comentários (word/comments.xml)")
    s.tabela(["Parte", "Tipo", "Autor", "Data", "Texto"], alteracoes, titulo="Alterações controladas ainda no arquivo",
             limite=400, nota="Texto excluído com o controle de alterações ligado continua guardado até as "
                              "alterações serem aceitas ou rejeitadas.")
    if ocultos:
        s.texto("\n".join(ocultos), titulo="Texto marcado como oculto")
    if brancos:
        s.texto("\n".join(brancos), titulo="Texto em cor branca")
    if comentarios:
        laudo.alerta("info", f"O documento tem {len(comentarios)} comentário(s)",
                     "Comentários guardam autor e data próprios. Veja a seção do documento Word.")
    excluidos = [a for a in alteracoes if a[1] == "exclusão"]
    if alteracoes:
        laudo.alerta("atencao", f"Há {len(alteracoes)} alteração(ões) controlada(s) no arquivo"
                     + (f", com {len(excluidos)} trecho(s) excluído(s) ainda legível(is)" if excluidos else ""),
                     "O documento foi salvo com alterações pendentes: o texto apagado e o inserido estão registrados "
                     "com autor e data, mesmo que a exibição esteja em \"sem marcação\".")
    if ocultos:
        laudo.alerta("atencao", "O documento tem texto formatado como oculto",
                     "Texto com o atributo \"oculto\" não aparece na tela nem na impressão, mas está no arquivo.")
    if brancos:
        laudo.alerta("atencao", "O documento tem texto em cor branca",
                     "Texto branco sobre fundo branco não se vê, mas é lido por buscadores, sistemas de triagem e IA.")


# ---------- XLSX ----------

def _xlsx(p, laudo):
    s = laudo.secao("Planilha Excel")
    pasta = p.xml("xl/workbook.xml")
    alvos = {}
    rels = p.xml("xl/_rels/workbook.xml.rels")
    if rels is not None:
        alvos = {r.get("Id"): r.get("Target", "") for r in rels}
    abas, escondidas, campos = [], [], {}
    if pasta is not None:
        for aba in pasta.iter(S + "sheet"):
            estado = aba.get("state", "visible")
            alvo = alvos.get(aba.get(R + "id"), "")
            caminho = alvo.lstrip("/") if alvo.startswith("/") else "xl/" + alvo
            linhas_ocultas = colunas_ocultas = 0
            protegida, dimensao = "", ""
            bruto = p.ler(caminho) if alvo else None
            if bruto and b"<!DOCTYPE" not in bruto[:4096]:
                try:
                    for _evento, no in ET.iterparse(io.BytesIO(bruto), events=("start",)):
                        if no.tag == S + "row" and no.get("hidden") in ("1", "true"):
                            linhas_ocultas += 1
                        elif no.tag == S + "col" and no.get("hidden") in ("1", "true"):
                            colunas_ocultas += int(no.get("max", "1")) - int(no.get("min", "1")) + 1
                        elif no.tag == S + "sheetProtection":
                            protegida = "sim"
                        elif no.tag == S + "dimension":
                            dimensao = no.get("ref", "")
                        no.clear()
                except (ET.ParseError, ValueError):
                    pass
            rotulo = {"visible": "visível", "hidden": "oculta", "veryHidden": "muito oculta"}.get(estado, estado)
            abas.append((aba.get("name", ""), rotulo, dimensao, linhas_ocultas or "", colunas_ocultas or "", protegida))
            if estado != "visible":
                escondidas.append((aba.get("name", ""), rotulo))
        nomes = [(n.get("name", ""), "oculto" if n.get("hidden") in ("1", "true") else "", (n.text or "")[:200])
                 for n in pasta.iter(S + "definedName")]
        s.tabela(["Aba", "Estado", "Intervalo usado", "Linhas ocultas", "Colunas ocultas", "Protegida"], abas,
                 titulo="Abas")
        s.tabela(["Nome", "Estado", "Refere-se a"], nomes, titulo="Nomes definidos", limite=300)
        if pasta.find(S + "workbookProtection") is not None:
            campos["Estrutura da pasta de trabalho"] = "protegida"
    compartilhadas = p.xml("xl/sharedStrings.xml") if p.entradas.get("xl/sharedStrings.xml") and \
        p.entradas["xl/sharedStrings.xml"].file_size < 8 * 1024 * 1024 else None
    if compartilhadas is not None:
        campos["Textos distintos (sharedStrings)"] = compartilhadas.get("uniqueCount") or len(compartilhadas)
    campos["Cadeia de cálculo (calcChain.xml)"] = "presente (há fórmulas)" if "xl/calcChain.xml" in p.entradas else None
    s.campos(campos)

    comentarios = []
    for nome in p.nomes("xl/comments", ".xml"):
        arvore = p.xml(nome)
        if arvore is None:
            continue
        autores = [a.text or "" for a in arvore.iter(S + "author")]
        for c in arvore.iter(S + "comment"):
            indice = int(c.get("authorId", "0")) if c.get("authorId", "0").isdigit() else 0
            comentarios.append((nome.split("/")[-1], c.get("ref", ""), autores[indice] if indice < len(autores) else "",
                                "", _texto_de(c, S + "t")[:500]))
    pessoas = {}
    for nome in p.nomes("xl/persons/", ".xml"):
        arvore = p.xml(nome)
        if arvore is not None:
            pessoas.update({no.get("id"): no.get("displayName", "") for no in arvore})
    for nome in p.nomes("xl/threadedComments/", ".xml"):
        arvore = p.xml(nome)
        if arvore is None:
            continue
        for c in arvore:
            texto = "".join(t.text or "" for t in c if _local(t.tag) == "text")
            comentarios.append((nome.split("/")[-1], c.get("ref", ""), pessoas.get(c.get("personId"), ""),
                                _data_iso(c.get("dT", "")), texto[:500]))
    s.tabela(["Arquivo", "Célula", "Autor", "Data", "Comentário"], comentarios, titulo="Comentários", limite=400)

    if escondidas:
        muito = [n for n, r in escondidas if r == "muito oculta"]
        laudo.alerta("atencao", f"A planilha tem {len(escondidas)} aba(s) oculta(s)",
                     "Abas: " + ", ".join(n for n, _r in escondidas) + "."
                     + (" As \"muito ocultas\" (" + ", ".join(muito) + ") não aparecem nem no menu Reexibir do Excel: "
                        "só são visíveis pelo editor de VBA ou lendo o arquivo, como aqui." if muito else ""))
    com_ocultas = [a[0] for a in abas if a[3] or a[4]]
    if com_ocultas:
        laudo.alerta("info", "Há linhas ou colunas ocultas", "Nas abas: " + ", ".join(com_ocultas) + ".")
    if comentarios:
        laudo.alerta("info", f"A planilha tem {len(comentarios)} comentário(s)", "Veja a seção da planilha.")
    if p.nomes("xl/externalLinks/"):
        laudo.alerta("info", "A planilha tem vínculos com outras pastas de trabalho",
                     "Fórmulas buscam valores em outros arquivos; os caminhos aparecem em Vínculos externos e "
                     "costumam revelar nomes de pastas e de usuários do computador de origem.")


# ---------- PPTX ----------

def _pptx(p, laudo):
    slides = [n for n in p.nomes("ppt/slides/", ".xml") if "/_rels/" not in n]
    ocultos = []
    for nome in slides:
        bruto = p.ler(nome, 4096) or (p.ler(nome) or b"")[:4096]
        if re.search(rb'<p:sld[^>]*\sshow="0"', bruto):
            ocultos.append(nome.split("/")[-1])
    autores = {}
    arvore = p.xml("ppt/commentAuthors.xml")
    if arvore is not None:
        autores = {a.get("id"): a.get("name", "") for a in arvore}
    comentarios = []
    for nome in p.nomes("ppt/comments/", ".xml"):
        arvore = p.xml(nome)
        if arvore is None:
            continue
        for c in arvore:
            comentarios.append((nome.split("/")[-1], autores.get(c.get("authorId"), ""), _data_iso(c.get("dt", "")),
                                "".join(c.itertext()).strip()[:500]))
    notas = [n for n in p.nomes("ppt/notesSlides/", ".xml") if "/_rels/" not in n]
    s = laudo.secao("Apresentação PowerPoint")
    s.campos({"Slides": len(slides), "Slides ocultos": ", ".join(ocultos) or None,
              "Slides com anotações do apresentador": len(notas) or None})
    s.tabela(["Arquivo", "Autor", "Data", "Comentário"], comentarios, titulo="Comentários")
    if ocultos:
        laudo.alerta("atencao", f"A apresentação tem {len(ocultos)} slide(s) oculto(s)",
                     "Slides ocultos não aparecem na apresentação, mas estão no arquivo: " + ", ".join(ocultos) + ".")
    if notas:
        laudo.alerta("info", "Há anotações do apresentador",
                     f"{len(notas)} slide(s) têm anotações, que não aparecem na projeção.")


# ---------- Entrada ----------

def periciar(dados, laudo):
    """Preenche o laudo de um pacote Office. Devolve {'formato': 'DOCX' | 'XLSX' | 'PPTX' | 'ZIP'}."""
    try:
        p = Pacote(dados, laudo)
    except (zipfile.BadZipFile, OSError, ValueError) as erro:
        laudo.alerta("atencao", "O arquivo tem assinatura de ZIP, mas o pacote está quebrado",
                     f"Não foi possível abrir o diretório do ZIP ({erro}). O arquivo está truncado ou corrompido.")
        return {"formato": "ZIP"}
    if "word/document.xml" in p.entradas:
        tipo, pasta = "DOCX", "word"
    elif "xl/workbook.xml" in p.entradas:
        tipo, pasta = "XLSX", "xl"
    elif "ppt/presentation.xml" in p.entradas:
        tipo, pasta = "PPTX", "ppt"
    else:
        tipo, pasta = None, None

    if tipo is None:
        s = laudo.secao("Arquivo ZIP")
        if "mimetype" in p.entradas and "content.xml" in p.entradas:
            s.observacao("É um documento OpenDocument (LibreOffice). A perícia detalhada cobre DOCX, XLSX e PPTX; "
                         "aqui as entradas do pacote são listadas e abertas.")
        else:
            s.observacao("É um ZIP comum, não um documento do Office. As entradas são listadas e abertas abaixo: "
                         "textos transcritos, imagens com prévia e os demais arquivos para baixar ou periciar.")
        abrir_zip(s, dados, rotulo="ZIP")
        _pacote_zip(p, laudo, None, listar=False)
        return {"formato": "ZIP"}

    _metadados(p, laudo)
    {"DOCX": _docx, "XLSX": _xlsx, "PPTX": _pptx}[tipo](p, laudo)
    _midia(p, laudo, pasta)
    _relacionamentos(p, laudo)
    _macros(p, laudo)
    _pacote_zip(p, laudo, tipo)
    if p.recusados:
        laudo.alerta("alerta", "Há XML com DOCTYPE ou ENTITY dentro do pacote",
                     "Entradas: " + ", ".join(p.recusados) + ". O Office não grava essas declarações; elas são usadas "
                     "em ataques contra leitores de XML. Essas partes não foram interpretadas.")
    return {"formato": tipo}
