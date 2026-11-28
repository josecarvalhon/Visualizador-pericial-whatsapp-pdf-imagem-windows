# Visualizador Pericial: WhatsApp, PDF e Imagem (para Windows)

Aplicação web local, em Python, para examinar evidências digitais no navegador. Tem duas frentes, com uma
página inicial única onde se escolhe o que carregar:

- **Conversas do WhatsApp**: remonta as conversas de um **backup do WhatsApp para iPhone** com a aparência
  do WhatsApp Web, com busca, mídias, metadados, estatísticas e exportação em PDF.
- **Perícia de arquivos**: recebe um **PDF, documento Word/Excel/PowerPoint ou imagem** e gera um laudo com
  a estrutura interna, os metadados, os vestígios de edição, o conteúdo oculto e os sinais de código
  malicioso.

Tudo roda neste computador: nada é enviado para a internet. Os dados das conversas ficam em **SQLite**
(já incluso no Python), e a perícia usa só a biblioteca padrão do Python, sem ferramentas externas.

**Plataforma:** esta é a versão para **Windows** (testada no Windows 11 com Python 3.12). A versão para
macOS fica em outro repositório:
[Visualizador-pericial-Whatsapp-PDF-imagem-MAC](https://github.com/josecarvalhon/Visualizador-pericial-Whatsapp-PDF-imagem-MAC).

## Funcionalidades

### Página inicial

Quatro cartões: **Conversas do WhatsApp** (abre o backup já importado ou importa outro, colando o caminho
da pasta), **PDF**, **Word / Excel** e **Imagem**. Também dá para arrastar qualquer arquivo para a página:
o tipo é reconhecido pelo conteúdo (a assinatura), não pela extensão.

### Perícia de arquivos

O arquivo escolhido é analisado em memória e vira um laudo na própria página, com um **resumo dos
achados** (alerta, atenção ou informação, cada um explicando o que significa e o que não prova), os hashes
MD5, SHA-1 e SHA-256, e seções por assunto. O botão **Laudo em Word (.docx)** gera o laudo completo num
documento editável (gerado pelo servidor, em memória, sem bibliotecas externas), com as tabelas, os
hexdumps, as imagens embutidas e, para imagens, a original, a ELA com os blocos destacados e os planos
de bits tal como estão no visor, mais a tabela de regiões. O laudo também pode ser impresso ou salvo em
PDF pelo navegador e baixado em JSON.

- **PDF**: versão e posição do cabeçalho; contagem de palavras-chave no estilo do `pdfid`, inclusive nomes
  disfarçados com `#xx` e objetos dentro de `/ObjStm`; tabela de objetos, tabelas xref e trailers;
  **atualizações incrementais**, com os objetos substituídos em cada uma e os apagados que continuam no
  arquivo; metadados do dicionário Info e do XMP, incluindo **versões anteriores** que ficaram no arquivo;
  comentários e anotações (com as ocultas); camadas desligadas e texto invisível; JavaScript (transcrito,
  nunca executado), `/OpenAction`, `/AA`, `/Launch`, arquivos embutidos e links; assinaturas digitais e
  que parte do arquivo cada uma cobre; dados antes do cabeçalho ou depois do último `%%EOF`.
  As **imagens do PDF são extraídas** e podem ser vistas, baixadas e periciadas: as gravadas em JPEG saem
  idênticas, as guardadas como pixels são reconstruídas em PNG, e as de versões anteriores do documento
  aparecem marcadas. Imagens em CCITT, JBIG2 ou CMYK sem JPEG ficam só listadas.
- **Word, Excel e PowerPoint** (`.docx`, `.xlsx`, `.pptx`): autor, último editor, datas, número de
  revisões e tempo total de edição; comentários; alterações controladas com o texto excluído; texto oculto
  ou em branco; sessões de edição (rsid); abas ocultas e "muito ocultas", linhas e colunas ocultas; imagens
  de `word/media` e `xl/media` com hash e EXIF, cada uma com um botão para periciá-la; objetos embutidos,
  macros e conteúdo buscado fora do arquivo; a lista de entradas do pacote ZIP.
- **Imagens**: marcadores do JPEG, qualidade estimada pelas tabelas de quantização, EXIF completo com a
  miniatura embutida, XMP; chunks do PNG com o CRC conferido e os textos de `tEXt`/`zTXt`/`iTXt`; dados
  escondidos depois do fim da imagem (`FFD9` ou `IEND`); **análise de nível de erro (ELA)** e **planos de
  bits (LSB)**, calculados no navegador. O visor mostra a análise **lado a lado com a original** (ou
  sobreposta, com opacidade ajustável), com **zoom** de até 8× e rolagem sincronizada, **lupa** dos dois
  lados e leitura da posição em pixels, do erro ELA e do valor RGB sob o cursor. Na ELA, os **blocos com
  erro fora do padrão** da imagem (acima ou abaixo da mediana, por dispersão robusta) são destacados e
  listados numa tabela com posição e tamanho, com sensibilidade ajustável. No visor de bits escolhe-se
  quais bits mostrar (só o bit 0, os bits 0 e 1 juntos, e assim por diante, até o bit 7) e quais canais;
  uma imagem escondida nos bits baixos aparece ali com os tons corretos e pode ser **baixada em PNG** ou
  **periciada** como qualquer outra. A ELA também pode ser baixada em PNG.
- **Dados colados depois do fim** (de imagem, PDF ou pacote Office): além de descrever o trecho, o laudo
  **abre o que está lá**. Um ZIP escondido tem as entradas listadas e extraídas em memória: textos aparecem
  transcritos, imagens aparecem com prévia e botões **Baixar** e **Periciar esta imagem**, outros arquivos
  (PDF, ZIP) ganham **Baixar** e **Periciar este arquivo**. Uma imagem ou PDF colado direto recebe o mesmo
  tratamento, e o trecho inteiro pode ser baixado para abrir com outra ferramenta. O trailer que os
  celulares **Samsung** gravam nas fotos (SEF, com data da captura e país da operadora) é reconhecido,
  decodificado e classificado como informação, não como dado escondido.

Limites: até 100 MB por arquivo; PDF cifrado mostra só estrutura e contagens; `.doc`/`.xls` antigos e
outros formatos de imagem (GIF, WebP, TIFF, HEIC) são só identificados. A validade criptográfica de
assinaturas digitais não é conferida. Os achados são indícios, não prova.

Para experimentar, `.venv\Scripts\python testes\gerar_exemplos.py` grava em `testes\exemplos\` arquivos
inofensivos com os casos típicos: PDF editado com JavaScript, PDF e PNG com dados escondidos no fim, Word
com alterações controladas e texto oculto, Excel com aba "muito oculta".

### Conversas do WhatsApp

- Lista das conversas (individuais e grupos), ordenadas pela mais recente, com prévia da última mensagem.
- **Busca em todas as conversas**, pelo campo da lateral: mostra as conversas pelo nome e as mensagens
  que contêm as palavras digitadas (sem diferenciar maiúsculas nem acentos). Clicar num resultado abre a
  conversa já na mensagem.
- **Busca dentro da conversa aberta** (🔍 no topo): destaca as palavras e navega entre as ocorrências
  com ▲ ▼ (ou `Enter` / `Shift+Enter`).
- **Dados da conversa** (clique no nome, no topo): fotos, áudios, vídeos e links reunidos, cada um com
  atalho para a mensagem, e a lista de participantes do grupo (com administradores e quem saiu).
- **Estatísticas** numa aba própria (📊 na lateral, ou no painel de dados de uma conversa): números
  gerais, mensagens por mês, quem mais fala ou as conversas mais ativas, e os dias e horários de maior
  movimento.
- **Buscador da página de estatísticas**, no backup inteiro ou na conversa escolhida no topo, com
  exportação para CSV e um botão para abrir cada mensagem no visualizador:
  - **Busca textual**: lista todas as ocorrências (até 5.000) com o trecho de cada uma.
  - **CPF, CNPJ e contas bancárias**: CPF e CNPJ no formato oficial (indicando se os dígitos verificadores
    conferem) ou só com números (apenas os válidos, para não confundir com telefones), e dados bancários
    (agência, conta, c/c, poupança e o banco, quando citado).
- Conversa em balões, como no WhatsApp: enviadas à direita (verde), recebidas à esquerda.
- Separadores por dia e horário em cada mensagem.
- Em grupos, nome de quem enviou, com uma cor por pessoa.
- Fotos embutidas e player para áudios.
- **Metadados de fotos e áudios**: ao abrir uma foto, um painel ao lado mostra os dados do WhatsApp (quem
  enviou, quando, em que conversa) e os do arquivo: formato real, tamanho, dimensões, EXIF (câmera, data da
  foto, GPS, quando existem), datas do arquivo e os hashes SHA-256 e MD5. Ao lado de cada áudio aparece um
  resumo (formato, canais, duração, tamanho), e o botão ⓘ abre o painel completo. Dá para copiar os
  metadados e baixar o arquivo.
- Links, localizações (abrem no OpenStreetMap), contatos compartilhados e eventos de grupo.
- Aviso de "não disponível neste backup" quando a mídia citada não está na pasta.
- Exportação da conversa em PDF: o botão **PDF** no topo da conversa abre uma versão para impressão
  em nova aba; escolha **"Salvar como PDF"** ou **"Microsoft Print to PDF"** como destino no diálogo de
  impressão.
- Endereço próprio para cada conversa (`/whatsapp#conversa=<id>`).
- Tema claro e escuro, acompanhando o sistema; layout adaptado a telas estreitas.

## Requisitos

- Windows 10 ou 11
- Python 3.10 ou mais novo, instalado de [python.org](https://www.python.org/downloads/) (testado com 3.12).
  Na instalação, marque **"Add python.exe to PATH"**.
- Flask (instalado automaticamente pelo `iniciar.bat`, ou pelo `requirements.txt`)
- Um navegador moderno (Edge, Chrome ou Firefox)

## Instalação e uso

**Jeito rápido:** baixe o projeto (ou clone com o git), entre na pasta e dê dois cliques em **`iniciar.bat`**.
Na primeira vez ele cria o ambiente Python em `.venv` e instala o Flask (precisa de internet só nesse
momento); depois sobe o site e abre **http://127.0.0.1:5050** no navegador. Para encerrar, feche a janela
preta ou pressione `Ctrl+C` nela. A perícia de arquivos já funciona, mesmo sem nenhum backup do WhatsApp.

**Pelo terminal** (PowerShell ou Prompt de Comando), o equivalente é:

```bat
git clone https://github.com/josecarvalhon/Visualizador-pericial-whatsapp-pdf-imagem-windows.git
cd Visualizador-pericial-whatsapp-pdf-imagem-windows
py -3 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

(Se o comando `py` não existir, use `python` no lugar.)

**Importar o backup do WhatsApp** (só na primeira vez ou quando o backup mudar): na página inicial, no
cartão **Conversas do WhatsApp**, cole o caminho da pasta do backup e clique em **Importar**. Pode colar o
caminho com as aspas que o Explorador de Arquivos põe em **"Copiar como caminho"** (`Shift` + botão direito
na pasta). O mesmo pode ser feito pelo terminal:

```bat
.venv\Scripts\python importar.py "C:\Users\nome\Downloads\resources"
```

Saída esperada:

```
163 conversas, 29266 mensagens, 229 arquivos de mídia. Banco: ...\data\whatsapp.db
```

O caminho é digitado, e não escolhido numa janela, porque o navegador não informa ao servidor o caminho
de uma pasta selecionada, e enviar o backup inteiro pelo navegador seria lento.

**Onde guardar a pasta do projeto:** de preferência fora do OneDrive (por exemplo, `C:\Users\nome\`).
O banco gerado em `data\` é um arquivo SQLite com as conversas: dentro de uma pasta sincronizada ele
pode ser travado pelo sincronizador no meio de uma importação e acaba enviado para a nuvem.

## Configuração

A pasta do último backup importado fica gravada em `data\config.json`, e é dela que o site lê as fotos
e os áudios. Enquanto nada foi importado, valem estas variáveis de ambiente:

| Variável de ambiente | Padrão | Para que serve |
|---|---|---|
| `WHATSAPP_RECURSOS` | `%USERPROFILE%\Downloads\resources` | Pasta do backup, quando o importador é chamado sem o caminho |
| `WHATSAPP_BANCO` | `data\whatsapp.db` | Banco SQLite gerado pelo importador |

No PowerShell: `$env:WHATSAPP_BANCO = "D:\pericia\whatsapp.db"` antes de rodar o `app.py` ou o `importar.py`.

A pasta do backup precisa ter esta estrutura:

```
resources\
├── ChatStorage_anon.sqlite     # conversas e mensagens
├── Contacts_anon.sqlite        # agenda de contatos
└── Media\
    └── files\
        ├── Image\              # fotos (.jpg)
        └── Audio\              # áudios (.opus, .aac, ...)
```

O site escuta só em `127.0.0.1` (acessível apenas deste computador), na porta `5050`. Por isso o Firewall
do Windows não pede autorização.

## Estrutura do projeto

```
Visualizador-pericial-whatsapp-pdf-imagem-windows\
├── iniciar.bat         # cria o .venv, instala o Flask, sobe o site e abre o navegador
├── config.py           # caminhos (backup, banco gerado)
├── importar.py         # backup do WhatsApp → data\whatsapp.db
├── app.py              # servidor Flask: páginas, API e mídia
├── metadados.py        # lê formato, dimensões, EXIF, áudio e hashes dos arquivos de mídia
├── localizar.py        # encontra CPF, CNPJ e dados bancários no texto
├── pericia.py          # perícia: identifica o tipo do arquivo e monta o laudo
├── pericia_pdf.py      # estrutura, revisões, metadados e conteúdo ativo de PDF
├── pericia_office.py   # DOCX, XLSX e PPTX (pacote ZIP + XML)
├── pericia_imagem.py   # marcadores JPEG, chunks PNG, EXIF
├── pericia_anexo.py    # dados colados depois do fim: ZIP, imagens e PDF embutidos, trailer Samsung
├── laudo_docx.py       # laudo em Word (.docx) montado em memória, sem bibliotecas externas
├── pericia_comum.py    # laudo (alertas e seções) e utilidades sobre bytes
├── testes\
│   ├── test_pericia.py # testes da perícia: .venv\Scripts\python -m unittest discover testes
│   └── gerar_exemplos.py  # grava arquivos de exemplo em testes\exemplos\
├── templates\
│   ├── inicio.html     # página inicial e laudo da perícia
│   ├── index.html      # visualizador de conversas
│   ├── estatisticas.html  # página de estatísticas
│   └── pdf.html        # versão da conversa para imprimir / salvar em PDF
├── static\
│   ├── estilo.css      # visual no estilo do WhatsApp Web
│   ├── app.js          # lista, conversa, buscas, painel de dados
│   ├── estatisticas.css
│   ├── estatisticas.js # cartões e gráficos (SVG feito à mão, sem bibliotecas)
│   ├── inicio.js       # cartões da página inicial, envio do arquivo, impressão
│   ├── pericia.js      # monta o laudo; ELA e LSB no navegador
│   └── pericia.css
├── requirements.txt
└── data\               # banco gerado e config.json (fora do git)
```

## Como funciona

```
ChatStorage_anon.sqlite ─┐
Contacts_anon.sqlite ────┼─► importar.py ─► data\whatsapp.db ─► app.py (Flask) ─► navegador
Media\files\ ────────────┘                                        │
                         └──────────── fotos e áudios ────────────┘
```

1. **Importação** — `importar.py` abre os bancos do WhatsApp em modo somente leitura
   (`mode=ro&immutable=1`; os originais nunca são alterados) e, para cada conversa:
   - resolve o nome (da conversa, da agenda ou do membro do grupo);
   - ordena as mensagens pelo campo `ZSORT` do WhatsApp, que segue a ordem real de envio;
   - reconstrói as datas truncadas (veja [Datas aproximadas](#datas-aproximadas));
   - localiza o arquivo de cada foto ou áudio na pasta `Media\files`.
   O banco novo é montado num arquivo à parte e só substitui o anterior no fim: se a importação falhar,
   o que já estava importado continua valendo.
2. **Servidor** — `app.py` lê `data\whatsapp.db` em modo somente leitura e entrega a página, a API JSON e
   os arquivos de mídia.
3. **Interface** — `static\app.js` busca as conversas e desenha as mensagens; `static\estatisticas.js`
   monta a página de estatísticas.

### Banco gerado (`data\whatsapp.db`)

**`conversas`**

| Coluna | Descrição |
|---|---|
| `id` | Mesmo identificador da conversa no WhatsApp |
| `nome` | Nome do contato ou do grupo |
| `jid` | Identificador do WhatsApp (`numero@s.whatsapp.net` ou `...@g.us` para grupos) |
| `grupo` | `1` para grupo, `0` para conversa individual |
| `total` | Quantidade de mensagens |
| `ultima_data` | Data da última mensagem (Unix) |
| `ultima_previa` | Texto exibido na lista |

**`mensagens`**

| Coluna | Descrição |
|---|---|
| `conversa_id` | Conversa a que pertence |
| `ordem` | Posição cronológica dentro da conversa |
| `data` | Data/hora (Unix) |
| `data_aproximada` | `1` se a data foi reconstruída |
| `de_mim` | `1` se foi enviada pelo dono do backup |
| `remetente` | Nome de quem enviou (`Você` para as próprias) |
| `tipo` | `texto`, `imagem`, `video`, `audio`, `contato`, `localizacao`, `link`, `evento` ou `sistema` |
| `texto` | Texto da mensagem ou descrição do evento |
| `midia` | Caminho do arquivo dentro de `Media\files` (vazio se não veio no backup) |
| `legenda` | Legenda da foto/vídeo ou título do link |
| `url` | Endereço, para mensagens do tipo link |
| `latitude`, `longitude` | Para mensagens de localização |
| `duracao` | Duração em segundos de áudios e vídeos |

**`participantes`**: membros de cada grupo (`conversa_id`, `nome`, `admin`, `ativo`).

**`busca`**: índice de texto (FTS5) sobre `texto` e `legenda` das mensagens, que ignora maiúsculas e acentos.

Como é SQLite comum, dá para consultar direto com o [DB Browser for SQLite](https://sqlitebrowser.org/)
ou com o `sqlite3.exe` (baixado de [sqlite.org](https://www.sqlite.org/download.html); o Windows não o
traz instalado):

```bat
sqlite3 data\whatsapp.db "SELECT nome, total FROM conversas ORDER BY total DESC LIMIT 10"
```

### API

| Rota | Retorno |
|---|---|
| `GET /` | Página inicial (e laudo da perícia) |
| `GET /whatsapp` | Visualizador de conversas (volta ao início se não houver backup importado) |
| `GET /api/whatsapp/estado` | Se há backup importado, totais, data da importação e pasta do backup |
| `POST /api/whatsapp/importar` | JSON `{"pasta": "..."}`: importa o backup da pasta e devolve os totais (400 com `{erro}` se falhar) |
| `POST /api/pericia` | Formulário com o campo `arquivo` (até 100 MB): devolve o laudo `{arquivo, tipo, formato, alertas, secoes}` |
| `POST /api/laudo/docx` | JSON `{"laudo": …, "extras": [seções montadas no navegador], "gerado_em": "…"}`: devolve o laudo em `.docx` |
| `GET /api/conversas` | Lista de conversas com mensagens, da mais recente para a mais antiga |
| `GET /api/conversas/<id>/mensagens` | `{conversa, mensagens, participantes}` em ordem cronológica (404 se não existir) |
| `GET /api/busca?q=<texto>[&conversa=<id>][&limite=<n>]` | Mensagens com todas as palavras (cada uma como começo de palavra) e um trecho com elas marcadas. Sem `conversa`: as 200 mais recentes do backup; com `conversa`: até 2000, em ordem cronológica. `limite` (até 5000) pede a lista completa, com trechos maiores |
| `GET /api/localizar[?conversa=<id>]` | CPF, CNPJ e dados bancários encontrados nas mensagens, com o trecho de cada um |
| `GET /api/mensagens/<id>/metadados` | `{whatsapp, arquivo, exif}` de uma foto ou áudio (404 se a mensagem não tiver arquivo) |
| `GET /api/estatisticas[?conversa=<id>]` | `{resumo, por_mes, ranking, grade}` do backup inteiro ou de uma conversa |
| `GET /estatisticas[?conversa=<id>]` | Página de estatísticas |
| `GET /conversas/<id>/pdf` | Página da conversa pronta para imprimir / salvar em PDF (404 se não existir) |
| `GET /midia/<caminho>` | Arquivo de foto ou áudio da pasta do backup |

### De onde vêm os dados no backup do WhatsApp

| Tabela original | Uso |
|---|---|
| `ZWACHATSESSION` | Conversas (`ZSESSIONTYPE` 0 = individual, 1 = grupo) |
| `ZWAMESSAGE` | Mensagens (`ZISFROMME`, `ZTEXT`, `ZMESSAGEDATE`, `ZSORT`, `ZMESSAGETYPE`) |
| `ZWAMEDIAITEM` | Mídia, legendas, links, localização e contatos compartilhados |
| `ZWAGROUPMEMBER` | Nome de quem enviou em grupos |
| `ZWAPHONE` + `ZWACONTACT` (Contacts) | Nomes da agenda para conversas que só têm o número |

Tipos de mensagem (`ZMESSAGETYPE`): 0 texto, 1 foto, 2 vídeo, 3 áudio, 4 contato, 5 localização,
6 evento de grupo, 7 link, 10 mensagem de sistema. As datas do iOS contam segundos a partir de
1º/01/2001; o importador soma `978307200` para converter em data Unix.

## Particularidades deste backup

### Datas aproximadas

A anonimização cortou cerca de 61% dos timestamps, deixando só os 5 primeiros dígitos
(`380556381` virou `38055`). O importador reconstrói a data assim:

1. multiplica o valor truncado por 10.000, o que dá um intervalo de ~2h47 em que a mensagem ocorreu;
2. estreita esse intervalo usando a mensagem anterior e a próxima que têm data exata;
3. usa o meio do intervalo resultante.

Na tela, esses horários aparecem com `~` (por exemplo, `~13:52`; passe o mouse para ver a explicação) e
o dia com "(aprox.)". A **ordem** das mensagens não é afetada, porque vem do campo `ZSORT`.

### Mídia incompleta

O banco cita cerca de 3.000 arquivos, mas só 229 vieram na pasta (61 fotos e 168 áudios; nenhum
vídeo). As mídias ausentes aparecem como "não disponível neste backup". Na pasta, os arquivos estão em
`Image\` e `Audio\`, e não no caminho original gravado no banco; por isso são localizados pelo nome.

### Extensão diferente do formato real

Os 39 áudios `.aac` do backup são, na verdade, Ogg Opus, e 3 fotos `.jpg` são PNG. O painel de metadados
mostra o formato real (lido da assinatura do arquivo) e avisa quando a extensão não corresponde.

### Áudios `.opus`

Edge, Chrome e Firefox tocam os áudios `.opus` e os `.aac` do backup. Se algum não tocar, use outro desses
navegadores.

## Solução de problemas

| Sintoma | Causa provável e solução |
|---|---|
| Ao abrir o `iniciar.bat`, a janela diz "Nao encontrei o Python" ou abre a Microsoft Store | O Python não está instalado (ou não está no PATH). Instale de [python.org](https://www.python.org/downloads/) marcando "Add python.exe to PATH" e abra o `.bat` de novo. |
| O Windows avisa que o `iniciar.bat` é de "um fornecedor desconhecido" (SmartScreen) | É um arquivo de texto do próprio projeto: clique em "Mais informações" → "Executar assim mesmo", ou rode os comandos pelo terminal. |
| O cartão do WhatsApp diz "Nenhum backup importado ainda" | Importe pela própria página inicial ou com `importar.py`. |
| `Não encontrei ChatStorage_anon.sqlite em ...` | A pasta informada não é a do backup: confira o caminho. |
| `Não consegui substituir o banco anterior ... está aberto em outro programa` | Feche o DB Browser ou outro programa que esteja com o `data\whatsapp.db` aberto e importe de novo. |
| `[WinError 10048] Only one usage of each socket address` ou `Address already in use` | A porta 5050 está ocupada (talvez o site já esteja rodando em outra janela). Feche a outra janela. |
| Fotos aparecem como "não disponível" | O arquivo não veio no backup, ou a pasta do backup foi movida depois da importação: importe de novo pela página inicial. |
| A importação falha dentro do OneDrive, ou o banco aparece duplicado | Mova a pasta do projeto para fora do OneDrive (veja [Instalação e uso](#instalação-e-uso)). |
| Mudou o backup e nada mudou na tela | Importe de novo; a importação recria `data\whatsapp.db` do zero. |
| Erro `no such column: duracao` ou `no such table: busca` | O banco foi gerado por uma versão anterior. Importe de novo. |
| Erro mencionando `fts5` na importação | O SQLite desse Python não tem o módulo de busca. Instale o Python de python.org (3.10 ou mais novo). |
| A perícia responde que o arquivo passa do limite | O limite é de 100 MB por arquivo. |
| Página nova quebrada ou sem os botões novos depois de atualizar o código | Reinicie o `app.py` (ele guarda os modelos HTML na memória) e recarregue com `Ctrl+Shift+R` (ou `Ctrl+F5`). |
| Botões novos não aparecem | O navegador guardou a versão antiga dos arquivos: recarregue com `Ctrl+Shift+R`. |
| Letras estranhas no lugar dos acentos na janela preta | Use o Windows Terminal ou rode `chcp 65001` antes; o site no navegador não é afetado. |

## Privacidade

- Tudo roda localmente; nada é enviado para a internet.
- O backup e o banco gerado (`data\`) **não entram no git** (`.gitignore`), para que conversas
  pessoais não subam para nenhum repositório. Mantenha a pasta fora do OneDrive para que também não
  subam para a nuvem.
- Os bancos originais do WhatsApp são abertos apenas para leitura.
- Os arquivos enviados à perícia são analisados em memória: não são gravados em disco, e nada deles é
  executado (o JavaScript de um PDF é só transcrito como texto).
