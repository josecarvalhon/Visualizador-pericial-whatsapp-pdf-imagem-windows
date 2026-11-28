"""Servidor web: página inicial, visualizador de conversas do WhatsApp e perícia de arquivos."""
import io
import re
import sqlite3
from datetime import datetime

from flask import Flask, abort, g, jsonify, redirect, render_template, request, send_file, send_from_directory

from config import BANCO, pasta_midia, pasta_recursos
from importar import ErroImportacao, importar
from laudo_docx import gerar as gerar_docx
from localizar import localizar, trecho
from metadados import ler_arquivo
from pericia import periciar

app = Flask(__name__)
app.json.sort_keys = False  # mantém a ordem dos campos nos metadados e no laudo

LIMITE_PERICIA = 100 * 1024 * 1024  # maior arquivo aceito na perícia
app.config["MAX_CONTENT_LENGTH"] = LIMITE_PERICIA + 1024 * 1024

MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho",
         "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]

# Eventos de grupo e avisos do sistema não contam como mensagens nas buscas e estatísticas
SO_MENSAGENS = "tipo NOT IN ('evento', 'sistema')"


def banco():
    if "banco" not in g:
        if not BANCO.exists():
            abort(404, "Nenhum backup do WhatsApp foi importado ainda.")
        # as_uri() monta um endereço válido também no Windows (C:\...) e com acentos ou espaços
        g.banco = sqlite3.connect(f"{BANCO.resolve().as_uri()}?mode=ro", uri=True)
        g.banco.row_factory = sqlite3.Row
    return g.banco


@app.teardown_appcontext
def fechar_banco(_erro):
    con = g.pop("banco", None)
    if con is not None:
        con.close()


@app.get("/")
def inicio():
    return render_template("inicio.html")


@app.get("/whatsapp")
def whatsapp():
    if not BANCO.exists():
        return redirect("/")
    return render_template("index.html")


