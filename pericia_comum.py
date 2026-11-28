"""Peças comuns da perícia: o laudo (alertas e seções) e utilidades sobre bytes."""

NIVEIS = ("alerta", "atencao", "info")


class Secao:
    def __init__(self, titulo, nota=None, aberta=True):
        self.titulo, self.nota, self.aberta = titulo, nota, aberta
        self.blocos = []

    def campos(self, itens, titulo=None):
        """Lista de rótulo → valor; valores vazios ficam de fora."""
        limpos = {k: v for k, v in itens.items() if v not in (None, "", [], ())}
        if limpos:
            self.blocos.append({"tipo": "campos", "titulo": titulo, "itens": limpos})
        return self

    def tabela(self, colunas, linhas, titulo=None, nota=None, limite=500):
        linhas = list(linhas)
        if linhas:
            self.blocos.append({
                "tipo": "tabela", "titulo": titulo, "nota": nota, "colunas": list(colunas),
                "linhas": [list(l) for l in linhas[:limite]], "total": len(linhas),
            })
        return self

    def texto(self, conteudo, titulo=None, limite=20000):
        if conteudo:
            self.blocos.append({
                "tipo": "texto", "titulo": titulo, "conteudo": conteudo[:limite],
                "cortado": len(conteudo) > limite,
            })
        return self

    def imagens(self, itens, titulo=None):
        if itens:
            self.blocos.append({"tipo": "imagens", "titulo": titulo, "itens": itens})
        return self

    def arquivos(self, itens, titulo=None):
        """Arquivos extraídos para download (e, se `periciavel`, para abrir numa nova perícia)."""
        if itens:
            self.blocos.append({"tipo": "arquivos", "titulo": titulo, "itens": itens})
        return self

    def observacao(self, texto):
        self.blocos.append({"tipo": "nota", "conteudo": texto})
        return self

    def como_dict(self):
        return {"titulo": self.titulo, "nota": self.nota, "aberta": self.aberta, "blocos": self.blocos}


class Laudo:
    def __init__(self):
        self.alertas, self.secoes = [], []

    def alerta(self, nivel, titulo, detalhe):
        """nivel: 'alerta' (forte indício), 'atencao' (merece conferência) ou 'info' (contexto)."""
        assert nivel in NIVEIS
        self.alertas.append({"nivel": nivel, "titulo": titulo, "detalhe": detalhe})

    def secao(self, titulo, nota=None, aberta=True):
        s = Secao(titulo, nota, aberta)
        self.secoes.append(s)
        return s

    def como_dict(self):
        return {
            "alertas": sorted(self.alertas, key=lambda a: NIVEIS.index(a["nivel"])),
            "secoes": [s.como_dict() for s in self.secoes if s.blocos],
        }


ASSINATURAS = (
    (b"PK\x03\x04", "arquivo ZIP (ou DOCX/XLSX/APK/JAR)"),
    (b"%PDF-", "documento PDF"),
    (b"\xff\xd8\xff", "imagem JPEG"),
    (b"\x89PNG\r\n\x1a\n", "imagem PNG"),
    (b"GIF8", "imagem GIF"),
    (b"Rar!\x1a\x07", "arquivo RAR"),
    (b"7z\xbc\xaf\x27\x1c", "arquivo 7-Zip"),
    (b"\x1f\x8b\x08", "arquivo GZIP"),
    (b"MZ", "programa do Windows (EXE/DLL)"),
    (b"\x7fELF", "programa do Linux (ELF)"),
    (b"\xd0\xcf\x11\xe0", "documento Office antigo (OLE)"),
    (b"OggS", "áudio Ogg"),
    (b"ID3", "áudio MP3"),
    (b"<?xml", "XML"),
    (b"<html", "página HTML"),
    (b"#!/", "script"),
)


def assinatura_provavel(dados):
    """Diz o que um trecho de bytes parece ser, pela assinatura inicial ou por uma embutida."""
    inicio = dados.lstrip(b"\x00\r\n\t ")[:16]
    for marca, nome in ASSINATURAS:
        if inicio.startswith(marca):
            return nome
    amostra = dados[:65536]
    for marca, nome in ASSINATURAS[:8]:
        p = amostra.find(marca)
        if p > 0:
            return f"{nome} a partir do byte {p} do trecho"
    if amostra and sum(32 <= b < 127 or b in (9, 10, 13) for b in amostra) / len(amostra) > 0.9:
        return "texto"
    if amostra and not amostra.strip(b"\x00"):
        return "apenas bytes zerados (preenchimento)"
    return "dados binários sem assinatura conhecida"


def hexdump(dados, limite=256):
    """Prévia no formato dos editores hexadecimais: offset, bytes e texto."""
    linhas = []
    for i in range(0, min(len(dados), limite), 16):
        pedaco = dados[i:i + 16]
        hexa = " ".join(f"{b:02X}" for b in pedaco)
        texto = "".join(chr(b) if 32 <= b < 127 else "." for b in pedaco)
        linhas.append(f"{i:08X}  {hexa:<47}  {texto}")
    if len(dados) > limite:
        linhas.append(f"… (mais {len(dados) - limite} bytes)")
    return "\n".join(linhas)
