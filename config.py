import json
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent

# Banco SQLite gerado pelo importador
BANCO = Path(os.environ.get("WHATSAPP_BANCO", RAIZ / "data" / "whatsapp.db"))

# Guarda a pasta do último backup importado, para o visualizador achar as mídias
ARQUIVO_CONFIG = BANCO.parent / "config.json"


def _ler_config():
    try:
        return json.loads(ARQUIVO_CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pasta_recursos():
    """Pasta com ChatStorage_anon.sqlite, Contacts_anon.sqlite e Media/files.

    Vale a do último backup importado; sem importação registrada, a variável
    WHATSAPP_RECURSOS; sem ela, ~/Downloads/resources.
    """
    gravada = _ler_config().get("pasta_recursos")
    if gravada:
        return Path(gravada)
    return Path(os.environ.get("WHATSAPP_RECURSOS", Path.home() / "Downloads" / "resources"))


def pasta_midia():
    return pasta_recursos() / "Media" / "files"


def gravar_pasta_recursos(pasta):
    config = _ler_config()
    config["pasta_recursos"] = str(pasta)
    ARQUIVO_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    ARQUIVO_CONFIG.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