@app.get("/api/whatsapp/estado")
def estado_whatsapp():
    """O que a página inicial mostra no cartão do WhatsApp."""
    pasta = pasta_recursos()
    estado = {"importado": BANCO.exists(), "pasta": str(pasta), "pasta_existe": pasta.is_dir()}
    if estado["importado"]:
        linha = banco().execute(
            "SELECT count(*) AS conversas, coalesce(sum(total), 0) AS mensagens FROM conversas WHERE total > 0"
        ).fetchone()
        estado.update(dict(linha))
        estado["importado_em"] = datetime.fromtimestamp(BANCO.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
    return jsonify(estado)


@app.post("/api/whatsapp/importar")
def importar_whatsapp():
    # Só aceita JSON: um formulário de outro site não consegue disparar a importação
    pedido = request.get_json(silent=True)
    pasta = (pedido or {}).get("pasta", "").strip().strip('"')
    if not pasta:
        return jsonify({"erro": "Informe o caminho da pasta do backup."}), 400
    try:
        totais = importar(pasta)
    except ErroImportacao as erro:
        return jsonify({"erro": str(erro)}), 400
    return jsonify(totais)


@app.post("/api/pericia")
def api_pericia():
    """Recebe um arquivo e devolve o laudo. O arquivo fica só na memória desta requisição."""
    enviado = request.files.get("arquivo")
    if enviado is None:
        return jsonify({"erro": "Nenhum arquivo foi enviado."}), 400
    dados = enviado.read(LIMITE_PERICIA + 1)
    if len(dados) > LIMITE_PERICIA:
        return jsonify({"erro": "O arquivo passa do limite de 100 MB da perícia."}), 413
    return jsonify(periciar(enviado.filename or "arquivo", dados, request.form.get("cartao")))


@app.post("/api/laudo/docx")
def api_laudo_docx():
    """Recebe o laudo (JSON) e as imagens do visor e devolve o documento Word, montado em memória."""
    corpo = request.get_json(silent=True) or {}
    laudo = corpo.get("laudo")
    if not isinstance(laudo, dict) or "arquivo" not in laudo:
        return jsonify({"erro": "Laudo ausente ou inválido."}), 400
    extras = corpo.get("extras") if isinstance(corpo.get("extras"), list) else []
    docx = gerar_docx(laudo, extras, gerado_em=corpo.get("gerado_em"))
    nome = re.sub(r"[^\w.-]+", "_", str(laudo["arquivo"].get("Nome") or "arquivo"))
    return send_file(io.BytesIO(docx), as_attachment=True, download_name=f"laudo-{nome}.docx",
                     mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@app.errorhandler(413)
def grande_demais(_erro):
    return jsonify({"erro": "O arquivo passa do limite de 100 MB da perícia."}), 413


@app.get("/api/conversas")
def conversas():
    linhas = banco().execute(
        """SELECT id, nome, grupo, total, ultima_data, ultima_previa
           FROM conversas WHERE total > 0
           ORDER BY ultima_data DESC"""
    ).fetchall()
    return jsonify([dict(l) for l in linhas])


@app.get("/api/conversas/<int:conversa_id>/mensagens")
def mensagens(conversa_id):
    conversa = carregar_conversa(conversa_id)
    participantes = banco().execute(
        "SELECT nome, admin, ativo FROM participantes WHERE conversa_id = ? ORDER BY ativo DESC, admin DESC, nome",
        (conversa_id,),
    ).fetchall()
    return jsonify({
        "conversa": dict(conversa),
        "mensagens": [dict(l) for l in carregar_mensagens(conversa_id)],
        "participantes": [dict(p) for p in participantes],
    })


def carregar_conversa(conversa_id):
    conversa = banco().execute("SELECT id, nome, grupo, total FROM conversas WHERE id = ?", (conversa_id,)).fetchone()
    if conversa is None:
        abort(404)
    return conversa


def carregar_mensagens(conversa_id):
    return banco().execute(
        """SELECT id, data, data_aproximada, de_mim, remetente, tipo, texto, midia, legenda, url,
                  latitude, longitude, duracao
           FROM mensagens WHERE conversa_id = ? ORDER BY ordem""",
        (conversa_id,),
    ).fetchall()


def consulta_fts(termo):
    """Converte o texto digitado numa consulta FTS5: todas as palavras, cada uma como prefixo."""
    palavras = re.findall(r"\w+", termo)
    return " AND ".join(f'"{p}"*' for p in palavras)


@app.get("/api/busca")
def busca():
    consulta = consulta_fts(request.args.get("q", ""))
    if not consulta:
        return jsonify([])
    conversa_id = request.args.get("conversa", type=int)
    # Sem `limite`: o padrão da lateral (200) e da conversa aberta (2000). Com `limite`: a lista
    # completa do buscador das estatísticas, com trechos maiores.
    limite = request.args.get("limite", type=int)
    filtro, parametros = "", [consulta]
    if conversa_id:
        filtro, parametros = "AND m.conversa_id = ?", [consulta, conversa_id]
    if limite:
        limite, tokens = max(1, min(limite, 5000)), 30
    else:
        limite, tokens = (2000 if conversa_id else 200), 14
    linhas = banco().execute(
        f"""SELECT m.id, m.conversa_id, c.nome AS conversa_nome, c.grupo, m.remetente, m.data, m.data_aproximada,
                   m.tipo, snippet(busca, -1, '[[', ']]', '…', {tokens}) AS trecho
            FROM busca JOIN mensagens m ON m.id = busca.rowid JOIN conversas c ON c.id = m.conversa_id
            WHERE busca MATCH ? AND m.{SO_MENSAGENS} {filtro}
            ORDER BY {"m.ordem" if conversa_id else "m.data DESC"}
            LIMIT {limite}""",
        parametros,
    ).fetchall()
    return jsonify([dict(l) for l in linhas])


@app.get("/api/localizar")
def localizar_documentos():
    """CPF, CNPJ e dados bancários em todas as mensagens (ou numa conversa)."""
    conversa_id = request.args.get("conversa", type=int)
    filtro, parametros = "", []
    if conversa_id:
        filtro, parametros = "AND m.conversa_id = ?", [conversa_id]
    linhas = banco().execute(
        f"""SELECT m.id, m.conversa_id, c.nome AS conversa_nome, c.grupo, m.remetente, m.data, m.data_aproximada,
                   m.texto, m.legenda
            FROM mensagens m JOIN conversas c ON c.id = m.conversa_id
            WHERE m.{SO_MENSAGENS} AND (m.texto GLOB '*[0-9][0-9][0-9]*' OR m.legenda GLOB '*[0-9][0-9][0-9]*') {filtro}
            ORDER BY m.data DESC""",
        parametros,
    ).fetchall()
    achados = []
    for l in linhas:
        for campo in ("texto", "legenda"):
            texto = l[campo] or ""
            for a in localizar(texto):
                achados.append({
                    "id": l["id"], "conversa_id": l["conversa_id"], "conversa_nome": l["conversa_nome"],
                    "grupo": l["grupo"], "remetente": l["remetente"], "data": l["data"],
                    "data_aproximada": l["data_aproximada"], "tipo": a["tipo"], "valor": a["valor"],
                    "valido": a["valido"], "trecho": trecho(texto, a["inicio"], a["fim"]),
                })
    return jsonify(achados)


@app.get("/api/mensagens/<int:mensagem_id>/metadados")
def metadados_midia(mensagem_id):
    """Metadados de uma foto ou áudio: os do WhatsApp e os lidos do próprio arquivo."""
    m = banco().execute(
        """SELECT m.id, m.tipo, m.midia, m.remetente, m.de_mim, m.data, m.data_aproximada, m.duracao, m.legenda,
                  c.nome AS conversa_nome, c.grupo
           FROM mensagens m JOIN conversas c ON c.id = m.conversa_id WHERE m.id = ?""",
        (mensagem_id,),
    ).fetchone()
    if m is None or not m["midia"]:
        abort(404)
    momento = datetime.fromtimestamp(m["data"]) if m["data"] else None
    whatsapp = {
        "Tipo": {"imagem": "Foto", "audio": "Áudio", "video": "Vídeo"}.get(m["tipo"], m["tipo"]),
        "Conversa": m["conversa_nome"] + (" (grupo)" if m["grupo"] else ""),
        "Enviada por": m["remetente"],
        "Data de envio": (momento.strftime("%d/%m/%Y %H:%M:%S") if momento else "desconhecida")
        + (" (aproximada: reconstruída no backup)" if m["data_aproximada"] else ""),
    }
    if m["duracao"]:
        whatsapp["Duração (WhatsApp)"] = f"{m['duracao'] // 60}:{m['duracao'] % 60:02d}"
    if m["legenda"]:
        whatsapp["Legenda"] = m["legenda"]
    midias = pasta_midia().resolve()
    caminho = (midias / m["midia"]).resolve()
    if not caminho.is_relative_to(midias) or not caminho.is_file():
        return jsonify({"whatsapp": whatsapp, "arquivo": None, "exif": None})
    arquivo, exif = ler_arquivo(caminho)
    arquivo["Caminho"] = m["midia"]
    return jsonify({"whatsapp": whatsapp, "arquivo": arquivo, "exif": exif})


@app.get("/api/estatisticas")
def estatisticas():
    conversa_id = request.args.get("conversa", type=int)
    filtro, parametros = SO_MENSAGENS, []
    if conversa_id:
        carregar_conversa(conversa_id)
        filtro, parametros = f"{SO_MENSAGENS} AND conversa_id = ?", [conversa_id]
    con = banco()

    resumo = con.execute(
        f"""SELECT count(*) AS mensagens, sum(de_mim) AS enviadas,
                   sum(tipo = 'imagem') AS fotos, sum(tipo = 'audio') AS audios, sum(tipo = 'video') AS videos,
                   sum(tipo = 'link') AS links, count(DISTINCT conversa_id) AS conversas,
                   sum(data_aproximada) AS aproximadas, min(data) AS primeira, max(data) AS ultima
            FROM mensagens WHERE {filtro}""",
        parametros,
    ).fetchone()

    por_mes = con.execute(
        f"""SELECT strftime('%Y-%m', data, 'unixepoch', 'localtime') AS mes, count(*) AS n
            FROM mensagens WHERE {filtro} AND data IS NOT NULL GROUP BY mes ORDER BY mes""",
        parametros,
    ).fetchall()

    # Numa conversa: quem mais fala. No geral: as conversas mais ativas.
    if conversa_id:
        ranking = con.execute(
            f"""SELECT remetente AS nome, count(*) AS n FROM mensagens WHERE {filtro}
                GROUP BY remetente ORDER BY n DESC LIMIT 15""",
            parametros,
        ).fetchall()
    else:
        ranking = con.execute(
            f"""SELECT c.id, c.nome, count(*) AS n FROM mensagens m JOIN conversas c ON c.id = m.conversa_id
                WHERE m.{filtro} GROUP BY c.id ORDER BY n DESC LIMIT 15"""
        ).fetchall()

    # Horários só com datas exatas: as reconstruídas podem errar em algumas horas
    grade = con.execute(
        f"""SELECT cast(strftime('%w', data, 'unixepoch', 'localtime') AS int) AS dia,
                   cast(strftime('%H', data, 'unixepoch', 'localtime') AS int) AS hora, count(*) AS n
            FROM mensagens WHERE {filtro} AND data_aproximada = 0 GROUP BY dia, hora""",
        parametros,
    ).fetchall()

    return jsonify({
        "resumo": dict(resumo),
        "por_mes": [dict(l) for l in por_mes],
        "ranking": [dict(l) for l in ranking],
        "grade": [dict(l) for l in grade],
    })


@app.get("/estatisticas")
def pagina_estatisticas():
    return render_template("estatisticas.html")


def formatar_dia(momento):
    return f"{momento.day} de {MESES[momento.month - 1]} de {momento.year}"


def formatar_duracao(segundos):
    return f"{segundos // 60}:{segundos % 60:02d}" if segundos else ""


@app.get("/conversas/<int:conversa_id>/pdf")
def exportar_pdf(conversa_id):
    """Página preparada para impressão; o navegador salva em PDF."""
    conversa = carregar_conversa(conversa_id)
    itens, dia_anterior = [], None
    datas = []
    for m in carregar_mensagens(conversa_id):
        if m["tipo"] in ("evento", "sistema") and not m["texto"]:
            continue
        momento = datetime.fromtimestamp(m["data"]) if m["data"] else None
        if momento:
            datas.append(momento)
        dia = formatar_dia(momento) if momento else "Data desconhecida"
        if dia != dia_anterior:
            itens.append({"separador": dia + (" (aprox.)" if m["data_aproximada"] else "")})
            dia_anterior = dia
        itens.append({
            **dict(m),
            "hora": ("~" if m["data_aproximada"] else "") + momento.strftime("%H:%M") if momento else "",
            "duracao_texto": formatar_duracao(m["duracao"]),
        })
    periodo = f"{formatar_dia(min(datas))} a {formatar_dia(max(datas))}" if datas else ""
    return render_template(
        "pdf.html", conversa=conversa, itens=itens, periodo=periodo,
        exportado_em=datetime.now().strftime("%d/%m/%Y %H:%M"),
    )


@app.get("/midia/<path:caminho>")
def midia(caminho):
    return send_from_directory(pasta_midia(), caminho)


if __name__ == "__main__":
    if not BANCO.exists():
        print("Nenhum backup do WhatsApp importado ainda: importe pela página inicial. A perícia já funciona.")
    print("Abra http://127.0.0.1:5050/ no navegador.")
    app.run(host="127.0.0.1", port=5050, debug=False)
